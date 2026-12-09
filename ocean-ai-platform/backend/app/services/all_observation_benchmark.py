"""Actual-source scalar forecasts with a persisted validation-before-TEST gate.

This is a development comparison, not a claim of a universally optimal model or
an operational approval. Direction, vector, spatial and profile targets require
their own representation and loss contracts and cannot enter this scalar runner.
No existing prediction or long-term training kernel is modified by this service.
"""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import hashlib
import importlib.metadata
import json
import math
import os
from pathlib import Path
import platform
import re
import shutil
import time

import numpy as np

from app.core.atomic_io import replace_with_retry
from app.services.prediction_lab import LabError


VERSION = 'all-observation-benchmark-1'
DEFAULT_ROOT = Path('D:/AI_Observation/outputs/all-observation-benchmarks')
_ID = re.compile(r'abench-[0-9a-f]{24}')
_TASK = re.compile(r'channel-[0-9a-f]{20}')
_NEURAL = {'LSTM', 'GRU', 'TCN', 'PatchTST', 'CNNLSTM', 'TFT', 'iTransformer'}
_BASELINES = {'Persistence', 'SeasonalNaive', 'MovingAverage', 'Harmonic'}
MARKERS = dict(development_only=True, production_eligible=False, source='ACTUAL',
               is_sample=False, operational_writes=0, model_registry_writes=0,
               final_qc_writes=0, training_queue_writes=0)


class BenchmarkError(LabError):
    def __init__(self, code, status=422):
        super().__init__(code)
        self.code, self.status = code, status


def _now():
    return datetime.now(timezone.utc).isoformat()


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(',', ':')).encode('utf8')


def _digest(value):
    return hashlib.sha256(_canonical(value)).hexdigest()


