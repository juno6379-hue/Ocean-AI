"""Publish and query frozen TEST statistics without loading forecast reports in HTTP.

Only the local evaluation producer publishes. Requests read bounded DuckDB
queries over SHA-verified Parquet, never observations, models, or coefficients.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
import hashlib
import json
import math
import os
import re
import uuid

from app.services import long_term_forecast_study as study
from app.services import long_term_forecast_evaluation as evaluation
from app.services import prediction_lab as lab


VERSION = 'long-term-forecast-metrics-1'
WEIGHTING = 'EQUAL_SOURCE_CODE_NOT_PHYSICAL_STATION_INDEPENDENCE'
BASELINES = {'Persistence', 'SeasonalNaive', 'Harmonic'}
METRICS = ('mae', 'rmse', 'bias', 'r2', 'skill_vs_persistence', 'skill_vs_seasonal', 'skill_vs_harmonic')
SHA = re.compile(r'^[0-9a-f]{64}$')
PERIOD = re.compile(r'^(?:\d{4}|\d{4}-(?:0[1-9]|1[0-2])|\d{4}-(?:WINTER|SPRING|SUMMER|AUTUMN))$')
LEVEL_PERIOD = {'MONTH': re.compile(r'^\d{4}-(?:0[1-9]|1[0-2])$'),
                'YEAR': re.compile(r'^\d{4}$'),
                'SEASON': re.compile(r'^\d{4}-(?:WINTER|SPRING|SUMMER|AUTUMN)$')}
BATCH_SIZE = 4096


def _fail(code, status=409):
    raise lab.LabError('LONG_STUDY_METRICS_' + code, status)


def _hash_file(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _digest_stream(value):
    encoder = json.JSONEncoder(ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    result = hashlib.sha256()
    for part in encoder.iterencode(value):
        result.update(part.encode('utf-8'))
    return result.hexdigest()


def _fingerprint(path):
    value = study._safe(path).stat()
    return dict(bytes=value.st_size, mtime_ns=value.st_mtime_ns, ctime_ns=value.st_ctime_ns)


def _schema():
    import pyarrow as pa
    strings = ['experiment_key', 'family', 'scope', 'features', 'target_mode', 'config_id',
               'station_code', 'level', 'period', 'aggregation']
    fields = [(key, pa.string()) for key in strings]
    fields += [('lookback_hours', pa.int32()), ('seed', pa.int64()), ('horizon_days', pa.int32()),
               ('is_reference', pa.bool_()), ('samples', pa.int64()), ('station_count', pa.int32()),
               ('seed_count', pa.int32()), ('validation_selected_configuration', pa.bool_()),
               ('validation_selected_policy', pa.bool_())]
    fields += [(key, pa.float64()) for key in METRICS]
    return pa.schema(fields)


def _write_parquet(path, records):
    """Bound Arrow allocation even when calendar_metrics contains millions of rows."""
    import pyarrow as pa
    import pyarrow.parquet as pq
    schema = _schema(); batch = []; count = 0
    with pq.ParquetWriter(path, schema, compression='zstd') as writer:
        for record in records:
            batch.append(record)
            if len(batch) >= BATCH_SIZE:
                writer.write_table(pa.Table.from_pylist(batch, schema=schema)); count += len(batch); batch.clear()
        if batch:
            writer.write_table(pa.Table.from_pylist(batch, schema=schema)); count += len(batch)
    return count


def _metric_values(values):
    if not isinstance(values, dict):
        _fail('METRIC_VALUES_INVALID')
    result = {}
    for key in METRICS:
        value = values.get(key)
        if value is None and key in ('mae', 'rmse', 'bias'):
            _fail('METRIC_VALUES_INVALID')
        if value is not None and (isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value)):
            _fail('METRIC_VALUES_INVALID')
        if value is not None and ((key in ('mae', 'rmse') and value < 0)
                                  or ((key == 'r2' or key.startswith('skill_')) and value > 1 + 1e-9)):
            _fail('METRIC_VALUES_INVALID')
        result[key] = value
    return result


def _spec_fields(key, specs, references):
    spec = specs.get(key)
    if spec is None:
        _fail('MODEL_NOT_IN_FROZEN_PROTOCOL')
    reference = spec['family'] in BASELINES
    if reference and key not in references.values():
        _fail('NONCANONICAL_BASELINE_REFERENCE')
    if reference and (spec['mode'], spec['features'], spec['lookback_hours'], spec['target_mode']) != ('LOCAL', 'UNIVARIATE', 6, 'DIRECT'):
        _fail('NONCANONICAL_BASELINE_REFERENCE')
    return dict(experiment_key=key, family=spec['family'], scope=spec['mode'], features=spec['features'],
                lookback_hours=spec['lookback_hours'], target_mode=spec['target_mode'],
                config_id=key.rsplit(':', 1)[-1], is_reference=reference)


def _validate_publication(study_id, report, protocol):
    folder = study._folder(study_id); status = study._read(folder / 'status.json')
    if status.get('selection_frozen') is not True:
        _fail('SELECTOR_NOT_FROZEN')
    if (status.get('data_complete') is not True or type(status.get('total_jobs')) is not int
            or status['total_jobs'] <= 0 or status.get('completed_jobs') != status['total_jobs']
            or status.get('failed_jobs') != 0):
        _fail('ALL_FITS_REQUIRED')
    p = evaluation._protocol(protocol, require_resolved=True)
    request = study._read(folder / 'request.json')
    if not set(p['station_codes']).issubset(request['stations']):
        _fail('SOURCE_NOT_IN_REQUEST')
    if (not isinstance(report, dict) or report.get('schema_version') != evaluation.VERSION + '-report'
            or report.get('protocol_sha256') != lab.digest(p) or report.get('test_winner_reselected') is not False
            or report.get('operational_writes') != 0 or report.get('production_approved') is not False):
        _fail('FROZEN_EVALUATION_INVALID')
    content = {key: value for key, value in report.items() if key != 'report_sha256'}
    if report.get('report_sha256') != _digest_stream(content):
        _fail('REPORT_CONTENT_HASH_MISMATCH')
    report_path = study._safe(folder / 'report.json'); selector_path = study._safe(folder / 'selector.json')
    artifact_hash = _hash_file(report_path)
    if artifact_hash != _digest_stream(report):
        _fail('REPORT_ARTIFACT_HASH_MISMATCH')
    selector_hash = _hash_file(selector_path)
    selector = json.loads(selector_path.read_bytes())
    if (selector.get('selector_sha256') != _digest_stream({k: v for k, v in selector.items() if k != 'selector_sha256'})
            or report.get('selector_sha256') != selector.get('selector_sha256')
            or selector.get('protocol_sha256') != lab.digest(p) or selector.get('test_outcomes_used') is not False
            or status.get('selector_sha256') != selector_hash or report.get('validation_choices') != selector.get('choices')):
        _fail('SELECTOR_BINDING_MISMATCH')
    if status.get('report_sha256') not in (None, artifact_hash):
        _fail('REPORT_STATUS_HASH_MISMATCH')
    return folder, p, dict(report_sha256=artifact_hash, report_content_sha256=report['report_sha256'],
        selector_sha256=selector_hash, selector_content_sha256=selector['selector_sha256'],
        protocol_sha256=lab.digest(p), report_fingerprint=_fingerprint(report_path),
        selector_fingerprint=_fingerprint(selector_path))


def publish_evaluation(study_id, report, protocol):
    """Publish once after report.json is saved, before status.test_evaluated=true."""
    import duckdb
    folder, p, bindings = _validate_publication(study_id, report, protocol)
    directory = study._safe(folder / 'evaluation'); directory.mkdir(exist_ok=True)
    manifest_path = directory / 'manifest.json'
    if manifest_path.exists():
        existing = study._read(manifest_path)
        if any(existing.get(key) != value for key, value in bindings.items()):
            _fail('IMMUTABLE_PUBLICATION_CHANGED')
        _verify_files(directory, existing)
        return _publication_receipt(existing)
    specs = evaluation._active(p); refs = p['reference_experiment_keys']; flags = {}; seen = set(); sample_counts = {}
    choices = {(v['station_code'], v['horizon_hours']):v for v in report['validation_choices']}
    for row in report.get('experiment_metrics', []):
        key = (row.get('station_code'), row.get('seed'), row.get('horizon_hours'), row.get('experiment_key'))
        if (key in seen or key[0] not in p['station_codes'] or type(key[1]) is not int or key[1] not in p['seeds']
                or key[2] not in p['horizon_hours'] or key[3] not in specs):
            _fail('SOURCE_OR_MODEL_CONTEXT_INVALID')
        seen.add(key); spec = specs[key[3]]
        if any(row.get(name) != spec[name] for name in ('family', 'mode', 'features', 'lookback_hours', 'target_mode')):
            _fail('SOURCE_OR_MODEL_CONTEXT_INVALID')
        flags[key] = (row.get('validation_selected_configuration'), row.get('validation_selected_policy'))
        if any(type(value) is not bool for value in flags[key]):
            _fail('VALIDATION_SELECTION_FLAGS_REQUIRED')
        choice = choices.get((key[0], key[2]), {})
        selected = {v['experiment_key'] for v in choice.get('configuration_choices', [])}
        if flags[key] != (key[3] in selected, key[3] == choice.get('selected_experiment_key')):
            _fail('VALIDATION_SELECTION_BINDING_MISMATCH')
        count = row.get('metrics', {}).get('count')
        if type(count) is not int or count <= 0:
            _fail('ACTUAL_METRIC_COUNT_REQUIRED')
        sample_counts[(key[2], key[3])] = sample_counts.get((key[2], key[3]), 0) + count
    if len(seen) != len(p['station_codes']) * len(p['seeds']) * len(p['horizon_hours']) * len(specs):
        _fail('COMPLETE_COMMON_POPULATION_REQUIRED')

    def station_records():
        for level, rows in [('STATION', report['experiment_metrics']), ('CALENDAR', report['calendar_metrics'])]:
            for row in rows:
                key = (row.get('station_code'), row.get('seed'), row.get('horizon_hours'), row.get('experiment_key'))
                if key not in flags:
                    _fail('SOURCE_OR_MODEL_CONTEXT_INVALID')
                name = 'STATION' if level == 'STATION' else row.get('level'); period = 'ALL' if level == 'STATION' else row.get('period')
                if level != 'STATION' and (name not in LEVEL_PERIOD or not isinstance(period, str) or not LEVEL_PERIOD[name].fullmatch(period)):
                    _fail('CALENDAR_PERIOD_INVALID')
                values = _metric_values(row.get('metrics')); samples = row['metrics'].get('count')
                if type(samples) is not int or samples <= 0:
                    _fail('ACTUAL_METRIC_COUNT_REQUIRED')
                yield dict(**_spec_fields(key[3], specs, refs), seed=key[1], station_code=key[0], horizon_days=key[2] // 24,
                    level=name, period=period, aggregation='STATION', samples=samples, station_count=1, seed_count=1,
                    validation_selected_configuration=flags[key][0], validation_selected_policy=flags[key][1], **values)

    aggregate_seen = set()
    def aggregate_records():
        for row in report['aggregate']:
            key = (row.get('horizon_hours'), row.get('experiment_key'))
            if (key in aggregate_seen or key[0] not in p['horizon_hours'] or key[1] not in specs
                    or row.get('station_count') != len(p['station_codes']) or row.get('seed_count') != len(p['seeds'])
                    or type(row.get('prediction_count')) is not int or row['prediction_count'] != sample_counts.get(key)
                    or row.get('micro', {}).get('count') != row['prediction_count']):
                _fail('AGGREGATE_POPULATION_INVALID')
            aggregate_seen.add(key)
            for aggregation in ('MACRO', 'MICRO'):
                yield dict(**_spec_fields(key[1], specs, refs), seed=None, station_code=None, horizon_days=key[0] // 24,
                    level='ALL', period='ALL', aggregation=aggregation, samples=row['prediction_count'],
                    station_count=row['station_count'], seed_count=row['seed_count'],
                    validation_selected_configuration=None, validation_selected_policy=None,
                    **_metric_values(row[aggregation.lower()]))
        if len(aggregate_seen) != len(p['horizon_hours']) * len(specs):
            _fail('AGGREGATE_POPULATION_INVALID')

    stage = study._safe(directory / ('.publish-' + uuid.uuid4().hex)); stage.mkdir()
    try:
        station_rows = _write_parquet(stage / 'station_period.parquet', station_records())
        aggregate_rows = _write_parquet(stage / 'aggregate.parquet', aggregate_records())
        with duckdb.connect(':memory:') as connection:
            connection.execute('SET threads=2'); connection.execute("SET memory_limit='256MB'")
            file = str(stage / 'station_period.parquet')
            duplicate = connection.execute('SELECT count(*) FROM (SELECT station_code,seed,horizon_days,experiment_key,level,period FROM read_parquet(?) GROUP BY ALL HAVING count(*)<>1)', [file]).fetchone()[0]
            unfair = connection.execute('SELECT count(*) FROM read_parquet(?) a LEFT JOIN read_parquet(?) b ON a.station_code=b.station_code AND a.seed=b.seed AND a.horizon_days=b.horizon_days AND a.level=b.level AND a.period=b.period AND b.experiment_key=? WHERE b.samples IS NULL OR a.samples<>b.samples', [file, file, refs['persistence']]).fetchone()[0]
            if duplicate or unfair:
                _fail('COMMON_BASELINE_POPULATION_MISMATCH')
        files = {}
        for role, rows in [('station_period', station_rows), ('aggregate', aggregate_rows)]:
            temporary = stage / (role + '.parquet'); target = study._safe(directory / temporary.name); fingerprint = _hash_file(temporary)
            if target.exists():
                if _hash_file(target) != fingerprint:
                    _fail('IMMUTABLE_PUBLICATION_CHANGED')
                temporary.unlink()
            else:
                os.replace(temporary, target)
            files[role] = dict(name=target.name, sha256=fingerprint, bytes=target.stat().st_size, rows=rows)
        manifest = dict(schema_version=VERSION + '-manifest', study_id=study_id, **bindings, files=files,
            station_codes=p['station_codes'], reference_experiment_keys=refs, experiment_count=len(specs),
            source='ACTUAL', split='TEST', weighting=WEIGHTING, test_novelty=p['test_novelty'],
            production_approved=False, operational_writes=0, raw_observations_included=False)
        study._save(manifest_path, manifest, immutable=True)
        return _publication_receipt(manifest)
    finally:
        # Only the two owned staging files are removed; no recursive cleanup.
        for name in ('station_period.parquet', 'aggregate.parquet'):
            candidate = study._safe(stage / name)
            if candidate.exists(): candidate.unlink()
        stage.rmdir()


def _publication_receipt(manifest):
    return dict(schema_version='long-term-forecast-metrics-publication-1',
        report_sha256=manifest['report_sha256'], report_content_sha256=manifest['report_content_sha256'],
        selector_sha256=manifest['selector_sha256'], manifest_sha256=lab.digest(manifest),
        station_rows=manifest['files']['station_period']['rows'], aggregate_rows=manifest['files']['aggregate']['rows'])


def _verify_files(directory, manifest):
    files = manifest.get('files', {})
    if set(files) != {'station_period', 'aggregate'}:
        _fail('MANIFEST_INVALID')
    result = {}
    for role in ('station_period', 'aggregate'):
        descriptor = files[role]
        if (descriptor.get('name') != role + '.parquet' or not SHA.fullmatch(str(descriptor.get('sha256', '')))
                or type(descriptor.get('rows')) is not int or descriptor['rows'] < 0):
            _fail('MANIFEST_INVALID')
        path = study._safe(directory / descriptor['name'])
        if path.stat().st_size != descriptor.get('bytes') or _hash_file(path) != descriptor['sha256']:
            _fail('PARQUET_HASH_MISMATCH')
        result[role] = str(path)
    return result


def _query_options(scope, features, lookback_hours, target_mode, horizon_days, station_code, period, aggregation, limit, offset):
    if (scope not in ('LOCAL', 'POOLED') or features not in ('UNIVARIATE', 'MULTIVARIATE')
            or lookback_hours not in study.LOOKBACKS or type(lookback_hours) is not int
            or target_mode not in ('DIRECT', 'HARMONIC_RESIDUAL') or horizon_days not in study.HORIZONS or type(horizon_days) is not int
            or aggregation not in ('STATION', 'MACRO', 'MICRO') or type(limit) is not int or not 1 <= limit <= 200
            or type(offset) is not int or not 0 <= offset <= 10_000_000
            or (station_code is not None and (not isinstance(station_code, str) or not study.STATION.fullmatch(station_code)))
            or (period is not None and (not isinstance(period, str) or not PERIOD.fullmatch(period)))):
        _fail('QUERY_INVALID', 422)
    level = 'STATION' if period is None else 'MONTH' if re.fullmatch(r'\d{4}-\d{2}', period) else 'YEAR' if len(period) == 4 else 'SEASON'
    return dict(scope=scope, features=features, lookback_hours=lookback_hours, target_mode=target_mode,
                horizon_days=horizon_days, station_code=station_code, period=period, aggregation=aggregation), level


def metrics(study_id, expected_report_sha256, scope, features, lookback_hours, target_mode, horizon_days,
            station_code=None, period=None, aggregation='STATION', limit=200, offset=0):
    """Return derived statistics only after immutable TEST evaluation publication."""
    import duckdb
    folder = study._folder(study_id); status = study._read(folder / 'status.json')
    if status.get('test_evaluated') is not True or status.get('selection_frozen') is not True:
        _fail('TEST_NOT_READY')
    query, level = _query_options(scope, features, lookback_hours, target_mode, horizon_days, station_code, period, aggregation, limit, offset)
    if not SHA.fullmatch(str(expected_report_sha256)) or status.get('report_sha256') != expected_report_sha256:
        _fail('REPORT_HASH_MISMATCH')
    directory = study._safe(folder / 'evaluation'); manifest = study._read(directory / 'manifest.json'); manifest_hash = lab.digest(manifest)
    if (manifest.get('schema_version') != VERSION + '-manifest' or manifest.get('study_id') != study_id
            or manifest.get('report_sha256') != expected_report_sha256 or manifest.get('selector_sha256') != status.get('selector_sha256')
            or status.get('metrics_manifest_sha256') != manifest_hash or manifest.get('source') != 'ACTUAL' or manifest.get('split') != 'TEST'):
        _fail('MANIFEST_BINDING_MISMATCH')
    # Publishing verified full file SHA; HTTP verifies unchanged immutable file
    # fingerprints, and never parses or allocates the enormous report/selector.
    if (_fingerprint(folder / 'report.json') != manifest['report_fingerprint']
            or _fingerprint(folder / 'selector.json') != manifest['selector_fingerprint']):
        _fail('FROZEN_EVALUATION_ARTIFACT_CHANGED')
    if station_code is not None and station_code not in manifest['station_codes']:
        _fail('SOURCE_NOT_IN_EVALUATED_POPULATION', 422)
    files = _verify_files(directory, manifest)
    where = 'horizon_days=? AND ((NOT is_reference AND scope=? AND features=? AND lookback_hours=? AND target_mode=?) OR is_reference)'
    params = [horizon_days, scope, features, lookback_hours, target_mode]
    source_filter = '' if station_code is None else ' AND station_code=?'
    source_params = [] if station_code is None else [station_code]
    direct = aggregation in ('MACRO', 'MICRO') and period is None and station_code is None
    if direct:
        sql = 'SELECT * FROM read_parquet(?) WHERE ' + where + ' AND aggregation=?'
        arguments = [files['aggregate'], *params, aggregation]
    else:
        filtered = 'SELECT * FROM read_parquet(?) WHERE ' + where + source_filter + ' AND level=? AND period=?'
        arguments = [files['station_period'], *params, *source_params, level, period or 'ALL']
        if aggregation == 'STATION':
            sql = filtered
        elif aggregation == 'MACRO':
            avg = ','.join('avg(' + key + ') AS ' + key for key in METRICS)
            names = ('family', 'scope', 'features', 'lookback_hours', 'target_mode', 'config_id', 'is_reference')
            metadata = ','.join(f'any_value(c."{name}") AS "{name}"' for name in names)
            distinct = ','.join('"' + name + '"' for name in names)
            sql = ('WITH chosen AS (' + filtered + '),per_source AS (SELECT experiment_key,station_code,' + avg
                   + ',sum(samples) AS samples,count(DISTINCT seed) AS seed_count FROM chosen GROUP BY experiment_key,station_code) '
                   + 'SELECT c.experiment_key,' + metadata + ','
                   + ','.join('avg(s.' + key + ') AS ' + key for key in METRICS)
                   + ',sum(s.samples) AS samples,count(*) AS station_count,max(s.seed_count) AS seed_count,'
                   + 'NULL::BIGINT AS seed,NULL::VARCHAR AS station_code,NULL::BOOLEAN AS validation_selected_configuration,'
                   + 'NULL::BOOLEAN AS validation_selected_policy FROM per_source s JOIN '
                   + '(SELECT DISTINCT experiment_key,' + distinct + ' FROM chosen) c '
                   + 'USING(experiment_key) GROUP BY c.experiment_key')
        else:
            persistence = manifest['reference_experiment_keys']['persistence']
            names = ('family', 'scope', 'features', 'lookback_hours', 'target_mode', 'config_id', 'is_reference')
            metadata = ','.join(f'any_value("{name}") AS "{name}"' for name in names)
            sql = ('WITH chosen AS (' + filtered + '),paired AS (SELECT a.*,b.rmse AS reference_rmse FROM chosen a JOIN chosen b '
                   + 'ON a.station_code=b.station_code AND a.seed=b.seed AND a.horizon_days=b.horizon_days '
                   + 'AND a.level=b.level AND a.period=b.period AND b.experiment_key=?) SELECT experiment_key,' + metadata
                   + ',sum(mae*samples)/sum(samples) AS mae,sqrt(sum(rmse*rmse*samples)/sum(samples)) AS rmse,'
                   + 'sum(bias*samples)/sum(samples) AS bias,NULL::DOUBLE AS r2,'
                   + 'CASE WHEN sum(reference_rmse*reference_rmse*samples)>0 THEN '
                   + '1-sqrt(sum(rmse*rmse*samples)/sum(reference_rmse*reference_rmse*samples)) ELSE NULL END AS skill_vs_persistence,'
                   + 'NULL::DOUBLE AS skill_vs_seasonal,NULL::DOUBLE AS skill_vs_harmonic,sum(samples)::BIGINT AS samples,'
                   + 'count(DISTINCT station_code) AS station_count,count(DISTINCT seed) AS seed_count,NULL::BIGINT AS seed,'
                   + 'NULL::VARCHAR AS station_code,NULL::BOOLEAN AS validation_selected_configuration,'
                   + 'NULL::BOOLEAN AS validation_selected_policy FROM paired GROUP BY experiment_key')
            arguments.append(persistence)
    with duckdb.connect(':memory:') as connection:
        connection.execute('SET threads=2'); connection.execute("SET memory_limit='256MB'")
        total = connection.execute('SELECT count(*) FROM (' + sql + ') bounded', arguments).fetchone()[0]
        cursor = connection.execute('SELECT * FROM (' + sql + ') bounded ORDER BY is_reference DESC,family,experiment_key,station_code NULLS FIRST,seed NULLS FIRST LIMIT ? OFFSET ?', [*arguments, limit, offset])
        columns = [item[0] for item in cursor.description]; rows = [dict(zip(columns, values)) for values in cursor.fetchall()]
        months = connection.execute('SELECT DISTINCT period FROM read_parquet(?) WHERE ' + where + source_filter + " AND level='MONTH' ORDER BY period LIMIT 2400", [files['station_period'], *params, *source_params]).fetchall()
    for row in rows:
        row.update(role='REFERENCE' if row['is_reference'] else 'CANDIDATE', rows=row['samples'], horizon_days=horizon_days,
                   aggregation=aggregation, level=level if not direct else 'ALL', period=period or 'ALL')
        if aggregation == 'MICRO' and not direct:
            row['r2_reason'] = 'POOLED_VARIANCE_NOT_AVAILABLE_FROM_SUMMARY'
    return dict(schema_version=VERSION, study_id=study_id, report_sha256=expected_report_sha256,
                manifest_sha256=manifest_hash, query=query, rows=rows, total_rows=total,
                returned_rows=len(rows), limit=limit, offset=offset, available_months=[v[0] for v in months],
                weighting=WEIGHTING, aggregation_description={'STATION':'PER_SOURCE_CODE_PER_PREDECLARED_SEED', 'MACRO':'EQUAL_SOURCE_CODE_AFTER_EQUAL_SEED_METRIC_MEAN', 'MICRO':'POOLED_PREDICTION_PAIRS_DIAGNOSTIC'}[aggregation],
                independent_sample_count=None, source='ACTUAL', split='TEST', markers=lab.markers())
