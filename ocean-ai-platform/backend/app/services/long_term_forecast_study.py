"""Read-only publication of the all-station long-horizon development campaign.

The requested matrix is not a trained model registry. Source preparation and
local workers publish hashed receipts; a missing receipt never becomes a zero
error, a successful fit, or an approved operational model.
"""
from pathlib import Path
from datetime import timedelta
import hashlib
import json
import os
import re

from app.services import prediction_lab as lab

ROOT = Path(os.getenv('LONG_TERM_STUDY_ROOT', r'D:\AI_Observation\outputs\long-term-forecast-studies'))
VERSION = 'long-term-forecast-campaign-1'
IDENTIFIER = re.compile(r'^long-study-[0-9a-f]{20}$')
STATION = re.compile(r'^[A-Za-z0-9_]{1,40}$')
FAMILIES = ['Persistence', 'SeasonalNaive', 'Harmonic', 'Ridge',
            'HistGradientBoosting', 'XGBoost', 'LightGBM', 'LSTM', 'GRU',
            'TCN', 'PatchTST', 'iTransformer']
LOOKBACKS = [6, 12, 24, 48, 72, 168]
HORIZONS = [7, 14, 30]
STATES = {'REQUESTED', 'PREPARING_DATA', 'DATA_BLOCKED', 'READY', 'RUNNING',
          'SELECTOR_FROZEN', 'EVALUATING', 'SUCCEEDED', 'PARTIAL', 'FAILED'}
POLICY_KEYS = {'train_start', 'train_end', 'validation_start', 'validation_end',
               'test_start', 'test_end', 'target_support_end', 'clock_basis',
               'aggregation', 'minimum_unique_samples_per_hour',
               'minimum_month_coverage_fraction', 'minimum_training_months',
               'origin_stride_hours', 'no_imputation', 'source_priority',
               'direction_encoding', 'test_eligibility_mode', 'preparation_sha256',
               'source_hourly_sampling_policies'}


def _public(value):
    """Do not publish private producer fields, including in nested job records."""
    if isinstance(value, dict):
        return {key: _public(item) for key, item in value.items()
                if not re.search(r'path|root|token|credential|password|secret|raw_arrays|source_rows|coefficients|state_dict', key, re.I)}
    if isinstance(value, list):
        return [_public(item) for item in value]
    if isinstance(value, str) and (re.search(r'(?:[A-Za-z]:[\\/]|^/|^\\\\)', value)
                                  or value.startswith('prediction-lab-')):
        return '[PRIVATE]'
    return value


def _safe(path):
    path = Path(path).absolute()
    root = ROOT.absolute()
    if not path.resolve().is_relative_to(root.resolve()):
        raise lab.LabError('LONG_STUDY_PATH_INVALID', 422)
    if any(p.is_symlink() or getattr(p, 'is_junction', lambda: False)()
           for p in [path, *path.parents]):
        raise lab.LabError('LONG_STUDY_REPARSE_REJECTED')
    return path


def _folder(study_id):
    if not IDENTIFIER.fullmatch(str(study_id)):
        raise lab.LabError('LONG_STUDY_ID_INVALID', 422)
    return _safe(ROOT / study_id)


def _read(path):
    try:
        envelope = json.loads(_safe(path).read_bytes())
        body = envelope['payload']
        if envelope['sha256'] != lab.digest(body):
            raise lab.LabError('LONG_STUDY_RECORD_HASH_MISMATCH')
        return body
    except lab.LabError:
        raise
    except (OSError, ValueError, KeyError, TypeError):
        raise lab.LabError('LONG_STUDY_RECORD_UNAVAILABLE', 404) from None


def _save(path, body, *, immutable=False):
    lab._write(_safe(path), {'payload': body, 'sha256': lab.digest(body)}, immutable=immutable)