def _hash(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _save(path, value, immutable=False):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    binary = _canonical(value)
    if immutable and path.exists():
        if path.read_bytes() != binary:
            raise BenchmarkError('IMMUTABLE_RECORD_CHANGED', 409)
        return _hash(path)
    temp = path.with_name(path.name + f'.{os.getpid()}.{time.time_ns()}.tmp')
    temp.write_bytes(binary); replace_with_retry(temp, path)
    return hashlib.sha256(binary).hexdigest()


def _read(path):
    return json.loads(Path(path).read_bytes())


def _native(value):
    if not isinstance(value, str):
        raise BenchmarkError('NATIVE_CLOCK_REQUIRED')
    try:
        stamp = datetime.fromisoformat(value)
    except ValueError:
        raise BenchmarkError('NATIVE_CLOCK_INVALID') from None
    if stamp.tzinfo is not None or stamp.microsecond:
        raise BenchmarkError('NATIVE_CLOCK_OFFSET_OR_SUBSECOND_UNSUPPORTED')
    return stamp


def _clock(value):
    return value.isoformat(sep=' ')


def _integer(value, low, high, name):
    if type(value) is not int or not low <= value <= high:
        raise BenchmarkError(name + '_INVALID')
    return value


def _folder(benchmark_id, root=None):
    if not _ID.fullmatch(str(benchmark_id)):
        raise BenchmarkError('BENCHMARK_NOT_FOUND', 404)
    return Path(root or DEFAULT_ROOT) / benchmark_id


def _data():
    from app.services import all_observation_data
    return all_observation_data


def _catalog():
    return _data().public_catalog()


def _environment():
    from app.ml.prediction_adapters import available_models
    ml = Path(__file__).parents[1] / 'ml'
    kernels = {p.name: _hash(p) for p in sorted(ml.glob('*.py'))}
    kernels[Path(__file__).name] = _hash(__file__)
    data_path = Path(__file__).with_name('all_observation_data.py')
    if data_path.exists():
        kernels[data_path.name] = _hash(data_path)
    libraries = {}
    for name in ('numpy', 'scikit-learn', 'torch', 'xgboost', 'lightgbm', 'statsmodels', 'duckdb'):
        try:
            libraries[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            libraries[name] = None
    return dict(python=platform.python_version(), platform=platform.platform(),
                libraries=libraries, kernel_sha256=kernels,
                models=available_models(), cpu_training_threads=1,
                seed_policy='ONE_FIXED_PRIMARY_SEED_NO_SEED_VARIANCE_ESTIMATE')


def candidate_specs(model_ids, parameters=None):
    """Expand Ridge alphas without pretending unavailable adapters were trained."""
    from app.ml.prediction_adapters import available_models
    catalogue = {m['id']: m for m in available_models() if m['task'] == 'FORECASTING'}
    if not isinstance(model_ids, list) or not model_ids or len(set(model_ids)) != len(model_ids):
        raise BenchmarkError('MODEL_SELECTION_INVALID')
    if 'Persistence' not in model_ids:
        model_ids = ['Persistence', *model_ids]
    parameters = parameters or {}
    if not isinstance(parameters, dict) or set(parameters) - set(model_ids):
        raise BenchmarkError('MODEL_PARAMETERS_INVALID')
    specs = []
    for model in model_ids:
        if model not in catalogue:
            raise BenchmarkError('MODEL_UNKNOWN')
        defaults = {'hidden_size': 16, 'batch_size': 128} if model in _NEURAL else {}
        if model in {'TFT', 'iTransformer'}:
            defaults['n_heads'] = 2
        supplied = parameters.get(model, {})
        if not isinstance(supplied, dict):
            raise BenchmarkError('MODEL_PARAMETERS_INVALID')
        values = [{**defaults, **supplied, 'alpha': alpha} for alpha in (.1, 1., 10.)] if model == 'Ridge' else [{**defaults, **supplied}]
        for value in values:
            spec = dict(family=model, parameters=value, catalogue=catalogue[model])
            spec['candidate_id'] = model + '-' + _digest(value)[:12]
            specs.append(spec)
    return specs


def create_benchmark(request, *, root=None, catalog=None):
    """Freeze source choices and temporal protocol before any performance exists."""
    if not isinstance(request, dict) or set(request) - {'choices', 'model_ids', 'parameters',
            'lookback_steps', 'horizons_minutes', 'origin_stride_minutes', 'epochs', 'seed',
            'minimum_train_months', 'minimum_validation_months', 'minimum_test_months',
            'minimum_month_fraction', 'purpose'}:
        raise BenchmarkError('BENCHMARK_REQUEST_INVALID')
    catalogue = catalog or _catalog()
    choices = {c['choice_id']: c for c in catalogue['choices']}
    selected = request.get('choices')
    if not isinstance(selected, list) or not selected or len(selected) > 20000:
        raise BenchmarkError('SOURCE_SELECTION_INVALID')
    channels, seen = [], set()
    for selection in selected:
        if not isinstance(selection, dict) or set(selection) != {'choice_id', 'start', 'train_end', 'validation_end', 'end'}:
            raise BenchmarkError('SOURCE_WINDOW_INVALID')
        key = selection['choice_id']
        if key not in choices or key in seen:
            raise BenchmarkError('SOURCE_CHOICE_UNKNOWN_OR_DUPLICATE')
        seen.add(key)
        clocks = [_native(selection[k]) for k in ('start', 'train_end', 'validation_end', 'end')]
        if not all(a < b for a, b in zip(clocks, clocks[1:])):
            raise BenchmarkError('CHRONOLOGICAL_SPLITS_INVALID')
        normalized = dict(zip(('start', 'train_end', 'validation_end', 'end'), map(_clock, clocks)))
        channels.append(dict(task_id='channel-' + _digest({'choice_id': key, **normalized})[:20],
                             choice=choices[key], window=normalized))
    from app.ml.prediction_adapters import available_models
    models = request.get('model_ids', [m['id'] for m in available_models()
                                     if m['task'] == 'FORECASTING' and m['status'] == 'AVAILABLE'])
    horizons = request.get('horizons_minutes', [60, 360, 1440])
    if not isinstance(horizons, list) or not horizons or len(horizons) > 10 or sorted(set(horizons)) != horizons:
        raise BenchmarkError('HORIZONS_INVALID')
    for horizon in horizons:
        _integer(horizon, 1, 4320, 'HORIZON')
    purpose = request.get('purpose', 'SHORT_SEASONAL_COMPARISON')
    if purpose not in {'SHORT_SEASONAL_COMPARISON', 'IMPLEMENTATION_SMOKE_ONLY'}:
        raise BenchmarkError('PURPOSE_INVALID')
    minimums = dict(TRAIN=request.get('minimum_train_months', 12),
                    VALIDATION=request.get('minimum_validation_months', 12),
                    TEST=request.get('minimum_test_months', 6))
    for value in minimums.values():
        _integer(value, 1, 120, 'MINIMUM_MONTHS')
    fraction = request.get('minimum_month_fraction', .5)
    if isinstance(fraction, bool) or not isinstance(fraction, (float, int)) or not .1 <= fraction <= 1:
        raise BenchmarkError('MINIMUM_MONTH_FRACTION_INVALID')
    environment = _environment()
    plan = dict(schema_version=VERSION, purpose=purpose, track='SHORT_NATIVE_NUMERIC_FORECAST',
        catalog_sha256=catalogue['catalog_sha256'], channels=channels,
        candidates=candidate_specs(models, request.get('parameters')),
        protocol=dict(lookback_steps=_integer(request.get('lookback_steps', 24), 2, 168, 'LOOKBACK'),
            horizons_minutes=horizons,
            origin_stride_minutes=_integer(request.get('origin_stride_minutes', 360), 1, 4320, 'ORIGIN_STRIDE'),
            epochs=_integer(request.get('epochs', 100), 50, 300, 'EPOCHS'),
            seed=_integer(request.get('seed', 20261209), 0, 2**31-1, 'SEED'),
            feature_variant='UNIVARIATE_EXACT_CHANNEL', cross_source_pooling=False,
            minimum_months=minimums, minimum_month_fraction=float(fraction),
            minimum_origins=dict(TRAIN=60, VALIDATION=30, TEST=30),
            seasonal_period_minutes=1440, scaling='TRAIN_ONLY',
            selection_metric='VALIDATION_MEAN_ABSOLUTE_ERROR_ALL_FIXED_HORIZONS',
            selection_scope='INDEPENDENT_EXACT_SOURCE_STATION_ITEM_GRAIN',
            test_policy='ALL_CANDIDATES_CLOSED_THEN_IMMUTABLE_VALIDATION_SELECTOR_THEN_TEST',
            prior_exposure_policy='RETROSPECTIVE_REVALIDATION_NO_UNSEEN_DATA_CLAIM',
            excluded_prior_exposure_diagnostic=dict(start='2026-07-01 00:00:00',end='2026-07-10 00:00:00',
                reason='KNOWN_PREVIOUS_RAW_LAB_TRAIN_VALIDATION_TEST_EXPOSURE_POSSIBLE',
                used_for_official_test_or_selection=False),
            origin_policy='NATIVE_MIDNIGHT_ALIGNED_FIXED_STRIDE_NO_SCORE_DEPENDENT_SUBSAMPLING',
            no_imputation=True, source_clock='NATIVE_UNCONFIRMED_NO_RECEIVE_AVAILABILITY_CLAIM',
            training_options=dict(min_epochs=15, patience=10, learning_rate=.001,
                                  lr_patience=4, lr_factor=.5)),
        environment_sha256=_digest(environment), markers=MARKERS)
    benchmark_id = 'abench-' + _digest(plan)[:24]
    folder = _folder(benchmark_id, root)
    _save(folder / 'environment.json', environment, immutable=True)
    plan_sha = _save(folder / 'plan.json', plan, immutable=True)
    if not (folder / 'status.json').exists():
        blocked = []
        for channel in channels:
            reason = _catalog_block_reason(channel,plan['protocol'])
            if reason:
                task = dict(task_id=channel['task_id'],status='BLOCKED',phase='BLOCKED',reason=reason,
                    error_type='BenchmarkError',selection_frozen=False,test_evaluated=False)
                _save(folder/channel['task_id']/'status.json',task,immutable=True)
                blocked.append(task)
        _save(folder / 'status.json', dict(benchmark_id=benchmark_id, schema_version=VERSION,
            plan_sha256=plan_sha, status='QUEUED', created_at=_now(), phase='QUEUED',
            selection_frozen=False, test_evaluated=False, markers=MARKERS, tasks=blocked,
            blocked_channels=len(blocked),total_channels=len(channels),completed_channels=0))
    return get_benchmark(benchmark_id, root=root)


def _eligible(choice):
    representation = choice.get('representation', choice.get('data_type', ''))
    return (choice.get('scalar_forecast_eligible') is True and representation == 'SCALAR')


def _catalog_block_reason(channel,protocol):
    if not _eligible(channel['choice']):
        return 'TARGET_REPRESENTATION_REQUIRES_NONSCALAR_PROTOCOL'
    months = channel['choice'].get('months')
    if not isinstance(months,list):
        return None
    w = channel['window']
    for split,low,high in [('TRAIN',w['start'],w['train_end']),('VALIDATION',w['train_end'],w['validation_end']),('TEST',w['validation_end'],w['end'])]:
        # Metadata absence is a necessary precondition failure, not evidence that
        # a present month has sufficient actual finite samples for model fitting.
        present = set()
        for month in months:
            begin = _native(month+'-01 00:00:00')
            following = (begin.replace(day=28)+timedelta(days=4)).replace(day=1)
            if begin<_native(high) and following>_native(low):
                present.add(month)
        if len(present)<protocol['minimum_months'][split]:
            return 'CATALOG_INSUFFICIENT_'+split+'_MONTHS_REQUIRES_SEPARATE_PROTOCOL'
    return None


def _load(choice, start, end, window):
    return _data().load_scalar_series(choice['choice_id'], start, end, max_rows=80000,
        aggregation='COMPLETED_HOUR_MEAN', sampling_train_start=window['start'],
        sampling_train_end=window['train_end'])


@lru_cache(maxsize=65536)
def _verified_source_hash(path, mtime_ns, size, sha):
    # A process freshly hashes each immutable path/stat/SHA identity once. The
    # caller checks the current stat on every phase; changed files cannot inherit
    # a cache entry from another path, size, timestamp or expected SHA.
    if _hash(path)!=sha:
        raise BenchmarkError('SOURCE_FILE_CHANGED',409)


def _sources(packet):
    files = packet.get('files')
    if not isinstance(files, list) or not files:
        raise BenchmarkError('SOURCE_FILE_PROVENANCE_REQUIRED')
    identity = []
    for entry in files:
        path, sha = entry.get('path'), entry.get('sha256')
        if not isinstance(path, str) or not re.fullmatch('[0-9a-f]{64}', str(sha)):
            raise BenchmarkError('SOURCE_FILE_CHANGED', 409)
        stat = Path(path).stat()
        if ('bytes' in entry and entry['bytes']!=stat.st_size) or ('mtime_ns' in entry and entry['mtime_ns']!=stat.st_mtime_ns):
            raise BenchmarkError('SOURCE_FILE_CHANGED',409)
        _verified_source_hash(path,stat.st_mtime_ns,stat.st_size,sha)
        identity.append(dict(path=path, sha256=sha, bytes=stat.st_size,mtime_ns=stat.st_mtime_ns))
    return sorted(identity, key=lambda value: value['path'])


def _lineage(packet):
    descriptor = packet.get('lineage_manifest')
    if descriptor is None:
        # Explicit synthetic unit packets have no external lineage manifest.
        if packet.get('choice',{}).get('source')=='SYNTHETIC_TEST_ONLY':
            return None
        raise BenchmarkError('HOURLY_LINEAGE_MANIFEST_REQUIRED')
    if not isinstance(descriptor,dict) or not re.fullmatch('[0-9a-f]{64}',str(descriptor.get('sha256'))) or _hash(descriptor['path'])!=descriptor['sha256']:
        raise BenchmarkError('HOURLY_LINEAGE_MANIFEST_CHANGED',409)
    return descriptor


def _clean(packet):
    rows = packet.get('rows')
    if not isinstance(rows, list) or len(rows) > 80000:
        raise BenchmarkError('SOURCE_ROW_LIMIT_INVALID')
    grouped, exclusions = {}, Counter()
    for row in rows:
        stamp = _native(row['observed_at_native'])
        value = row.get('value')
        if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value):
            exclusions['nonfinite_or_nonnumeric'] += 1
            continue
        if not isinstance(row.get('row_id'), str) or not row['row_id']:
            raise BenchmarkError('SOURCE_ROW_LOCATOR_REQUIRED')
        grouped.setdefault(stamp, []).append(dict(row_id=row['row_id'], value=float(value)))
    clean = {}
    for stamp, values in grouped.items():
        if len({value['value'] for value in values}) > 1:
            exclusions['conflicting_duplicate_clock'] += len(values)
            continue
        clean[stamp] = dict(value=values[0]['value'], row_ids=sorted(v['row_id'] for v in values))
        exclusions['identical_duplicate_clock'] += len(values) - 1
    return clean, dict(exclusions)


def _cadence(clean, window):
    start, train_end = _native(window['start']), _native(window['train_end'])
    stamps = sorted(t for t in clean if start <= t < train_end)
    histogram = Counter(int((b-a).total_seconds()) for a, b in zip(stamps, stamps[1:]) if b > a)
    if not histogram:
        raise BenchmarkError('TRAIN_CLOCK_CADENCE_UNAVAILABLE')
    cadence = min(histogram, key=lambda value: (-histogram[value], value))
    return cadence, [dict(seconds=k, count=v) for k, v in sorted(histogram.items())]


def _month_coverage(clean, start, end, cadence, minimum_fraction, *, bin_span_seconds=0):
    # Completed-hour means are accounted to their original [h,h+1h) bin.
    # Their end labels remain unchanged for model origin/target causality.
    shift = timedelta(seconds=bin_span_seconds)
    counts = Counter((t-shift).strftime('%Y-%m') for t in clean if start <= t-shift < end)
    result = []
    month = start.replace(day=1, hour=0, minute=0, second=0)
    while month < end:
        following = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
        low, high = max(start, month), min(end, following)
        expected = (high-low).total_seconds()/cadence
        count = counts[month.strftime('%Y-%m')]
        fraction = count/expected if expected else 0
        result.append(dict(month=month.strftime('%Y-%m'), finite_unique_rows=count,
                           expected_native_slots=expected, fraction=fraction,
                           qualified=fraction >= minimum_fraction))
        month = following
    return result


def build_split(packet, channel, protocol, splits, *, cadence_seconds=None):
    """Build exact, common populations without rounding, filling or TEST fitting."""
    if not _eligible(channel['choice']) or packet.get('choice', {}).get('choice_id') != channel['choice']['choice_id']:
        raise BenchmarkError('SCALAR_SOURCE_CONTRACT_REQUIRED')
    clean, exclusions = _clean(packet)
    window = channel['window']
    start, train_end, validation_end, end = [_native(window[k]) for k in ('start', 'train_end', 'validation_end', 'end')]
    if set(splits) - {'TRAIN', 'VALIDATION', 'TEST'} or not splits:
        raise BenchmarkError('SPLIT_INVALID')
    if 'TEST' in splits and len(splits) != 1:
        raise BenchmarkError('TEST_MUST_BE_SEPARATE_PHASE')
    if 'TEST' not in splits and any(stamp >= validation_end for stamp in clean):
        raise BenchmarkError('PRESELECTION_PACKET_CONTAINS_TEST_VALUES')
    aggregation = packet.get('aggregation')
    if isinstance(aggregation,dict):
        aggregation = aggregation.get('method')
    hourly = aggregation == 'COMPLETED_HOUR_MEAN'
    if cadence_seconds is None:
        cadence_seconds, histogram = _cadence(clean, window)
        if hourly:
            # Missing completed-hour bins are gaps, never a new coarser grid.
            # In particular, 24 input steps must remain 24 hourly bins.
            cadence_seconds = 3600
    else:
        histogram = None
    cadence = int(cadence_seconds)
    lookback, horizons = protocol['lookback_steps'], protocol['horizons_minutes']
    if cadence <= 0 or any((h*60) % cadence for h in horizons):
        raise BenchmarkError('HORIZON_NOT_EXACT_CADENCE_MULTIPLE')
    stride = protocol['origin_stride_minutes'] * 60
    if stride % cadence:
        raise BenchmarkError('ORIGIN_STRIDE_NOT_EXACT_CADENCE_MULTIPLE')
    phase = datetime(1970, 1, 1)
    output = {}
    bin_span = 3600 if hourly else 0
    boundaries = dict(TRAIN=(start, train_end), VALIDATION=(train_end, validation_end), TEST=(validation_end, end))
    for split in splits:
        low, high = boundaries[split]
        coverage = _month_coverage(clean, low, high, cadence, protocol['minimum_month_fraction'],bin_span_seconds=bin_span)
        if sum(row['qualified'] for row in coverage) < protocol['minimum_months'][split]:
            raise BenchmarkError('INSUFFICIENT_' + split + '_QUALIFIED_MONTHS')
        x, y, seasonal, membership = [], [], [], []
        for origin in sorted(t for t in clean if low <= t < high and int((t-phase).total_seconds()) % stride == 0):
            times = [origin-timedelta(seconds=cadence*i) for i in reversed(range(lookback))]
            targets = [origin+timedelta(minutes=h) for h in horizons]
            if times[0] < start or targets[-1] >= high:
                exclusions['lookback_or_target_boundary_purge'] = exclusions.get('lookback_or_target_boundary_purge', 0)+1
                continue
            period = protocol['seasonal_period_minutes']
            season_times = [target-timedelta(minutes=period*max(1, math.ceil((target-origin).total_seconds()/60/period))) for target in targets]
            if any(t not in clean for t in [*times, *targets, *season_times]):
                exclusions['missing_exact_clock_or_causal_seasonal'] = exclusions.get('missing_exact_clock_or_causal_seasonal', 0)+1
                continue
            item = dict(origin_time=_clock(origin), target_times=list(map(_clock, targets)),
                        feature_row_ids=[clean[t]['row_ids'] for t in times],
                        target_row_ids=[clean[t]['row_ids'] for t in targets],
                        seasonal_row_ids=[clean[t]['row_ids'] for t in season_times],
                        feature_times=list(map(_clock, times)), seasonal_times=list(map(_clock, season_times)), split=split)
            item['pair_id'] = _digest(dict(choice_id=channel['choice']['choice_id'], **item))
            membership.append(item)
            x.append([clean[t]['value'] for t in times]); y.append([clean[t]['value'] for t in targets])
            seasonal.append([clean[t]['value'] for t in season_times])
        if len(x) < protocol['minimum_origins'][split]:
            raise BenchmarkError('INSUFFICIENT_' + split + '_COMMON_ORIGINS')
        if len(x)*lookback > 20_000_000:
            raise BenchmarkError('FEATURE_MATRIX_RESOURCE_BOUND')
        output[split] = dict(x=np.asarray(x), y=np.asarray(y), seasonal=np.asarray(seasonal), membership=membership,
                             coverage=coverage, membership_sha256=_digest(membership))
    return output, dict(cadence_seconds=cadence, train_clock_histogram=histogram,
        cadence_basis='DECLARED_COMPLETED_HOUR_GRID_NO_GAP_COMPRESSION' if hourly else 'TRAIN_CLOCKS_ONLY',
        exclusions=exclusions, population_policy='EXACT_COMMON_ORIGINS_AND_TARGETS_ALL_CANDIDATES',
        source_clock='NATIVE_UNCONFIRMED', no_imputation=True)


def _metrics(actual, predicted, baseline, horizons):
    if actual.shape != predicted.shape or not np.isfinite(predicted).all():
        raise BenchmarkError('PREDICTION_INVALID')
    error = predicted-actual
    parts = []
    for index, horizon in enumerate(horizons):
        e, base = error[:, index], baseline[:, index]-actual[:, index]
        denominator = float(np.sqrt(np.mean(base**2)))
        variance = float(np.sum((actual[:, index]-actual[:, index].mean())**2))
        parts.append(dict(horizon_minutes=horizon, count=len(e), mae=float(np.abs(e).mean()),
            rmse=float(np.sqrt(np.mean(e**2))), bias=float(e.mean()),
            r2=float(1-np.sum(e**2)/variance) if variance else None,
            skill_vs_persistence=1-float(np.sqrt(np.mean(e**2)))/denominator if denominator else None))
    return dict(count=len(actual), mae=float(np.abs(error).mean()), rmse=float(np.sqrt(np.mean(error**2))),
                bias=float(error.mean()), per_horizon=parts)


def _npz(path, **arrays):
    temporary = path.with_name(path.stem+f'.{os.getpid()}.tmp.npz')
    np.savez_compressed(temporary, **arrays); replace_with_retry(temporary, path)
    return dict(name=path.name, sha256=_hash(path))


def _snapshot(folder, parts, metadata, sources):
    folder.mkdir(parents=True, exist_ok=True)
    records = {}
    for split, packet in parts.items():
        arrays = _npz(folder / (split.lower()+'.npz'), x=packet['x'], y=packet['y'], seasonal=packet['seasonal'])
        membership = dict(rows=packet['membership'], coverage=packet['coverage'],
                          membership_sha256=packet['membership_sha256'])
        sha = _save(folder/(split.lower()+'-membership.json'), membership, immutable=True)
        records[split] = dict(arrays=arrays, membership=dict(name=split.lower()+'-membership.json', sha256=sha),
                              rows=len(packet['x']), coverage=packet['coverage'])
    payload = dict(metadata=metadata, sources=sources, splits=records)
    return _save(folder/'snapshot.json', payload, immutable=True), payload


def _predict(model, packet, family):
    x = packet['seasonal'] if family == 'SeasonalNaive' else packet['x']
    result = np.asarray(model.predict(x), dtype=float)
    if result.shape != packet['y'].shape or not np.isfinite(result).all():
        raise BenchmarkError('PREDICTION_INVALID')
    return result


def _fit(folder, spec, train, validation, protocol, cadence, progress, choice):
    from app.ml.prediction_adapters import PredictionAdapter
    candidate_id, family = spec['candidate_id'], spec['family']
    path = folder/'candidates'/candidate_id
    path.mkdir(parents=True, exist_ok=True)
    success = path/'result.json'
    if success.exists():
        result = _read(success)
        if result['spec_sha256'] != _digest(spec):
            raise BenchmarkError('CANDIDATE_SPEC_CHANGED', 409)
        model = PredictionAdapter.load_artifact(path/result['artifact']['name'], expected_sha256=result['artifact']['sha256'])
        with np.load(path/result['validation_predictions']['name'], allow_pickle=False) as saved:
            if _hash(path/result['validation_predictions']['name']) != result['validation_predictions']['sha256'] or not np.allclose(_predict(model, validation, family), saved['prediction'], atol=1e-6, rtol=1e-6):
                raise BenchmarkError('RESUMED_VALIDATION_REPLAY_CHANGED', 409)
        if result['train_membership_sha256'] != train['membership_sha256'] or result['validation_membership_sha256'] != validation['membership_sha256']:
            raise BenchmarkError('RESUMED_POPULATION_CHANGED', 409)
        return result
    attempts = sorted(path.glob('attempt-*.json'))
    attempt = path/f'attempt-{len(attempts)+1:04}.json'
    state = dict(status='RUNNING', started_at=_now(), family=family, test_opened=False)
    _save(attempt, state)
    config = dict(lookback_steps=protocol['lookback_steps'], observation_dimensions=1,
        target_dimensions=len(protocol['horizons_minutes']), horizons_minutes=protocol['horizons_minutes'],
        cadence_seconds=cadence, input_spacing_seconds=cadence, seed=protocol['seed'], device='cpu',
        epochs=protocol['epochs'], training_profile='SEASONAL_STUDY_V1',
        training_options=protocol['training_options'], parameters=spec['parameters'],
        x_validation=validation['seasonal'] if family == 'SeasonalNaive' else validation['x'],
        y_validation=validation['y'], train_origin_times=[row['origin_time'] for row in train['membership']],
        val_origin_times=[row['origin_time'] for row in validation['membership']],
        train_end=protocol['train_end'], seasonal_auxiliary=family == 'SeasonalNaive')
    config.update(feature_names=[choice['item']], target_feature_name=choice['item'],
                  source_identity={key:choice.get(key) for key in ('source','station','item','grain','unit','clock_basis')})
    def callback(event):
        state['training'] = event; state['updated_at'] = _now(); _save(attempt, state)
        progress(event)
    try:
        begin = time.perf_counter()
        model = PredictionAdapter(family, config).fit(train['seasonal'] if family == 'SeasonalNaive' else train['x'], train['y'], callback)
        prediction = _predict(model, validation, family)
        artifact = model.save_artifact(path/'model.artifact')
        replay = PredictionAdapter.load_artifact(path/'model.artifact', expected_sha256=artifact['sha256'])
        if not np.allclose(_predict(replay, validation, family), prediction, rtol=1e-6, atol=1e-6):
            raise BenchmarkError('FRESH_ARTIFACT_RELOAD_CHANGED')
        descriptor = _npz(path/'validation-predictions.npz', prediction=prediction)
        baseline = np.tile(validation['x'][:, -1:], (1, len(protocol['horizons_minutes'])))
        result = dict(candidate_id=candidate_id, family=family, spec_sha256=_digest(spec),
            trained_model=family not in _BASELINES,
            parameters=spec['parameters'], artifact=dict(name='model.artifact', sha256=artifact['sha256']),
            validation_predictions=descriptor, validation=_metrics(validation['y'], prediction, baseline, protocol['horizons_minutes']),
            train_membership_sha256=train['membership_sha256'], validation_membership_sha256=validation['membership_sha256'],
            training_summary=model.fit_summary, runtime=model.runtime,
            elapsed_seconds=time.perf_counter()-begin, train_rows=len(train['x']), validation_rows=len(validation['x']),
            fresh_checkpoint_reload_verified=True, status='SUCCEEDED', completed_at=_now(), test_used_for_training=False)
        _save(success, result, immutable=True)
        state.update(status='SUCCEEDED', completed_at=_now()); _save(attempt, state)
        return result
    except Exception as error:
        state.update(status='FAILED', error_type=type(error).__name__, reason=str(error)[:300], completed_at=_now())
        _save(attempt, state)
        raise


def _safe_result(result):
    return {key: value for key, value in result.items() if key not in {'runtime'}}


def _run_channel(folder, channel, plan, budget, publish):
    protocol = dict(plan['protocol'], train_end=channel['window']['train_end'])
    folder.mkdir(parents=True, exist_ok=True)
    status = _read(folder/'status.json') if (folder/'status.json').exists() else dict(task_id=channel['task_id'],
        choice=channel['choice'], window=channel['window'], phase='LOADING_TRAIN_VALIDATION',
        status='RUNNING', candidates=[], selection_frozen=False, test_evaluated=False)
    def save():
        status['updated_at'] = _now(); _save(folder/'status.json', status); publish(status)
    if not _eligible(channel['choice']):
        status.update(status='BLOCKED', phase='BLOCKED', reason='TARGET_REPRESENTATION_REQUIRES_NONSCALAR_PROTOCOL'); save(); return
    status.update(status='RUNNING', phase='LOADING_TRAIN_VALIDATION'); save()
    packet = _load(channel['choice'], channel['window']['start'], channel['window']['validation_end'], channel['window'])
    source_files = _sources(packet)
    parts, metadata = build_split(packet, channel, protocol, ('TRAIN', 'VALIDATION'))
    metadata.update(sampling_policy=packet.get('sampling_policy'), source_dataset_sha256=packet.get('dataset_sha256'),
                    lineage_manifest=_lineage(packet))
    snapshot_sha, snapshot = _snapshot(folder/'pretest', parts, metadata, source_files)
    status.update(pretest_snapshot_sha256=snapshot_sha, dataset=dict(cadence_seconds=metadata['cadence_seconds'],
        split_counts={k:len(v['x']) for k,v in parts.items()}, split_coverage={k:v['coverage'] for k,v in parts.items()},
        aggregation=packet.get('aggregation'), source_clock=channel['choice'].get('clock_basis'), unit=channel['choice'].get('unit')))
    results, failures = [], []
    for spec in plan['candidates']:
        cid = spec['candidate_id']
        success = folder/'candidates'/cid/'result.json'
        failure = folder/'candidates'/cid/'blocked.json'
        if spec['catalogue']['status'] != 'AVAILABLE':
            failures.append(dict(candidate_id=cid, family=spec['family'], status='BLOCKED', reason=spec['catalogue'].get('reason')))
            continue
        if failure.exists():
            failures.append(_read(failure)); continue
        if not success.exists() and budget['remaining'] is not None and budget['remaining'] <= 0:
            status.update(status='PAUSED', phase='TRAIN_VALIDATION', candidates=[*_safe_results(results), *failures],
                          queued_candidates=len(plan['candidates'])-len(results)-len(failures)); save(); return
        if not success.exists() and shutil.disk_usage(folder).free < 2_000_000_000:
            budget['remaining'] = 0
            status.update(status='PAUSED',phase='RESOURCE_PAUSED',reason='MINIMUM_TWO_GB_FREE_DISK_RESERVE',
                          candidates=[*_safe_results(results),*failures]); save(); return
        status.update(phase='TRAIN_VALIDATION', current_candidate=cid); save()
        def progress(event):
            status['training'] = {key:value for key,value in event.items() if key in {'stage','epoch','epochs','loss','validation_loss','best_epoch','learning_rate'}}
            save()
        was_resumed = success.exists()
        try:
            from threadpoolctl import threadpool_limits
            with threadpool_limits(limits=1):
                result = _fit(folder, spec, parts['TRAIN'], parts['VALIDATION'], protocol, metadata['cadence_seconds'], progress,channel['choice'])
            results.append(result)
        except (ValueError, RuntimeError, ImportError) as error:
            blocked = dict(candidate_id=cid, family=spec['family'], status='FAILED', reason=str(error)[:300], error_type=type(error).__name__)
            _save(failure, blocked, immutable=True); failures.append(blocked)
        if not was_resumed:
            if budget['remaining'] is not None:
                budget['remaining'] -= 1
        status.update(candidates=[*_safe_results(results), *failures], completed_candidates=len(results), failed_candidates=len(failures),
                      queued_candidates=len(plan['candidates'])-len(results)-len(failures)); save()
    if not any(row['family'] == 'Persistence' for row in results):
        raise BenchmarkError('PERSISTENCE_BASELINE_REQUIRED')
    # This immutable file is written before asking the loader for any TEST values.
    selected = min(results, key=lambda row:(row['validation']['mae'], row['candidate_id']))
    selector = dict(schema_version='all-observation-selector-1', plan_sha256=_digest(plan),
        task_id=channel['task_id'], snapshot_sha256=snapshot_sha, selection_basis='VALIDATION_ONLY',
        metric=protocol['selection_metric'], selected_candidate_id=selected['candidate_id'],
        selected_by_horizon={str(h):min(results, key=lambda row:(row['validation']['per_horizon'][i]['mae'],row['candidate_id']))['candidate_id']
                             for i,h in enumerate(protocol['horizons_minutes'])},
        candidate_manifest_sha256={row['candidate_id']:_hash(folder/'candidates'/row['candidate_id']/'result.json') for row in results},
        blocked=failures, tie_break='CANDIDATE_ID_LEXICOGRAPHIC', test_used=False)
    selector_sha = _save(folder/'selector.json', selector, immutable=True)
    status.update(selection_frozen=True, selector_sha256=selector_sha, selected_candidate_id=selected['candidate_id'],
                  selected_by_horizon=selector['selected_by_horizon'], phase='TEST'); save()
    # Read causal lookback and daily seasonal references, plus TEST. No fit call occurs below.
    history_minutes = max(protocol['lookback_steps']*metadata['cadence_seconds']/60, protocol['seasonal_period_minutes'])
    lower = max(_native(channel['window']['start']), _native(channel['window']['validation_end'])-timedelta(minutes=history_minutes))
    test_packet = _load(channel['choice'], _clock(lower), channel['window']['end'], channel['window'])
    test_files = _sources(test_packet)
    previous_files = {entry['path']:entry['sha256'] for entry in source_files}
    if any(entry['path'] in previous_files and entry['sha256'] != previous_files[entry['path']] for entry in test_files):
        raise BenchmarkError('PHASE_SOURCE_CHANGED', 409)
    test_parts, test_metadata = build_split(test_packet, channel, protocol, ('TEST',), cadence_seconds=metadata['cadence_seconds'])
    test_metadata.update(sampling_policy=test_packet.get('sampling_policy'), source_dataset_sha256=test_packet.get('dataset_sha256'),
                         lineage_manifest=_lineage(test_packet))
    if packet.get('sampling_policy') != test_packet.get('sampling_policy'):
        raise BenchmarkError('TRAIN_SAMPLING_POLICY_CHANGED', 409)
    test = test_parts['TEST']; test_snapshot_sha, _ = _snapshot(folder/'test', test_parts, test_metadata, test_files)
    from app.ml.prediction_adapters import PredictionAdapter
    predictions, evaluated = [], []
    baseline = np.tile(test['x'][:, -1:], (1, len(protocol['horizons_minutes'])))
    for result in results:
        file = folder/'candidates'/result['candidate_id']/'model.artifact'
        loaded = PredictionAdapter.load_artifact(file, expected_sha256=result['artifact']['sha256'])
        with __import__('threadpoolctl').threadpool_limits(limits=1):
            prediction = _predict(loaded, test, result['family'])
        predictions.append(prediction)
        evaluated.append(dict(**_safe_result(result), test=_metrics(test['y'], prediction, baseline, protocol['horizons_minutes'])))
    comparison = _npz(folder/'test-predictions.npz', actual=test['y'], predictions=np.stack(predictions, axis=1),
        pair_ids=np.asarray([row['pair_id'] for row in test['membership']]),
        origin_times=np.asarray([row['origin_time'] for row in test['membership']]),
        target_times=np.asarray([row['target_times'] for row in test['membership']]))
    report = dict(schema_version='all-observation-report-1', task_id=channel['task_id'], choice=channel['choice'],
        purpose=plan['purpose'], track=plan['track'], window=channel['window'], protocol=protocol,
        selector_sha256=selector_sha, selected_candidate_id=selected['candidate_id'], selection_basis='VALIDATION_ONLY',
        selected_by_horizon=selector['selected_by_horizon'],
        pretest_snapshot_sha256=snapshot_sha, test_snapshot_sha256=test_snapshot_sha,
        candidates=evaluated, blocked=failures, split_counts={**status['dataset']['split_counts'], 'TEST':len(test['x'])},
        trained_candidate_count=sum(row['trained_model'] for row in evaluated),
        split_coverage={**status['dataset']['split_coverage'], 'TEST':test['coverage']}, comparison=comparison,
        limitations=['PER_SOURCE_NATIVE_NUMERIC_REVALIDATION_NOT_PHYSICAL_UNIT_OR_QC_APPROVAL',
            'TEST_PREVIOUS_EXPOSURE_NOT_EXHAUSTIVELY_PROVEN_FRESH',
            'ONE_SEED_NO_SEED_VARIANCE_ESTIMATE', 'NO_TEN_YEAR_TRAINING_CLAIM',
            'ANOMALY_AND_QC_OPTIMALITY_NOT_EVALUATED_WITHOUT_VERIFIED_LABELS',
            'UNEXECUTED_WINDOWS_HORIZONS_AND_UNSUPPORTED_REPRESENTATIONS_NOT_COMPLETED'],
        optimality_claim=False, markers=MARKERS)
    report_sha = _save(folder/'report.json', report, immutable=True)
    _sources(packet); _sources(test_packet)
    status.update(status='PARTIAL' if failures else 'SUCCEEDED', phase='COMPLETE', test_evaluated=True,
        report_sha256=report_sha, candidates=[*evaluated,*failures], completed_at=_now(), dataset=dict(status['dataset'],
        split_counts=report['split_counts'], split_coverage=report['split_coverage']), limitations=report['limitations'])
    save()


def _safe_results(results):
    return [_safe_result(value) for value in results]


@contextmanager
def _owner(folder):
    """One coordinator; a dead process cannot retain the campaign forever."""
    import psutil
    lock = folder/'owner.json'
    identity = dict(pid=os.getpid(), create_time=psutil.Process().create_time())
    try:
        stream = lock.open('x', encoding='utf8')
    except FileExistsError:
        previous = _read(lock)
        try:
            running = psutil.Process(previous['pid'])
            alive = running.is_running() and running.create_time() == previous['create_time']
        except psutil.NoSuchProcess:
            alive = False
        except psutil.AccessDenied:
            raise BenchmarkError('BENCHMARK_WORKER_IDENTITY_NOT_VERIFIABLE',409) from None
        if alive:
            raise BenchmarkError('BENCHMARK_WORKER_ALREADY_RUNNING', 409)
        replace_with_retry(lock, lock.with_name('owner-stale-'+str(time.time_ns())+'.json'))
        stream = lock.open('x', encoding='utf8')
    with stream:
        stream.write(_canonical(identity).decode())
    try:
        yield
    finally:
        if lock.exists() and _read(lock) == identity:
            lock.unlink()


def run_benchmark(benchmark_id, *, root=None, max_fits=None):
    folder = _folder(benchmark_id, root); plan = _read(folder/'plan.json')
    if max_fits is not None:
        _integer(max_fits, 1, 100000, 'MAX_FITS')
    if _digest(plan) != _read(folder/'status.json')['plan_sha256']:
        raise BenchmarkError('PLAN_HASH_CHANGED', 409)
    if _digest(_environment()) != plan['environment_sha256']:
        raise BenchmarkError('EXECUTION_ENVIRONMENT_CHANGED_NEW_BENCHMARK_REQUIRED', 409)
    with _owner(folder):
        status = _read(folder/'status.json')
        status.update(status='RUNNING', phase='TRAIN_VALIDATION', started_at=status.get('started_at', _now()), worker_pid=os.getpid())
        _save(folder/'status.json', status)
        tasks = {row['task_id']:row for row in status['tasks']}
        budget = dict(remaining=max_fits)
        def publish(task):
            # A global progress file must not duplicate every candidate's 300
            # epoch curve on every callback. Complete per-channel files persist.
            tasks[task['task_id']] = {key:value for key,value in task.items() if key not in {'candidates','choice','dataset','training'}}
            status.update(tasks=list(tasks.values()), updated_at=_now(), current_task=task['task_id'],
                phase=task['phase'], completed_channels=sum(row.get('test_evaluated',False) for row in tasks.values()),
                total_channels=len(plan['channels']))
            _save(folder/'status.json', status)
        for channel in plan['channels']:
            task_folder = folder/channel['task_id']
            previous = tasks.get(channel['task_id'], {})
            if previous.get('status') in {'SUCCEEDED', 'PARTIAL', 'BLOCKED'}:
                continue
            try:
                _run_channel(task_folder, channel, plan, budget, publish)
            except (ValueError, RuntimeError, ImportError, OSError) as error:
                failed = dict(task_id=channel['task_id'], choice=channel['choice'], window=channel['window'],
                    status='BLOCKED', phase='BLOCKED', reason=str(error)[:300], error_type=type(error).__name__,
                    selection_frozen=(task_folder/'selector.json').exists(), test_evaluated=False)
                _save(task_folder/'status.json', failed); publish(failed)
            if budget['remaining'] is not None and budget['remaining'] <= 0:
                break
        complete = len(tasks) == len(plan['channels']) and all(row['status'] in {'SUCCEEDED','PARTIAL','BLOCKED'} for row in tasks.values())
        status.update(status=('PARTIAL' if any(row['status'] != 'SUCCEEDED' for row in tasks.values()) else 'SUCCEEDED') if complete else 'PAUSED',
            phase='COMPLETE' if complete else 'TRAIN_VALIDATION',
            selection_frozen=complete and all(row.get('selection_frozen',False) for row in tasks.values()),
            test_evaluated=complete and all(row.get('test_evaluated',False) for row in tasks.values()),
            completed_channels=sum(row.get('test_evaluated',False) for row in tasks.values()),
            blocked_channels=sum(row['status']=='BLOCKED' for row in tasks.values()),
            total_channels=len(plan['channels']), updated_at=_now(),
            coverage_scope='SELECTED_EXACT_SCALAR_CHANNELS_ONLY_NOT_ENTIRE_INVENTORY', optimality_claim=False)
        _save(folder/'status.json', status)
    return get_benchmark(benchmark_id, root=root)


def get_benchmark(benchmark_id, *, root=None):
    folder = _folder(benchmark_id, root)
    try:
        status, plan = _read(folder/'status.json'), _read(folder/'plan.json')
    except FileNotFoundError:
        raise BenchmarkError('BENCHMARK_NOT_FOUND', 404) from None
    if _digest(plan) != status['plan_sha256']:
        raise BenchmarkError('PLAN_HASH_CHANGED', 409)
    return dict(status, protocol=plan['protocol'], purpose=plan['purpose'], track=plan['track'],
        model_families=sorted({c['family'] for c in plan['candidates']}),
        requested_candidates=len(plan['candidates']), environment_sha256=plan['environment_sha256'])


def list_benchmarks(*, root=None):
    result = []
    for folder in sorted(Path(root or DEFAULT_ROOT).glob('abench-*'), reverse=True):
        try:
            item = get_benchmark(folder.name, root=root)
            result.append({key:item.get(key) for key in ('benchmark_id','status','phase','purpose','track',
                'created_at','updated_at','completed_channels','blocked_channels','total_channels',
                'selection_frozen','test_evaluated','markers')})
        except (BenchmarkError, OSError, ValueError, KeyError):
            continue
    return dict(schema_version=VERSION, benchmarks=result[:100], returned_rows=min(100,len(result)), markers=MARKERS)


def comparison(benchmark_id, task_id, *, root=None, candidate_ids=None, limit=2000, offset=0):
    """Read only a completed immutable TEST comparison; never creates a session."""
    if not _TASK.fullmatch(str(task_id)):
        raise BenchmarkError('CHANNEL_NOT_FOUND', 404)
    _integer(limit, 1, 2000, 'LIMIT'); _integer(offset, 0, 100000, 'OFFSET')
    folder = _folder(benchmark_id, root)/task_id
    state = _read(folder/'status.json')
    if not state.get('selection_frozen') or not state.get('test_evaluated'):
        raise BenchmarkError('TEST_NOT_READY', 409)
    if _hash(folder/'report.json') != state['report_sha256']:
        raise BenchmarkError('REPORT_HASH_CHANGED', 409)
    report = _read(folder/'report.json')
    if _hash(folder/'selector.json') != report['selector_sha256']:
        raise BenchmarkError('SELECTOR_HASH_CHANGED', 409)
    descriptor = report['comparison']
    if _hash(folder/descriptor['name']) != descriptor['sha256']:
        raise BenchmarkError('COMPARISON_HASH_CHANGED', 409)
    all_ids = [candidate['candidate_id'] for candidate in report['candidates']]
    selected = candidate_ids or all_ids
    if not isinstance(selected, list) or not selected or len(selected)>30 or len(set(selected)) != len(selected) or set(selected)-set(all_ids):
        raise BenchmarkError('COMPARISON_MODEL_SELECTION_INVALID')
    with np.load(folder/descriptor['name'], allow_pickle=False) as saved:
        n = len(saved['actual']); stop = min(n,offset+limit)
        rows = [dict(pair_id=str(saved['pair_ids'][i]), origin_time=str(saved['origin_times'][i]),
            target_times=saved['target_times'][i].tolist(), actual=saved['actual'][i].tolist(),
            predictions={key:saved['predictions'][i,all_ids.index(key)].tolist() for key in selected}) for i in range(offset,stop)]
    return dict(schema_version='all-observation-comparison-1', benchmark_id=benchmark_id, task_id=task_id,
        choice=report['choice'], horizons_minutes=report['protocol']['horizons_minutes'], rows=rows,
        total_rows=n, returned_rows=len(rows), offset=offset, report_sha256=state['report_sha256'],
        selector_sha256=report['selector_sha256'], comparison_sha256=descriptor['sha256'],
        selected_candidate_id=report['selected_candidate_id'], selection_basis='VALIDATION_ONLY', markers=MARKERS)


def _public_model(value):
    result = {key:value[key] for key in ('family', 'status', 'parameters', 'validation', 'test',
              'trained_model','elapsed_seconds', 'train_rows', 'validation_rows', 'fresh_checkpoint_reload_verified') if key in value}
    result['model_id'] = value['candidate_id']
    if 'artifact' in value:
        result['artifact_sha256'] = value['artifact']['sha256']
    if 'training_summary' in value:
        summary = value['training_summary']
        fields = {'train_rows','validation_rows','actual_epochs','best_epoch','best_validation_loss',
            'stop_reason','sufficient_training','training_sufficiency','maximum_epochs','min_epochs',
            'preprocessing_fit','early_stopping','checkpoint_monitor','test_used_for_training',
            'history','architecture','architecture_details','harmonic_policy','seasonal_policy'}
        result['training_summary'] = {key:summary[key] for key in fields if key in summary}
        history = result['training_summary'].pop('history', [])
        result['training_summary']['history_preview'] = history[-12:]
        result['training_summary']['history_rows'] = len(history)
        result['training_summary']['full_history_preserved_in_artifact'] = True
    if 'reason' in value:
        result['reason'] = value.get('error_type', 'ADAPTER_OR_DATA_CONSTRAINT')
    return result


def get_campaign(campaign_id, *, root=None):
    """Safe UI contract: no source paths, credentials or raw arrays in metadata."""
    state = get_benchmark(campaign_id, root=root)
    folder = _folder(campaign_id, root); plan = _read(folder/'plan.json')
    statuses = {task['task_id']:task for task in state['tasks']}
    jobs = []
    for channel in plan['channels']:
        task = statuses.get(channel['task_id'], {})
        task_path = folder/channel['task_id']/'status.json'
        if task_path.exists():
            task = _read(task_path)
        choice = channel['choice']
        models = task.get('candidates', [])
        by_id = {model['candidate_id']:model for model in models}
        all_models = [_public_model(by_id.get(spec['candidate_id'], dict(spec, status='QUEUED' if spec['catalogue']['status']=='AVAILABLE' and task.get('status')!='BLOCKED' else 'BLOCKED')))
                      for spec in plan['candidates']]
        comparison_sha = None
        if task.get('test_evaluated'):
            report_path = folder/channel['task_id']/'report.json'
            if _hash(report_path) != task['report_sha256']:
                raise BenchmarkError('REPORT_HASH_CHANGED', 409)
            comparison_sha = _read(report_path)['comparison']['sha256']
        dataset = task.get('dataset', {})
        jobs.append(dict(job_id=channel['task_id'], choice_id=choice['choice_id'],
            source=choice.get('source'), station=choice.get('station'), station_name=choice.get('station_name'),
            item=choice.get('item'), item_label=choice.get('item_label',choice.get('label')), grain=choice.get('grain'),
            unit=choice.get('unit'), clock_basis=choice.get('clock_basis'), representation=choice.get('representation'),
            scalar_forecast_eligible=_eligible(choice), window=channel['window'], status=task.get('status','QUEUED'),
            phase=task.get('phase','QUEUED'), reason=task.get('reason') if task.get('error_type')=='BenchmarkError' else task.get('error_type'),
            selection_frozen=task.get('selection_frozen',False), test_evaluated=task.get('test_evaluated',False),
            selected_by_horizon=task.get('selected_by_horizon',{}), selected_model_id=task.get('selected_candidate_id'),
            report_sha256=task.get('report_sha256'), comparison_sha256=comparison_sha,
            validation_snapshot_sha256=task.get('pretest_snapshot_sha256'),
            split_counts=dataset.get('split_counts',{}), split_coverage=dataset.get('split_coverage',{}),
            models=all_models, training=task.get('training'), current_model_id=task.get('current_candidate')))
    return dict(schema_version=VERSION, campaign_id=campaign_id, protocol_sha256=_digest(plan['protocol']),
        plan_sha256=state['plan_sha256'], environment_sha256=plan['environment_sha256'], catalog_sha256=plan['catalog_sha256'],
        purpose=plan['purpose'], track=plan['track'], protocol=plan['protocol'], status=state['status'], phase=state['phase'],
        created_at=state['created_at'], updated_at=state.get('updated_at'), total_jobs=len(jobs),
        completed_jobs=sum(job['test_evaluated'] for job in jobs),
        failed_jobs=sum(job['status']=='FAILED' for job in jobs), blocked_jobs=sum(job['status']=='BLOCKED' for job in jobs),
        total_candidates=len(jobs)*len(plan['candidates']),
        completed_candidates=sum(model['status']=='SUCCEEDED' for job in jobs for model in job['models']),
        trained_candidates=sum(model['status']=='SUCCEEDED' and model.get('trained_model',False) for job in jobs for model in job['models']),
        failed_candidates=sum(model['status']=='FAILED' for job in jobs for model in job['models']),
        blocked_candidates=sum(model['status']=='BLOCKED' for job in jobs for model in job['models']),
        selection_frozen=state.get('selection_frozen',False), test_evaluated=state.get('test_evaluated',False),
        jobs=jobs, optimality_claim=False, markers=MARKERS)


def list_campaigns(*, root=None):
    listing = list_benchmarks(root=root)
    campaigns = []
    for value in listing['benchmarks']:
        campaign_id = value['benchmark_id']
        plan = _read(_folder(campaign_id,root)/'plan.json')
        campaigns.append(dict(campaign_id=campaign_id,
            **{key:val for key,val in value.items() if key not in {'benchmark_id','completed_channels','blocked_channels','total_channels'}},
            protocol_sha256=_digest(plan['protocol']),total_jobs=len(plan['channels']),
            completed_jobs=value.get('completed_channels',0),blocked_jobs=value.get('blocked_channels',0),failed_jobs=0,
            total_candidates=len(plan['channels'])*len(plan['candidates'])))
    return dict(schema_version=VERSION, campaigns=campaigns, returned_rows=len(campaigns), markers=MARKERS)


def compare(campaign_id, job_id, expected_report_sha256, model_ids=None,
            horizon_hours=1, split='TEST', limit=2000, offset=0, *, root=None):
    """Same target-time scalar chart and full-population metrics, after outer auth."""
    if not _TASK.fullmatch(str(job_id)):
        raise BenchmarkError('CHANNEL_NOT_FOUND', 404)
    _integer(limit,1,2000,'LIMIT'); _integer(offset,0,100000,'OFFSET')
    if isinstance(horizon_hours,bool) or not isinstance(horizon_hours,(int,float)) or not math.isfinite(horizon_hours):
        raise BenchmarkError('HORIZON_INVALID')
    minutes = horizon_hours*60
    if isinstance(minutes,float) and not minutes.is_integer():
        raise BenchmarkError('HORIZON_INVALID')
    minutes = int(minutes)
    folder = _folder(campaign_id,root)/job_id
    try:
        state = _read(folder/'status.json')
    except FileNotFoundError:
        raise BenchmarkError('CHANNEL_NOT_READY',409) from None
    plan = _read(folder.parent/'plan.json')
    channel = next((value for value in plan['channels'] if value['task_id']==job_id),None)
    if channel is None:
        raise BenchmarkError('CHANNEL_NOT_IN_PLAN',409)
    if split == 'TEST':
        if not state.get('test_evaluated') or not state.get('selection_frozen'):
            raise BenchmarkError('TEST_NOT_READY',409)
        if expected_report_sha256 != state['report_sha256']:
            raise BenchmarkError('REPORT_REVISION_STALE',409)
        result = comparison(campaign_id,job_id,root=root,candidate_ids=model_ids,limit=limit,offset=offset)
        report = _read(folder/'report.json')
        candidates = report['candidates']; horizons = report['protocol']['horizons_minutes']
        selected = report['selected_by_horizon'].get(str(minutes))
        basis_sha = report['comparison']['sha256']
        input_rows = result['rows']; total_rows = result['total_rows']
    elif split == 'VALIDATION':
        if expected_report_sha256 != state.get('pretest_snapshot_sha256'):
            raise BenchmarkError('VALIDATION_REVISION_STALE',409)
        snapshot = _read(folder/'pretest'/'snapshot.json')
        if _hash(folder/'pretest'/'snapshot.json') != expected_report_sha256:
            raise BenchmarkError('VALIDATION_SNAPSHOT_CHANGED',409)
        candidates = [value for value in state.get('candidates',[]) if value.get('status')=='SUCCEEDED']
        if not candidates:
            raise BenchmarkError('VALIDATION_NOT_READY',409)
        horizons = plan['protocol']['horizons_minutes']
        selected = state.get('selected_by_horizon',{}).get(str(minutes))
        ids = model_ids or [row['candidate_id'] for row in candidates]
        if not isinstance(ids,list) or not ids or len(ids)>30 or len(set(ids))!=len(ids) or set(ids)-{row['candidate_id'] for row in candidates}:
            raise BenchmarkError('COMPARISON_MODEL_SELECTION_INVALID')
        split_info = snapshot['splits']['VALIDATION']
        arrays_path = folder/'pretest'/split_info['arrays']['name']
        membership_path = folder/'pretest'/split_info['membership']['name']
        if _hash(arrays_path)!=split_info['arrays']['sha256'] or _hash(membership_path)!=split_info['membership']['sha256']:
            raise BenchmarkError('VALIDATION_SNAPSHOT_CHANGED',409)
        membership = _read(membership_path)['rows']
        predicted = {}
        for candidate in candidates:
            cid = candidate['candidate_id']
            if cid not in ids:
                continue
            descriptor = candidate['validation_predictions']; file = folder/'candidates'/cid/descriptor['name']
            if _hash(file)!=descriptor['sha256']:
                raise BenchmarkError('VALIDATION_PREDICTIONS_CHANGED',409)
            with np.load(file,allow_pickle=False) as data:
                predicted[cid] = data['prediction']
        with np.load(arrays_path,allow_pickle=False) as data:
            actual = data['y']; total_rows = len(actual)
            input_rows = [dict(pair_id=membership[i]['pair_id'],origin_time=membership[i]['origin_time'],
                target_times=membership[i]['target_times'],actual=actual[i].tolist(),
                predictions={cid:predicted[cid][i].tolist() for cid in ids})
                for i in range(offset,min(total_rows,offset+limit))]
        basis_sha = _digest({row['candidate_id']:row['validation_predictions']['sha256'] for row in candidates if row['candidate_id'] in ids})
    else:
        raise BenchmarkError('COMPARISON_SPLIT_INVALID')
    if minutes not in horizons:
        raise BenchmarkError('HORIZON_NOT_IN_FROZEN_PROTOCOL')
    index = horizons.index(minutes)
    rows = [dict(pair_id=row['pair_id'],origin_time=row['origin_time'],target_time=row['target_times'][index],
        actual=row['actual'][index], predictions={key:value[index] for key,value in row['predictions'].items()},
        errors={key:value[index]-row['actual'][index] for key,value in row['predictions'].items()}) for row in input_rows]
    included_ids = set(rows[0]['predictions']) if rows else set(model_ids or [row['candidate_id'] for row in candidates])
    metrics = [dict(model_id=row['candidate_id'],family=row['family'],**row[split.lower()]['per_horizon'][index])
               for row in candidates if row['candidate_id'] in included_ids]
    return dict(schema_version='all-observation-comparison-1',campaign_id=campaign_id,job_id=job_id,
        split=split,horizon_hours=horizon_hours,rows=rows,total_rows=total_rows,returned_rows=len(rows),offset=offset,
        metrics=metrics,metrics_scope='ENTIRE_FIXED_SPLIT_POPULATION_NOT_DISPLAY_PAGE',
        selected_model_id=selected,selection_basis='VALIDATION_ONLY' if selected else 'VALIDATION_NOT_FROZEN',
        baseline_model_id=next((row['candidate_id'] for row in candidates if row['family']=='Persistence'),None),
        choice_id=channel['choice']['choice_id'], source=channel['choice'].get('source'),
        station=channel['choice'].get('station'), item=channel['choice'].get('item'),
        grain=channel['choice'].get('grain'), unit=channel['choice'].get('unit'),
        clock_basis=channel['choice'].get('clock_basis'), representation=channel['choice'].get('representation'),
        window=channel['window'], protocol_sha256=_digest(plan['protocol']),
        snapshot_sha256=state.get('pretest_snapshot_sha256') if split=='VALIDATION' else _read(folder/'report.json')['test_snapshot_sha256'],
        report_sha256=expected_report_sha256,comparison_sha256=basis_sha,markers=MARKERS)
