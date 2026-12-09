"""All native lake channels, immutable metadata and conditional scalar hour means.

No operational mappings, units, station aliases, depths, QC codes, clock zones
or vector components are silently merged. Catalog GETs read metadata only.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
import hashlib
import gzip
import json
import math
import os
import re
import secrets
import threading

import duckdb
import pyarrow.parquet as pq

from app.core.config import settings
from app.services import lake_browser as lake

ROOT = Path(os.getenv('ALL_OBSERVATION_DATA_ROOT', r'D:\AI_Observation\outputs\all-observation-models-20261209'))
VERSION = 'all-observation-data-1'
DEPTH_KEYS = ('depth_step', 'depth_from', 'depth_to')
CLOCK = re.compile(r'^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?$')
POLICY = dict(start='2023-01-01T00:00:00', train_end='2025-01-01T00:00:00',
              validation_end='2026-01-01T00:00:00', test_end='2026-07-01T00:00:00',
              additional_diagnostic_start='2026-07-01T00:00:00', additional_diagnostic_end='2026-07-10T00:00:00',
              diagnostic_used_for_selection_or_official_test=False, completely_unused_test_claimed=False,
              native_clock=True, aggregation='COMPLETED_HOUR_MEAN',
              minimum_actual_train_calendar_months=12, fixed_validation_calendar_months=12,
              minimum_test_calendar_months=6, production_eligible=False)


class DataError(ValueError):
    def __init__(self, code, status_code=409):
        self.code, self.status_code = code, status_code
        super().__init__(code)


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf8')


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def _hash(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _safe(path, root):
    path, root = Path(path).absolute(), Path(root).absolute()
    if not path.resolve().is_relative_to(root.resolve()):
        raise DataError('ALL_OBSERVATION_PATH_ESCAPE')
    if any(p.is_symlink() or getattr(p, 'is_junction', lambda: False)() for p in (path, *path.parents)):
        raise DataError('ALL_OBSERVATION_REPARSE_REJECTED')
    return path


def _write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.' + secrets.token_hex(8) + '.tmp')
    with temporary.open('xb') as stream:
        stream.write(canonical(value))
    os.replace(temporary, path)


def _iso(value):
    return value.isoformat() if hasattr(value, 'isoformat') else str(value).replace(' ', 'T') if value is not None else None


def _stamp(value):
    if not isinstance(value, str) or not CLOCK.fullmatch(value):
        raise DataError('ALL_OBSERVATION_EXPLICIT_NATIVE_CLOCK_REQUIRED', 422)
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        raise DataError('ALL_OBSERVATION_NATIVE_CLOCK_INVALID', 422) from None


@contextmanager
def _connection():
    connection = duckdb.connect(':memory:', config={'threads': 1, 'memory_limit': '1GB'})
    connection.execute("SET temp_directory = ''")
    timer = threading.Timer(120, connection.interrupt)
    timer.start()
    try:
        yield connection
    finally:
        timer.cancel()
        connection.close()


def _file_month(asset):
    if asset.get('month'):
        return str(asset['month'])[:7]
    match = re.search(r'(?<!\d)(20\d{2})(0[1-9]|1[0-2])(?!\d)', Path(asset.get('source_path', '')).name)
    return match[1] + '-' + match[2] if match else None


def _asset_descriptor(asset, index):
    source = asset['source_group']
    root = Path(settings.INTEGRATED_LAKE_ROOT if source in {'GD_OBS_ST_MONTHLY', 'HISTORICAL_RECONCILED'} else settings.SHARE_MONTHLY_LAKE_ROOT)
    path = _safe(asset['parquet_path'], root)
    stat = path.stat()
    parquet = pq.ParquetFile(path)
    clock_name = 'time_raw' if source == 'GD_OBS_ST_MONTHLY' else 'source_clock_naive' if source == 'HISTORICAL_RECONCILED' else 'OBS_TIME'
    clock_index = parquet.schema_arrow.get_field_index(clock_name)
    starts, ends = [], []
    for i in range(parquet.num_row_groups):
        stats = parquet.metadata.row_group(i).column(clock_index).statistics if clock_index >= 0 else None
        if stats and stats.has_min_max:
            low, high = _iso(stats.min), _iso(stats.max)
            if low and high and CLOCK.fullmatch(low) and CLOCK.fullmatch(high):
                starts.append(low); ends.append(high)
    return dict(file_index=index, source=source, path=str(path), root=str(root.absolute()),
                sha256=asset['parquet_sha256'], source_sha256=asset['source_sha256'],
                bytes=stat.st_size, mtime_ns=stat.st_mtime_ns, month=_file_month(asset),
                available_start=min(starts) if starts else None, available_end=max(ends) if ends else None,
                parquet_rows=parquet.metadata.num_rows,
                station=asset.get('station_code'), item=asset.get('item_code'))


def _classify(item, taxonomy):
    result = taxonomy.get('items', {}).get(item)
    if result is None:
        return dict(semantic_type='UNKNOWN_NATIVE_CHANNEL', representation='UNKNOWN',
                    disposition='BLOCKED_SCALAR_FORECAST_PRESERVED_IN_INVENTORY', scalar_forecast_eligible=False,
                    reason_codes=['SEMANTIC_EVIDENCE_NOT_VERIFIED'], unit_evidence=[])
    return {k: result.get(k) for k in ('semantic_type', 'representation', 'disposition',
             'scalar_forecast_eligible', 'reason_codes', 'unit_evidence')}


def _build_packet(rows, assets, taxonomy, binding):
    groups = defaultdict(list)
    for row in rows:
        groups[(row['source_group'], row['station_code'], row['item_code'], *(row.get(k) for k in DEPTH_KEYS))].append(row)
    channels = []
    for key, members in sorted(groups.items(), key=lambda pair: canonical(list(pair[0]))):
        source, station, item, *depth = key
        identity = dict(source=source, station=station, item=item, grain=dict(zip(DEPTH_KEYS, depth)))
        semantics = _classify(item, taxonomy)
        labels = sorted({str(r.get('item_labels')) for r in members if r.get('item_labels') and '\ufffd' not in str(r['item_labels'])})
        months = sorted({str(r['month'])[:7] for r in members})
        starts, ends = [_iso(r['first_clock']) for r in members if r.get('first_clock')], [_iso(r['last_clock']) for r in members if r.get('last_clock')]
        monthly = [dict(month=str(r['month'])[:7], held_rows=int(r['held_rows']),
                        numeric_rows=int(r['numeric_rows']) if r.get('numeric_rows') is not None else None,
                        distinct_timestamps=r.get('distinct_timestamps'), invalid_time_rows=r.get('invalid_time_rows'),
                        missing_value_rows=r.get('missing_value_rows')) for r in sorted(members, key=lambda r: str(r['month']))]
        channel = dict(identity, **semantics, choice_id=digest(dict(identity=identity, binding=binding)),
                       label=labels[0] if labels else item, held_rows=sum(int(r['held_rows']) for r in members),
                       numeric_rows=sum(int(r.get('numeric_rows') or 0) for r in members),
                       numeric_count_complete=all(r.get('numeric_rows') is not None for r in members),
                       available_start=min(starts) if starts else None, available_end=max(ends) if ends else None,
                       first=min(starts) if starts else None, last=max(ends) if ends else None,
                       months=months, monthly_coverage=monthly, source_profile_representation='EXACT_DEPTH_LAYER' if any(v is not None for v in depth) else 'SINGLE_NATIVE_CHANNEL',
                       no_depth_or_code_collapse=True, unit=None, timezone=None, physical_sensor_id=None,
                       clock_basis='NATIVE_SOURCE_CLOCK_UNVERIFIED_TIMEZONE', source_qc_interpreted=False,
                       approved=False, production_eligible=False, unit_conversion_applied=False,
                       metadata_state={k: sorted({str(r[k]) for r in members if r.get(k) is not None}) for k in
                           ('unit_application_decision', 'sensor_decision', 'qc_approval_decision', 'timezone_decision', 'approval_status')})
        train_months = [m for m in months if '2023-01' <= m < '2025-01']
        channel['period_readiness'] = dict(actual_train_calendar_months=len(train_months),
                  minimum_train_calendar_months=12, ten_year_training_available=False,
                  status='PERIOD_PRESENT_REQUIRES_ACTUAL_WINDOW_VALIDATION' if len(train_months) >= 12 and '2025-01' in months and '2026-06' in months else 'BLOCKED_FIXED_STUDY_PERIOD_INSUFFICIENT')
        channels.append(channel)
    items = []
    for item in sorted({c['item'] for c in channels}):
        selected = [c for c in channels if c['item'] == item]
        starts = [c['first'] for c in selected if c['first']];ends = [c['last'] for c in selected if c['last']]
        items.append(dict(item_code=item, label=selected[0]['label'], **_classify(item, taxonomy),
                          channel_count=len(selected), held_rows=sum(c['held_rows'] for c in selected),
                          numeric_rows=sum(c['numeric_rows'] for c in selected), first=min(starts) if starts else None,
                          last=max(ends) if ends else None))
    packet = dict(schema_version=VERSION, snapshot=binding['snapshot'], binding=binding,
                  summary=dict(items=len(items), channels=len(channels), sources=len({c['source'] for c in channels}),
                    stations=len({c['station'] for c in channels}), held_rows=sum(c['held_rows'] for c in channels),
                    numeric_rows=sum(c['numeric_rows'] for c in channels), channel_month_records=len(rows),
                    scalar_candidate_items=sum(bool(i['scalar_forecast_eligible']) for i in items),
                    scalar_candidate_channels=sum(bool(c['scalar_forecast_eligible']) for c in channels),
                    source_assets=len(assets), parquet_bytes=sum(a['bytes'] for a in assets)),
                  items=items, channels=channels, study_policy=POLICY,
                  inventory_period=dict(first=min(c['first'] for c in channels if c['first']), last=max(c['last'] for c in channels if c['last'])),
                  dispositions=dict(Counter(i['disposition'] for i in items)),
                  inventory_scope='MANIFEST_RECONCILED_PARQUET_CATALOG',
                  additional_source_scopes=[dict(source_scope='HISTORICAL_RAW_SQL_WIDE_EXPORT',
                    historical_tide_source_codes=70, prepared_tide_source_entities=17,
                    linked_study_id='long-study-d15c67f9335e199c7bf3',
                    status='LEGACY_MULTIVARIATE_SNAPSHOT_NOT_MATERIALIZED',
                    reason_codes=['LEGACY_MULTIVARIATE_SNAPSHOT_NOT_MATERIALIZED', 'NO_UNAPPROVED_SOURCE_OR_SENSOR_BRIDGE'],
                    full_raw_historical_inventory_complete=False)],
                  sums_are_source_rows_not_deduplicated_physical_observations=True,
                  legacy_not_in_reconciled_catalog='HOLD_NOT_JOINED_OR_CLAIMED_FULLY_INDEXED',
                  development_only=True, operational_writes=0, production_eligible=False)
    packet['inventory_sha256'] = digest(packet)
    packet['catalog_sha256'] = packet['inventory_sha256']
    return packet


def build_inventory(output_root=None, taxonomy_path=None):
    root = Path(output_root or ROOT)
    root.mkdir(parents=True, exist_ok=True)
    taxonomy_file = _safe(taxonomy_path or root / 'item-semantic-classification.json', root)
    taxonomy = json.loads(taxonomy_file.read_bytes())
    view, coverage = lake.context()
    catalog_file = view / 'file-only-timeseries.duckdb'
    manifest = view / 'lake-manifest.json'
    with _connection() as connection:
        rows = lake.records(connection.execute('SELECT source_group,station_code,item_code,depth_step,depth_from,depth_to,month,first_clock,last_clock,held_rows,numeric_rows,missing_value_rows,invalid_time_rows,distinct_timestamps,item_labels,unit_application_decision,sensor_decision,qc_approval_decision,timezone_decision,approval_status FROM read_parquet(?)', [str(coverage)]))
    raw_assets = lake.monthly_assets(str(catalog_file), catalog_file.stat().st_mtime_ns)
    historical_assets, historical_rows = lake.history()
    raw_assets = [*raw_assets, *historical_assets]
    descriptors = [_asset_descriptor(asset, i) for i, asset in enumerate(raw_assets)]
    historical_files = [f for f in descriptors if f['source'] == 'HISTORICAL_RECONCILED']
    if historical_files:
        _verify_files(historical_files)
        with _connection() as connection:
            connection.read_parquet([f['path'] for f in historical_files], filename=True,
                                    hive_partitioning=False, union_by_name=True).create_view('history_counts')
            counts = lake.records(connection.execute('SELECT filename,count(*) FILTER(WHERE isfinite(try_cast(value_raw AS DOUBLE))) numeric_rows,count(*) FILTER(WHERE value_raw IS NULL OR trim(value_raw)=\'\') missing_value_rows,count(*) FILTER(WHERE source_clock_naive IS NULL) invalid_time_rows,count(distinct source_clock_naive) distinct_timestamps FROM history_counts GROUP BY filename'))
        by_path = {str(Path(r['filename']).resolve()).casefold(): r for r in counts}
        for asset, row in zip(historical_assets, historical_rows):
            selected = by_path[str(Path(asset['parquet_path']).resolve()).casefold()]
            row.update({k: selected[k] for k in ('numeric_rows', 'missing_value_rows', 'invalid_time_rows', 'distinct_timestamps')})
        _verify_files(historical_files)
    rows.extend(historical_rows)
    asset_body = dict(schema_version=VERSION, files=descriptors)
    asset_bytes = canonical(asset_body)
    binding = dict(snapshot=view.name, coverage_sha256=_hash(coverage), file_catalog_sha256=_hash(catalog_file),
                   lake_manifest_sha256=_hash(manifest), taxonomy_sha256=_hash(taxonomy_file),
                   historical_manifest_sha256=_hash(lake.historical_root() / 'metadata/raw/manifest.json'),
                   asset_index_sha256=hashlib.sha256(asset_bytes).hexdigest())
    packet = _build_packet(rows, descriptors, taxonomy, binding)
    _write(root / 'source-assets.json', asset_body)
    _write(root / 'inventory.json', packet)
    return packet


def public_catalog(output_root=None):
    """Read the precomputed metadata snapshot: no raw hashes, queries or writes."""
    path = _safe(Path(output_root or ROOT) / 'inventory.json', output_root or ROOT)
    if not path.is_file():
        raise DataError('ALL_OBSERVATION_INVENTORY_NOT_PREPARED', 503)
    packet = json.loads(path.read_bytes())
    expected = packet.get('inventory_sha256')
    if expected != digest({k: v for k, v in packet.items() if k not in {'inventory_sha256', 'catalog_sha256'}}):
        raise DataError('ALL_OBSERVATION_INVENTORY_CHANGED')
    packet['choices'] = packet['channels']
    return packet


catalog = public_catalog


def _private_assets(root, catalog):
    path = _safe(Path(root) / 'source-assets.json', root)
    if _hash(path) != catalog['binding']['asset_index_sha256']:
        raise DataError('ALL_OBSERVATION_ASSET_INDEX_CHANGED')
    return json.loads(path.read_bytes())['files']


@lru_cache(maxsize=65536)
def _verify_hash(path_text, mtime_ns, size, sha256):
    if _hash(path_text) != sha256:
        raise DataError('ALL_OBSERVATION_PARQUET_HASH_CHANGED')


def _verify_files(files):
    for file in files:
        path = _safe(file['path'], file['root'])
        stat = path.stat()
        if (stat.st_size, stat.st_mtime_ns) != (file['bytes'], file['mtime_ns']):
            raise DataError('ALL_OBSERVATION_SOURCE_CHANGED_AFTER_INVENTORY')
        _verify_hash(str(path), stat.st_mtime_ns, stat.st_size, file['sha256'])


def _select_assets(assets, choice, start, end):
    selected = []
    for file in assets:
        if file['source'] != choice['source']:
            continue
        if file.get('station') not in (None, choice['station']) or file.get('item') not in (None, choice['item']):
            continue
        if file.get('available_start') and file.get('available_end'):
            if _stamp(file['available_end']) < start or _stamp(file['available_start']) >= end:
                continue
        elif file.get('month') and not start.strftime('%Y-%m') <= file['month'] <= (end - timedelta(microseconds=1)).strftime('%Y-%m'):
            continue
        selected.append(file)
    return selected


def _normalize(connection, files, source):
    import pyarrow as pa
    connection.read_parquet([f['path'] for f in files], hive_partitioning=False,
                            filename=True, file_row_number=True, union_by_name=True).create_view('all_raw')
    columns = {r[0] for r in connection.execute('DESCRIBE all_raw').fetchall()}

    def col(name):
        return '"' + name + '"' if name in columns else 'NULL::VARCHAR'

    if source == 'GD_OBS_ST_MONTHLY':
        select = "trim(station_raw) station_code,trim(item_raw) item_code,time_raw clock_raw,value_raw,qc_raw source_qc_raw,mq_raw source_mq_raw,NULL::VARCHAR depth_step,NULL::VARCHAR depth_from,NULL::VARCHAR depth_to"
        extra = " WHERE record_class='OBSERVATION_SHAPED_UNVALIDATED'"
    elif source == 'HISTORICAL_RECONCILED':
        select = 'station_id_raw station_code,item_code_raw item_code,observed_at_raw clock_raw,value_raw,qc1_raw source_qc_raw,qc2_raw source_mq_raw,NULL::VARCHAR depth_step,NULL::VARCHAR depth_from,NULL::VARCHAR depth_to'
        extra = ''
    else:
        if 'FROM_DEPTH' in columns and 'FR_DEPTH' in columns:
            raise DataError('ALL_OBSERVATION_DEPTH_ALIAS_CONFLICT')
        from_depth = 'FROM_DEPTH' if 'FROM_DEPTH' in columns else 'FR_DEPTH'
        select = 'trim(OBS_POST_ID) station_code,trim(OBS_ITEM_CODE) item_code,OBS_TIME clock_raw,OBS_VALUE value_raw,' + ','.join(
            col(name) + ' ' + alias for name, alias in [('QC_FLAG', 'source_qc_raw'), ('MQC_FLAG', 'source_mq_raw'),
                                                     ('WATER_STEP', 'depth_step'), (from_depth, 'depth_from'), ('TO_DEPTH', 'depth_to')])
        extra = ''
    connection.execute('CREATE VIEW normalized AS SELECT ' + select + ',filename,file_row_number FROM all_raw' + extra)
    connection.register('asset_map', pa.Table.from_pylist([dict(filename=f['path'], file_index=f['file_index']) for f in files]))


def _select_raw(connection, files, choice, first, last):
    _normalize(connection, files, choice['source'])
    where = 'station_code=? AND item_code=? AND regexp_full_match(CAST(clock_raw AS VARCHAR),?) AND try_cast(clock_raw AS TIMESTAMP)>=?::TIMESTAMP AND try_cast(clock_raw AS TIMESTAMP)<?::TIMESTAMP'
    args = [choice['station'], choice['item'], CLOCK.pattern, first.isoformat(), last.isoformat()]
    for depth in DEPTH_KEYS:
        where += ' AND ' + depth + ' IS NOT DISTINCT FROM ?'
        args.append(choice['grain'][depth])
    connection.execute('CREATE TABLE selected AS SELECT try_cast(clock_raw AS TIMESTAMP) native_clock,try_cast(value_raw AS DOUBLE) value_numeric,asset_map.file_index,file_row_number,source_qc_raw,source_mq_raw FROM normalized JOIN asset_map USING(filename) WHERE ' + where + ' LIMIT 20000001', args)
    if connection.execute('SELECT count(*) FROM selected').fetchone()[0] > 20_000_000:
        raise DataError('ALL_OBSERVATION_RAW_SELECTION_RESOURCE_BOUND', 422)


def _sampling(root, catalog, choice, assets, start, end):
    files = _select_assets(assets, choice, start, end)
    if not files:
        raise DataError('ALL_OBSERVATION_TRAIN_CLOCK_SOURCE_UNAVAILABLE', 422)
    _verify_files(files)
    identity = dict(choice_id=choice['choice_id'], train_start=start.isoformat(), train_end=end.isoformat(),
                    files=[dict(file_index=f['file_index'], sha256=f['sha256']) for f in files],
                    numerical_producer_file_sha256=_hash(__file__))
    path = _safe(Path(root) / 'sampling' / (digest(identity) + '.json'), root)
    if path.exists():
        policy = json.loads(path.read_bytes())
        if policy['policy_sha256'] != digest({k: v for k, v in policy.items() if k != 'policy_sha256'}):
            raise DataError('ALL_OBSERVATION_SAMPLING_POLICY_CHANGED')
        return policy, files
    with _connection() as connection:
        _select_raw(connection, files, choice, start, end)
        histogram = connection.execute("SELECT delta_seconds,count(*) n FROM (SELECT epoch(native_clock-lag(native_clock) OVER(ORDER BY native_clock)) delta_seconds FROM (SELECT DISTINCT native_clock FROM selected)) WHERE delta_seconds>0 GROUP BY delta_seconds ORDER BY n DESC,delta_seconds ASC LIMIT 50").fetchall()
    if not histogram or not 0 < float(histogram[0][0]) <= 3600:
        raise DataError('ALL_OBSERVATION_TRAIN_NATIVE_CADENCE_UNRESOLVED_FOR_HOUR_MEAN', 422)
    cadence = float(histogram[0][0])
    policy = dict(schema_version=VERSION, identity=identity, cadence_fit='TRAIN_CLOCKS_ONLY',
                  native_cadence_seconds=cadence, native_interval_histogram=[dict(seconds=float(d), count=int(n)) for d, n in histogram],
                  expected_samples_per_hour=3600 / cadence, minimum_unique_finite_clocks=max(1, math.ceil(.5 * 3600 / cadence)),
                  fraction_of_expected=.5, official_qc_rule=False, approved=False,
                  duplicate_policy='IDENTICAL_FINITE_VALUES_AT_EXACT_CLOCK_DEDUPLICATE;CONFLICT_EXCLUDES_WHOLE_HOUR',
                  missing_policy='NO_INTERPOLATION_NO_FORWARD_FILL',
                  sentinel_policy='UNKNOWN_FINITE_SENTINELS_NOT_INFERRED_OR_REPLACED',
                  unit_conversion_applied=False, physical_sensor_continuity_approved=False)
    policy['policy_sha256'] = digest(policy)
    _write(path, policy)
    _verify_files(files)
    return policy, files


def _ceil_hour(stamp):
    floor = stamp.replace(minute=0, second=0, microsecond=0)
    return floor if floor == stamp else floor + timedelta(hours=1)


def _hour_rows(connection, choice, policy, first, last, max_rows):
    connection.execute('CREATE TABLE clocks AS SELECT native_clock,min(value_numeric) FILTER(WHERE isfinite(value_numeric)) value_numeric,(min(value_numeric) FILTER(WHERE isfinite(value_numeric))<>max(value_numeric) FILTER(WHERE isfinite(value_numeric))) value_conflict,count(*) raw_count FROM selected GROUP BY native_clock')
    result = connection.execute("SELECT date_trunc('hour',native_clock)+INTERVAL 1 HOUR hour_end,avg(value_numeric) FILTER(WHERE NOT coalesce(value_conflict,false)) mean_value,count(value_numeric) FILTER(WHERE NOT coalesce(value_conflict,false)) unique_count,count(*) FILTER(WHERE value_conflict) conflicts,sum(raw_count) raw_rows FROM clocks GROUP BY hour_end ORDER BY hour_end").fetchall()
    provenance = defaultdict(list)
    for stamp, index, low, high, count in connection.execute("SELECT date_trunc('hour',native_clock)+INTERVAL 1 HOUR hour_end,file_index,min(file_row_number),max(file_row_number),count(*) FROM selected GROUP BY hour_end,file_index ORDER BY hour_end,file_index").fetchall():
        provenance[_iso(stamp)].append(dict(file_index=int(index), first_parquet_row_number=int(low),
                last_parquet_row_number=int(high), matching_raw_rows=int(count),
                locator='RANGE_PLUS_EXACT_CHANNEL_AND_NATIVE_BIN_PREDICATE'))
    rows, audit = [], Counter()
    for stamp, mean, count, conflicts, raw_rows in result:
        if not first <= stamp < last:
            continue
        audit['observed_hour_bins'] += 1
        audit['selected_raw_rows'] += int(raw_rows)
        audit['conflicting_native_clocks'] += int(conflicts)
        if conflicts:
            audit['conflicting_hour_bins_excluded'] += 1
            continue
        if count < policy['minimum_unique_finite_clocks'] or mean is None or not math.isfinite(mean):
            audit['insufficient_finite_hour_bins_excluded'] += 1
            continue
        literal = _iso(stamp)
        refs = provenance[literal]
        identity = dict(choice_id=choice['choice_id'], sampling_policy_sha256=policy['policy_sha256'],
                        hour_end=literal, source_refs=refs, mean_value=float(mean))
        rows.append(dict(row_id=digest(identity), observed_at_native=literal, value=float(mean),
                         unique_finite_observations=int(count), matching_raw_rows=int(raw_rows), source_refs=refs))
    if len(rows) > max_rows:
        raise DataError('ALL_OBSERVATION_HOURLY_ROW_BOUND_EXCEEDED', 422)
    if not rows:
        raise DataError('ALL_OBSERVATION_NO_QUALIFIED_HOURLY_VALUES', 422)
    for name in ('source_qc_raw', 'source_mq_raw'):
        audit[name + '_literal_counts'] = [dict(literal=literal, rows=int(n)) for literal, n in connection.execute('SELECT ' + name + ',count(*) FROM selected GROUP BY ' + name + ' ORDER BY ' + name + ' NULLS FIRST').fetchall()]
    audit['qualified_hour_bins'] = len(rows)
    return rows, dict(audit)


def load_scalar_series(choice_id, start, end, max_rows=80000, *, aggregation='COMPLETED_HOUR_MEAN',
                       sampling_train_start='2023-01-01T00:00:00', sampling_train_end='2025-01-01T00:00:00', output_root=None):
    """Return start<=native hour-end<end, with compact hash-bound raw lineage."""
    root = Path(output_root or ROOT)
    first, last = _stamp(start), _stamp(end)
    train_first, train_last = _stamp(sampling_train_start), _stamp(sampling_train_end)
    if first >= last or train_first >= train_last or train_last > last:
        raise DataError('ALL_OBSERVATION_WINDOW_OR_TRAIN_BOUNDARY_INVALID', 422)
    if aggregation != 'COMPLETED_HOUR_MEAN' or type(max_rows) is not int or not 1 <= max_rows <= 80000:
        raise DataError('ALL_OBSERVATION_UNSUPPORTED_AGGREGATION_OR_ROW_BOUND', 422)
    catalog = public_catalog(root)
    choice = next((c for c in catalog['channels'] if c['choice_id'] == choice_id), None)
    if choice is None:
        raise DataError('ALL_OBSERVATION_CHOICE_STALE_OR_UNKNOWN')
    if choice.get('representation') != 'SCALAR' or choice.get('scalar_forecast_eligible') is not True:
        raise DataError('ALL_OBSERVATION_NONSCALAR_OR_UNVERIFIED_TARGET_BLOCKED', 422)
    assets = _private_assets(root, catalog)
    policy, cadence_files = _sampling(root, catalog, choice, assets, train_first, train_last)
    raw_first, raw_last = _ceil_hour(first) - timedelta(hours=1), _ceil_hour(last) - timedelta(hours=1)
    if raw_first >= raw_last:
        raise DataError('ALL_OBSERVATION_WINDOW_HAS_NO_COMPLETED_HOUR_LABEL', 422)
    selected_files = _select_assets(assets, choice, raw_first, raw_last)
    if not selected_files:
        raise DataError('ALL_OBSERVATION_SOURCE_WINDOW_EMPTY', 422)
    _verify_files(selected_files)
    with _connection() as connection:
        _select_raw(connection, selected_files, choice, raw_first, raw_last)
        rows, audit = _hour_rows(connection, choice, policy, first, last, max_rows)
    _verify_files([*cadence_files, *selected_files])
    if public_catalog(root)['inventory_sha256'] != catalog['inventory_sha256']:
        raise DataError('ALL_OBSERVATION_INVENTORY_CHANGED_DURING_READ')
    packet = dict(schema_version=VERSION, choice=choice,
                  files=list({f['file_index']: f for f in [*cadence_files, *selected_files]}.values()),
                  rows=rows, catalog_sha256=catalog['inventory_sha256'], inventory_sha256=catalog['inventory_sha256'],
                  sampling_policy=policy, aggregation=dict(method='COMPLETED_HOUR_MEAN', label='HOUR_END',
                    source_interval='[h,h+1h)', return_bounds='start<=hour_end<end', instantaneous_value=False),
                  selection=dict(start=first.isoformat(), end=last.isoformat(), end_boundary='EXCLUSIVE'),
                  audit=audit, unit=None, approved=False, production_eligible=False, operational_writes=0,
                  source_qc_interpreted=False, source_units_approved=False, physical_sensor_validity_approved=False,
                  source_refs_replay='PARQUET_FILE_HASH_PLUS_EXACT_SOURCE_STATION_ITEM_GRAIN_NATIVE_HOUR_BIN_AND_DEDUP_POLICY')
    packet['dataset_sha256'] = digest(packet)
    binary = gzip.compress(canonical(packet), mtime=0)
    path = _safe(root / 'hourly-series' / (packet['dataset_sha256'] + '.json.gz'), root)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.' + secrets.token_hex(8) + '.tmp')
    with temporary.open('xb') as stream:
        stream.write(binary)
    os.replace(temporary, path)
    packet['lineage_manifest'] = dict(path=str(path), sha256=hashlib.sha256(binary).hexdigest(),
                                    format='GZIP_CANONICAL_JSON', row_count=len(rows), original_raw_values_copied=False)
    return packet