def register_request(stations, *, inventory_sha256, preparation_policy):
    """Local CLI only. Freeze requested scope, not an unverified training dataset."""
    if not isinstance(stations, list) or not stations or len(stations) > 2000:
        raise lab.LabError('LONG_STUDY_STATION_SCOPE_INVALID', 422)
    codes = sorted(set(stations))
    if len(codes) != len(stations) or any(not STATION.fullmatch(s) for s in codes):
        raise lab.LabError('LONG_STUDY_STATION_SCOPE_INVALID', 422)
    if not re.fullmatch(r'[0-9a-f]{64}', inventory_sha256):
        raise lab.LabError('LONG_STUDY_INVENTORY_HASH_INVALID', 422)
    if not isinstance(preparation_policy, dict) or set(preparation_policy) - POLICY_KEYS:
        raise lab.LabError('LONG_STUDY_POLICY_INVALID', 422)
    request = dict(schema_version=VERSION, stations=codes, inventory_sha256=inventory_sha256,
                   minimum_training_years=10, horizons_days=HORIZONS, lookback_hours=LOOKBACKS,
                   families=FAMILIES, scopes=['LOCAL', 'POOLED'],
                   feature_sets=['UNIVARIATE', 'MULTIVARIATE'],
                   target_modes=['DIRECT', 'HARMONIC_RESIDUAL'], primary_seeds=[20261209],
                   astronomical_reference_required=True, preparation_policy=preparation_policy,
                   source='ACTUAL', simulated_included=False,
                   selection_split='VALIDATION_ONLY', test_reselection=False,
                   common_test_membership='FIXED_BEFORE_PERFORMANCE_MAX_LOOKBACK_AND_ALL_FEATURES',
                   dataset_frozen=False, production_approved=False, operational_writes=0)
    study_id = 'long-study-' + lab.digest(request)[:20]
    folder = _folder(study_id)
    _save(folder / 'request.json', request, immutable=True)
    if not (folder / 'status.json').exists():
        update(study_id, status='REQUESTED', phase='SOURCE_PREPARATION',
               created_at=lab.now(), completed_jobs=0, failed_jobs=0, total_jobs=None,
               data_complete=False, selection_frozen=False, test_evaluated=False,
               full_requested_scope_completed=False, stations=[])
    return get(study_id)


def update(study_id, **values):
    """Local producer API; browser routes never expose mutation or training."""
    folder = _folder(study_id)
    status = _read(folder / 'status.json') if (folder / 'status.json').exists() else {}
    status.update(values, updated_at=lab.now())
    if status.get('status') not in STATES:
        raise lab.LabError('LONG_STUDY_STATUS_INVALID', 422)
    for key in ['completed_jobs', 'failed_jobs', 'total_jobs']:
        if status.get(key) is not None and (type(status[key]) is not int or status[key] < 0):
            raise lab.LabError('LONG_STUDY_JOB_COUNTS_INVALID', 422)
    if status.get('status') == 'SUCCEEDED' and not all(status.get(k) is True for k in
            ['data_complete', 'selection_frozen', 'test_evaluated', 'full_requested_scope_completed']):
        raise lab.LabError('LONG_STUDY_COMPLETION_EVIDENCE_REQUIRED', 422)
    if status.get('status') == 'SUCCEEDED' and (not status.get('total_jobs')
            or status.get('completed_jobs') != status['total_jobs'] or status.get('failed_jobs') != 0
            or any(not re.fullmatch(r'[0-9a-f]{64}', str(status.get(k, '')))
                   for k in ['report_sha256', 'selector_sha256'])):
        raise lab.LabError('LONG_STUDY_COMPLETION_EVIDENCE_REQUIRED', 422)
    _save(folder / 'status.json', status)
    return status


def publish_preparation(study_id, readiness):
    """Publish explicit station outcomes, keeping paths/raw observations private."""
    request = _read(_folder(study_id) / 'request.json')
    allowed = set(request['stations'])
    stations = readiness.get('stations', [])
    if not isinstance(stations, list) or len(stations) > len(allowed):
        raise lab.LabError('LONG_STUDY_PREPARATION_SCOPE_INVALID', 422)
    result = []
    seen = set()
    for row in stations:
        code = row.get('station_code')
        if code not in allowed or code in seen:
            raise lab.LabError('LONG_STUDY_PREPARATION_SCOPE_INVALID', 422)
        seen.add(code)
        entry = {key: row[key] for key in ['station_code', 'source_family', 'item_code',
            'readiness_status', 'years_with_finite', 'train_qualified_hours',
            'validation_qualified_hours', 'test_qualified_hours', 'common_test_origins',
            'qualified_training_months', 'effective_training_months', 'reason_codes'] if key in row}
        result.append(entry)
    complete = readiness.get('complete') is True
    if complete and seen != allowed:
        raise lab.LabError('LONG_STUDY_ALL_STATIONS_REQUIRED', 422)
    progress = {key: readiness[key] for key in ['source_files', 'source_bytes',
        'scanned_files', 'scanned_bytes', 'attempted_files', 'verified_files',
        'failed_files', 'verified_bytes'] if key in readiness}
    return update(study_id, status='READY' if complete and any(r.get('readiness_status') == 'READY' for r in result)
                  else 'DATA_BLOCKED' if complete else 'PREPARING_DATA',
                  data_complete=complete, stations=sorted(result, key=lambda r: r['station_code']),
                  preparation=progress, preparation_sha256=lab.digest(readiness))


def get(study_id):
    folder = _folder(study_id)
    request = _read(folder / 'request.json')
    status = _read(folder / 'status.json')
    # A status producer cannot inject credentials, private paths or raw arrays.
    public_keys = ['status', 'phase', 'created_at', 'updated_at', 'started_at', 'finished_at',
                   'completed_jobs', 'failed_jobs', 'total_jobs', 'data_complete',
                   'selection_frozen', 'test_evaluated', 'full_requested_scope_completed',
                   'stations', 'preparation', 'preparation_sha256', 'current_job',
                   'training', 'report_sha256', 'selector_sha256', 'error_code', 'job_counts', 'superseded_by',
                   'metrics_manifest_sha256']
    public = {key: status[key] for key in public_keys if key in status}
    comparison = comparison_catalog(study_id, status=status)
    return dict(schema_version=VERSION, study_id=study_id, request_sha256=lab.digest(request),
                request=_public(request), markers=lab.markers(), source='ACTUAL', **_public(public), **comparison)


def comparison_catalog(study_id, *, status=None):
    folder = _folder(study_id)
    path = folder / 'comparisons' / 'index.json'
    if not path.exists():
        return dict(comparison_index_sha256=None, comparison_views=[])
    status = status if status is not None else _read(folder / 'status.json')
    index = _read(path)
    if index.get('schema_version') != 'long-term-comparison-index-1' or not isinstance(index.get('views'), list):
        raise lab.LabError('LONG_STUDY_COMPARISON_INDEX_INVALID')
    station_scope = set(_read(folder / 'request.json')['stations'])
    from app.services.long_term_forecast_runner import experiment_grid
    experiments = {spec['experiment_key']: spec for spec in experiment_grid()}
    views = []
    seen = set()
    for value in index['views']:
        view_id = value.get('view_id')
        if (not re.fullmatch(r'[0-9a-f]{20}', str(view_id)) or view_id in seen
                or value.get('split') not in {'VALIDATION', 'TEST'}
                or value.get('horizon_days') not in HORIZONS
                or value.get('lookback_hours') not in LOOKBACKS
                or value.get('scope') not in {'LOCAL', 'POOLED'}
                or value.get('features') not in {'UNIVARIATE', 'MULTIVARIATE'}
                or value.get('target_mode') not in {'DIRECT', 'HARMONIC_RESIDUAL'}
                or not STATION.fullmatch(str(value.get('station_code')))
                or value.get('station_code') not in station_scope):
            raise lab.LabError('LONG_STUDY_COMPARISON_INDEX_INVALID')
        seen.add(view_id)
        if value['split'] == 'TEST' and status.get('selection_frozen') is not True:
            raise lab.LabError('LONG_STUDY_TEST_NOT_RELEASED')
        descriptor = value.get('file', {})
        if (not re.fullmatch(r'[A-Za-z0-9_.-]{1,160}\.npz', str(descriptor.get('name', '')))
                or not re.fullmatch(r'[0-9a-f]{64}', str(descriptor.get('sha256', '')))
                or not isinstance(value.get('models'), list) or not value['models']
                or type(value.get('rows')) is not int or not 0 < value['rows'] <= 100000):
            raise lab.LabError('LONG_STUDY_COMPARISON_INDEX_INVALID')
        models = []
        keys = set()
        for model in value['models']:
            key = model.get('experiment_key')
            if (not isinstance(key, str) or not re.fullmatch(r'[A-Za-z0-9_.:|\-]{1,180}', key)
                    or key in keys or model.get('family') not in FAMILIES
                    or not re.fullmatch(r'[0-9a-f]{64}', str(model.get('checkpoint_sha256', '')))):
                raise lab.LabError('LONG_STUDY_COMPARISON_MODEL_INVALID')
            keys.add(key)
            spec = experiments.get(key)
            if spec is None or spec['family'] != model['family']:
                raise lab.LabError('LONG_STUDY_COMPARISON_MODEL_INVALID')
            if spec['family'] not in {'Persistence', 'SeasonalNaive', 'Harmonic'} and any(
                    spec[k] != value[v] for k, v in [('mode', 'scope'), ('features', 'features'),
                        ('lookback_hours', 'lookback_hours'), ('target_mode', 'target_mode')]):
                raise lab.LabError('LONG_STUDY_COMPARISON_MODEL_SCOPE_INVALID')
            models.append({k: model[k] for k in ['experiment_key', 'family', 'config_id',
                'checkpoint_sha256', 'selection_split', 'metrics', 'parameters', 'elapsed_seconds',
                'train_rows', 'validation_rows', 'actual_epochs', 'best_epoch', 'stop_reason',
                'effective_features', 'multivariate_covariates_used', 'cross_variable_mixing',
                'comparison_role'] if k in model})
        views.append({**{key: value[key] for key in ['view_id', 'split', 'station_code', 'scope',
            'features', 'lookback_hours', 'target_mode', 'horizon_days', 'rows']},
            'models': models, 'file_sha256': descriptor['sha256']})
    return dict(comparison_index_sha256=lab.digest(index), comparison_views=_public(views))


def compare(lab_id, token, study_id, view_id, expected_index_sha256, expected_file_sha256,
            experiment_keys, limit=2000, offset=0):
    """Capability-scoped actual/predicted pairs; no fit, selection or TEST opening."""
    import numpy as np
    lab._session(lab_id, token)
    folder = _folder(study_id)
    status = _read(folder / 'status.json')
    catalog = comparison_catalog(study_id, status=status)
    if catalog['comparison_index_sha256'] != expected_index_sha256:
        raise lab.LabError('LONG_STUDY_COMPARISON_INDEX_CHANGED')
    public = next((v for v in catalog['comparison_views'] if v['view_id'] == view_id), None)
    if public is None:
        raise lab.LabError('LONG_STUDY_COMPARISON_NOT_FOUND', 404)
    if public['file_sha256'] != expected_file_sha256:
        raise lab.LabError('LONG_STUDY_COMPARISON_FILE_CHANGED')
    if (not isinstance(experiment_keys, list) or not 1 <= len(experiment_keys) <= 12
            or len(set(experiment_keys)) != len(experiment_keys)
            or set(experiment_keys) - {m['experiment_key'] for m in public['models']}
            or type(limit) is not int or not 1 <= limit <= 2000 or type(offset) is not int or offset < 0):
        raise lab.LabError('LONG_STUDY_COMPARISON_SCOPE_INVALID', 422)
    index = _read(folder / 'comparisons' / 'index.json')
    if lab.digest(index) != expected_index_sha256:
        raise lab.LabError('LONG_STUDY_COMPARISON_INDEX_CHANGED')
    private = next(v for v in index['views'] if v['view_id'] == view_id)
    path = _safe(folder / 'comparisons' / private['file']['name'])
    try:
        with path.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != expected_file_sha256:
                raise lab.LabError('LONG_STUDY_COMPARISON_FILE_CHANGED')
            stream.seek(0)
            with np.load(stream, allow_pickle=False) as data:
                n = public['rows']; m = len(public['models'])
                if set(data.files) != {'origin_times', 'target_times', 'pair_ids', 'actual', 'predictions'}:
                    raise lab.LabError('LONG_STUDY_COMPARISON_ARRAYS_INVALID')
                origins, targets, ids = [data[k] for k in ['origin_times', 'target_times', 'pair_ids']]
                actual, predictions = data['actual'], data['predictions']
                if (any(a.shape != (n,) for a in [origins, targets, ids, actual])
                        or predictions.shape != (n, m) or not np.isfinite(actual).all()
                        or not np.isfinite(predictions).all() or len(set(ids.tolist())) != n):
                    raise lab.LabError('LONG_STUDY_COMPARISON_ARRAYS_INVALID')
                parsed = [lab._native(str(t)) for t in origins]
                if any(a >= b for a, b in zip(parsed, parsed[1:])):
                    raise lab.LabError('LONG_STUDY_COMPARISON_CLOCK_ORDER_INVALID')
                if any(lab._native(str(t)) - o != timedelta(days=public['horizon_days'])
                       for o, t in zip(parsed, targets)):
                    raise lab.LabError('LONG_STUDY_COMPARISON_HORIZON_INVALID')
                policy = _read(folder / 'request.json')['preparation_policy']
                begin = policy['validation_start'] if public['split'] == 'VALIDATION' else policy['test_start']
                end = policy['validation_end'] if public['split'] == 'VALIDATION' else policy['test_end']
                target_end = policy['validation_end'] if public['split'] == 'VALIDATION' else policy['target_support_end']
                if any(not lab._native(begin) <= o < lab._native(end) or lab._native(str(t)) >= lab._native(target_end)
                       for o, t in zip(parsed, targets)):
                    raise lab.LabError('LONG_STUDY_COMPARISON_SPLIT_INVALID')
                columns = {key: next(i for i, model in enumerate(public['models']) if model['experiment_key'] == key)
                           for key in experiment_keys}
                persistence = next((j for j, model in enumerate(public['models']) if model['family'] == 'Persistence'), None)
                denominator = float(np.sqrt(np.mean((predictions[:, persistence] - actual) ** 2))) if persistence is not None else None
                measured = []
                for key, j in columns.items():
                    error = predictions[:, j] - actual
                    rmse = float(np.sqrt(np.mean(error ** 2)))
                    measured.append({**next(model for model in public['models'] if model['experiment_key'] == key),
                        'metrics': dict(mae=float(np.mean(np.abs(error))), rmse=rmse, bias=float(np.mean(error)),
                            skill_vs_persistence=1-rmse/denominator if denominator is not None and denominator > 0 else None,
                            rows=n, basis='FULL_VIEW_COMMON_POPULATION')})
                rows = [dict(pair_id=str(ids[i]), origin_time=str(origins[i]), target_time=str(targets[i]),
                             actual=float(actual[i]), predictions={key: float(predictions[i, j]) for key, j in columns.items()})
                        for i in range(offset, min(n, offset + limit))]
    except lab.LabError:
        raise
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        raise lab.LabError('LONG_STUDY_COMPARISON_ARRAYS_INVALID') from None
    return dict(schema_version='long-term-forecast-comparison-1', study_id=study_id,
                index_sha256=expected_index_sha256, file_sha256=expected_file_sha256,
                **{k: public[k] for k in ['view_id', 'split', 'station_code', 'scope', 'features',
                    'lookback_hours', 'target_mode', 'horizon_days']},
                models=measured,
                total_rows=n, offset=offset, returned_rows=len(rows), rows=rows,
                unit=None, clock_basis='NATIVE_HOUR_AGGREGATION_END_LABEL', markers=lab.markers())


def list_studies():
    rows = []
    if ROOT.exists():
        _safe(ROOT)
        for folder in sorted(ROOT.iterdir(), reverse=True):
            if not IDENTIFIER.fullmatch(folder.name):
                continue
            try:
                value = get(folder.name)
                rows.append({key: value.get(key) for key in ['study_id', 'status', 'phase',
                    'request_sha256', 'completed_jobs', 'total_jobs', 'updated_at']})
            except lab.LabError:
                rows.append(dict(study_id=folder.name, status='INVALID'))
    rows.sort(key=lambda r: (r.get('phase') != 'SUPERSEDED_BEFORE_TRAINING', r.get('updated_at') or ''), reverse=True)
    return dict(schema_version=VERSION, studies=rows[:20], markers=lab.markers())
