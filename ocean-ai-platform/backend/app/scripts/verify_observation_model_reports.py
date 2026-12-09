"""Read-only independent recalculation of completed observation benchmarks.

Only trusted, server-generated artifact files beneath the campaign root are
loaded. This is not an uploaded-pickle validator. Arithmetic, chronology,
membership, TRAIN scalers and selection are checked independently, but fresh
inference uses the same frozen PredictionAdapter loader/implementation. A common
implementation error is therefore not ruled out by replay. Derived hourly source
manifests are hash-checked; this CLI does not redo original Parquet aggregation,
approve physical units/sensors/QC, or establish that TEST was never seen before.

Writes are restricted to receipts, summaries and a process lease in receipt_root.
lineage_root separately authorizes existing hourly manifests; receipt_root is
only the evidence destination and need not be the source inventory directory.
No training, operational database, registry, source, model, Git or server writes
occur. Completed local receipts are trusted attestations and reused only after
their exact current report/artifact/snapshot/prediction dependency hashes pass.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import sys
import zipfile

import numpy as np

VERSION = 'observation-model-verifier-1'
SUCCESS = 'PASS_ACTUAL_FULL_FROZEN_MODEL_AND_TEST_REVALIDATION'
CAMPAIGN_ROOT = Path('D:/AI_Observation/outputs/all-observation-benchmarks')
RECEIPT_ROOT = Path('D:/AI_Observation/outputs/all-observation-models-20261209')
CAMPAIGN = re.compile(r'abench-[0-9a-f]{24}')
JOB = re.compile(r'channel-[0-9a-f]{20}')
SHA = re.compile(r'[0-9a-f]{64}')
NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,159}')
NEURAL = {'LSTM', 'GRU', 'TCN', 'PatchTST', 'CNNLSTM', 'TFT', 'iTransformer'}
MAX_JSON = 256 * 1024 * 1024
MAX_ARRAY_BYTES = 512 * 1024 * 1024
MAX_CELLS = 20_000_000


class VerificationError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


class VerificationBusy(VerificationError):
    pass


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False,
                      separators=(',', ':'), allow_nan=False).encode('utf8')


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def _safe(path, root=None):
    path = Path(path).absolute()
    if root is not None and not path.resolve().is_relative_to(Path(root).resolve()):
        raise VerificationError('PATH_OUTSIDE_AUTHORIZED_ROOT')
    for part in (path, *path.parents):
        if part.is_symlink() or getattr(part, 'is_junction', lambda: False)():
            raise VerificationError('REPARSE_PATH_REJECTED')
    return path


def _read(path):
    path = _safe(path)
    if path.stat().st_size > MAX_JSON:
        raise VerificationError('JSON_RESOURCE_BOUND')
    def pairs(values):
        result = {}
        for key, value in values:
            if key in result:
                raise VerificationError('DUPLICATE_JSON_KEY')
            result[key] = value
        return result
    def invalid(_):
        raise VerificationError('NONFINITE_JSON_LITERAL')
    return json.loads(path.read_bytes(), object_pairs_hook=pairs, parse_constant=invalid)


def _sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


@lru_cache(maxsize=65536)
def _cached_sha(path, size, mtime_ns, expected):
    # The observer may reuse this process-local cache only for unchanged local
    # file fingerprints. No persistent mtime-only cache is accepted as evidence.
    return _sha(path)


def _child(directory, name):
    if not isinstance(name, str) or not NAME.fullmatch(name) or name in {'.', '..'}:
        raise VerificationError('ARTIFACT_FILENAME_INVALID')
    return _safe(Path(directory) / name, directory)


def _stamp(value):
    if not isinstance(value, str):
        raise VerificationError('NATIVE_CLOCK_INVALID')
    try:
        stamp = datetime.fromisoformat(value)
    except ValueError:
        raise VerificationError('NATIVE_CLOCK_INVALID') from None
    if stamp.tzinfo is not None or stamp.microsecond:
        raise VerificationError('NATIVE_CLOCK_OFFSET_OR_SUBSECOND')
    return stamp


def _atomic(path, value):
    from app.core.atomic_io import replace_with_retry
    path = _safe(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = _safe(path.with_name(path.name + '.' + secrets.token_hex(8) + '.tmp'), path.parent)
    try:
        with temporary.open('xb') as stream:
            stream.write(canonical(value)); stream.flush(); os.fsync(stream.fileno())
        replace_with_retry(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


@contextmanager
def _lease(root, campaign_id):
    """A kernel-held lease auto-releases on death, including PID reuse.

    The canonical lease is never unlinked/replaced, avoiding stale-owner rename
    races. PID and birth time are diagnostic, not a substitute for the OS lock.
    """
    import psutil
    root = _safe(root); root.mkdir(parents=True, exist_ok=True)
    path = _safe(root / ('.verify-' + campaign_id + '.lock'), root)
    with path.open('a+b') as stream:
        stream.seek(0, os.SEEK_END)
        if stream.tell() == 0:
            stream.write(b'0'); stream.flush()
        stream.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise VerificationBusy('VERIFIER_LEASE_BUSY') from None
        identity = dict(pid=os.getpid(), create_time=psutil.Process().create_time(),
                        acquired_at=datetime.now(timezone.utc).isoformat())
        try:
            _atomic(root / ('.verify-' + campaign_id + '-owner.json'), identity)
            yield
        finally:
            stream.seek(0)
            if os.name == 'nt':
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


class Verifier:
    def __init__(self, folder, channel, plan, receipt_root, lineage_root):
        self.folder, self.channel, self.plan = folder, channel, plan
        self.receipt_root = receipt_root
        self.lineage_root = _safe(lineage_root)
        self.protocol = plan['protocol']; self.horizons = self.protocol['horizons_minutes']
        self.dependencies = {}
        self.receipt = dict(schema_version='independent-actual-all-observation-models-1',
            campaign_id=folder.parent.name, job_id=folder.name,
            created_at_utc=datetime.now(timezone.utc).isoformat(), checks=0,
            test_opened=False, model_fits=0, raw_values_printed=False,
            actual_model_artifact_reloads=0, models=[], test_models=[],
            verification_implementation=dict(version=VERSION, source_sha256=_sha(__file__),
                independent_arithmetic_and_chronology=True, same_frozen_adapter_loader=True,
                original_parquet_aggregation_repeated=False, physical_source_approval=False,
                trusted_server_artifacts_only=True, cpu_threads=1,
                replay_tolerance=dict(rtol=1e-6, atol=1e-6,
                    reason='FLOAT32_NEURAL_INFERENCE_CPU_REDUCTION_TOLERANCE_DIFFERENCES_RECORDED')))

    def require(self, condition, code):
        if not condition:
            raise VerificationError(code)
        self.receipt['checks'] += 1

    def file(self, path, expected):
        path = _safe(path)
        self.require(isinstance(expected, str) and SHA.fullmatch(expected), 'EXPECTED_SHA_INVALID')
        before = path.stat()
        actual = _cached_sha(str(path), before.st_size, before.st_mtime_ns, expected)
        after = path.stat()
        self.require((before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns), 'FILE_CHANGED_DURING_HASH')
        self.require(actual == expected, 'DEPENDENCY_HASH_MISMATCH')
        self.dependencies[str(path)] = dict(sha256=expected, bytes=after.st_size, mtime_ns=after.st_mtime_ns)
        return path

    def near(self, actual, expected):
        if expected is None:
            self.require(actual is None, 'UNDEFINED_METRIC_MUST_BE_NULL')
        else:
            self.require(not isinstance(actual, bool) and isinstance(actual, (int, float)) and
                math.isfinite(actual) and math.isclose(actual, expected, rel_tol=1e-11, abs_tol=1e-11), 'METRIC_MISMATCH')

    def arrays(self, directory, descriptor):
        path = self.file(_child(directory, descriptor['name']), descriptor['sha256'])
        with zipfile.ZipFile(path) as archive:
            self.require(sum(i.file_size for i in archive.infolist()) <= MAX_ARRAY_BYTES, 'NPZ_RESOURCE_BOUND')
        with np.load(path, allow_pickle=False) as saved:
            arrays = {key: saved[key] for key in saved.files}
        self.require(sum(a.size for a in arrays.values()) <= MAX_CELLS, 'ARRAY_CELL_BOUND')
        return arrays

    def chain(self, state):
        self.require(state.get('test_evaluated') is True and state.get('selection_frozen') is True, 'TEST_NOT_READY')
        choice = self.channel['choice']
        self.require(choice.get('representation') == 'SCALAR' and choice.get('scalar_forecast_eligible') is True,
                     'SCALAR_SOURCE_CONTRACT_REQUIRED')
        report_path = self.file(self.folder / 'report.json', state['report_sha256'])
        result = _read(report_path)
        selector_path = self.file(self.folder / 'selector.json', result['selector_sha256'])
        self.require(state['selector_sha256'] == result['selector_sha256'], 'STATUS_SELECTOR_MISMATCH')
        selector = _read(selector_path)
        self.require(selector['selection_basis'] == 'VALIDATION_ONLY' and selector['test_used'] is False, 'TEST_USED_IN_SELECTION')
        self.require(selector['plan_sha256'] == digest(self.plan) and selector['task_id'] == self.folder.name, 'SELECTOR_PLAN_BINDING_MISMATCH')
        self.require(result['choice'] == self.channel['choice'] and result['window'] == self.channel['window'], 'REPORT_SOURCE_WINDOW_MISMATCH')
        self.require(result['protocol'] == dict(self.protocol, train_end=self.channel['window']['train_end']), 'REPORT_PROTOCOL_MISMATCH')
        snapshots = {}
        for directory, expected in [('pretest', result['pretest_snapshot_sha256']), ('test', result['test_snapshot_sha256'])]:
            file = self.file(self.folder / directory / 'snapshot.json', expected)
            snapshot = _read(file); snapshots[directory] = snapshot
            for split in snapshot['splits'].values():
                for kind in ('arrays', 'membership'):
                    descriptor = split[kind]
                    self.file(_child(self.folder / directory, descriptor['name']), descriptor['sha256'])
            metadata = snapshot['metadata']; descriptor = metadata['lineage_manifest']
            self.file(_safe(descriptor['path'], self.lineage_root), descriptor['sha256'])
        self.require(state['pretest_snapshot_sha256'] == result['pretest_snapshot_sha256'] == selector['snapshot_sha256'], 'PRETEST_SNAPSHOT_BINDING_MISMATCH')
        self.require(selector_path.stat().st_mtime_ns <= (self.folder / 'test/snapshot.json').stat().st_mtime_ns, 'SELECTOR_NOT_BEFORE_TEST')
        comparison = result['comparison']
        self.file(_child(self.folder, comparison['name']), comparison['sha256'])
        candidates = result['candidates']; specs = {r['candidate_id']: r for r in self.plan['candidates']}
        ids = [r['candidate_id'] for r in candidates]
        self.require(len(ids) == len(set(ids)) and set(ids) == set(selector['candidate_manifest_sha256']), 'CANDIDATE_POPULATION_MISMATCH')
        blocked_ids = [r['candidate_id'] for r in result['blocked']]
        self.require(len(blocked_ids) == len(set(blocked_ids)) and not set(ids) & set(blocked_ids)
                     and set(ids) | set(blocked_ids) == set(specs), 'REQUESTED_CANDIDATES_NOT_CLOSED')
        for row in candidates:
            cid = row['candidate_id']; directory = _child(self.folder / 'candidates', cid)
            candidate_file = self.file(directory / 'result.json', selector['candidate_manifest_sha256'][cid])
            original = _read(candidate_file)
            self.require({k:v for k,v in row.items() if k != 'test'} == {k:v for k,v in original.items() if k != 'runtime'}, 'REPORT_CANDIDATE_RESULT_MISMATCH')
            self.require(candidate_file.stat().st_mtime_ns <= selector_path.stat().st_mtime_ns, 'CANDIDATE_NOT_CLOSED_BEFORE_SELECTOR')
            self.require(row['status'] == 'SUCCEEDED' and row['test_used_for_training'] is False
                         and row['spec_sha256'] == digest(specs[cid]), 'CANDIDATE_SPEC_OR_TRAINING_MISMATCH')
            self.require(specs[cid]['catalogue']['task'] == 'FORECASTING'
                         and specs[cid]['catalogue']['status'] == 'AVAILABLE', 'SUCCESSFUL_FORECAST_ADAPTER_NOT_DECLARED')
            self.file(_child(directory, row['artifact']['name']), row['artifact']['sha256'])
            self.file(_child(directory, row['validation_predictions']['name']), row['validation_predictions']['sha256'])
        self.require(any(r['family'] == 'Persistence' for r in candidates), 'PERSISTENCE_BASELINE_REQUIRED')
        self.require(result['selected_by_horizon'] == selector['selected_by_horizon']
                     and result['selected_candidate_id'] == selector['selected_candidate_id'], 'REPORT_SELECTOR_MISMATCH')
        return result, selector, snapshots

    def source(self, snapshot, end):
        descriptor = snapshot['metadata']['lineage_manifest']
        with gzip.open(descriptor['path'], 'rb') as stream:
            binary = stream.read(MAX_JSON + 1)
        self.require(len(binary) <= MAX_JSON, 'SOURCE_MANIFEST_RESOURCE_BOUND')
        source = json.loads(binary)
        self.require(source['dataset_sha256'] == snapshot['metadata']['source_dataset_sha256'] ==
                     digest({k:v for k,v in source.items() if k != 'dataset_sha256'}), 'SOURCE_MANIFEST_CONTENT_MISMATCH')
        self.require(source['choice'] == self.channel['choice'] and _stamp(source['selection']['end']) == end, 'SOURCE_MANIFEST_SCOPE_MISMATCH')
        self.require(source['source_qc_interpreted'] is False and source['source_units_approved'] is False
                     and source['physical_sensor_validity_approved'] is False, 'UNSUPPORTED_SOURCE_APPROVAL_CLAIM')
        policy = source['sampling_policy']; window = self.channel['window']
        self.require(policy['policy_sha256'] == digest({k:v for k,v in policy.items() if k != 'policy_sha256'}), 'SAMPLING_POLICY_HASH_MISMATCH')
        self.require(policy['cadence_fit'] == 'TRAIN_CLOCKS_ONLY' and
            _stamp(policy['identity']['train_start']) == _stamp(window['start']) and
            _stamp(policy['identity']['train_end']) == _stamp(window['train_end']), 'SAMPLING_NOT_TRAIN_ONLY')
        cadence = policy['native_cadence_seconds']
        self.require(not isinstance(cadence,bool) and 0 < cadence <= 3600 and
            policy['minimum_unique_finite_clocks'] == max(1,math.ceil(.5*3600/cadence)), 'SOURCE_SAMPLE_THRESHOLD_MISMATCH')
        aggregation = source['aggregation']
        self.require(isinstance(aggregation,dict) and aggregation.get('method') == 'COMPLETED_HOUR_MEAN'
            and aggregation.get('label') == 'HOUR_END', 'UNSUPPORTED_SOURCE_HOUR_AGGREGATION')
        rows = source['rows']; mapping = {r['row_id']: r for r in rows}
        file_ids = {r['file_index'] for r in source['files']}
        self.require(len(mapping) == len(rows) <= 80000, 'SOURCE_HOUR_COUNT_INVALID')
        previous = None
        for row in rows:
            clock = _stamp(row['observed_at_native'])
            self.require(clock < end and (previous is None or previous < clock), 'SOURCE_HOUR_ORDER_OR_BOUNDARY')
            self.require(clock.minute == clock.second == 0, 'SOURCE_HOUR_END_NOT_EXACT')
            previous = clock
            self.require(math.isfinite(row['value']) and row['unique_finite_observations'] >= policy['minimum_unique_finite_clocks'], 'SOURCE_HOUR_QUALIFICATION_INVALID')
            self.require(isinstance(row['source_refs'],list) and row['source_refs'] and all(
                r['file_index'] in file_ids and r['matching_raw_rows'] > 0 and
                0 <= r['first_parquet_row_number'] <= r['last_parquet_row_number'] for r in row['source_refs']), 'SOURCE_HOUR_ORIGINAL_LOCATOR_INVALID')
            identity = dict(choice_id=self.channel['choice']['choice_id'], sampling_policy_sha256=policy['policy_sha256'],
                hour_end=row['observed_at_native'], source_refs=row['source_refs'], mean_value=float(row['value']))
            self.require(row['row_id'] == digest(identity), 'SOURCE_HOUR_LOCATOR_VALUE_HASH_MISMATCH')
        return mapping, policy

    def split(self, name, snapshot, source_rows):
        directory = self.folder / ('test' if name == 'TEST' else 'pretest')
        descriptor = snapshot['splits'][name]
        arrays = self.arrays(directory, descriptor['arrays'])
        membership = _read(_child(directory, descriptor['membership']['name'])); rows = membership['rows']
        self.require(membership['membership_sha256'] == digest(rows), 'MEMBERSHIP_CONTENT_HASH_MISMATCH')
        x, y, seasonal = (arrays[k] for k in ('x', 'y', 'seasonal'))
        self.require(x.ndim == y.ndim == seasonal.ndim == 2 and len(x) == len(y) == len(seasonal) == len(rows) == descriptor['rows'], 'SPLIT_ARRAY_SHAPE_MISMATCH')
        self.require(x.shape[1] == self.protocol['lookback_steps'] and y.shape[1] == seasonal.shape[1] == len(self.horizons)
                     and np.isfinite(x).all() and np.isfinite(y).all() and np.isfinite(seasonal).all(), 'SPLIT_FINITE_OR_DIMENSION_FAILURE')
        window = self.channel['window']; bounds = {'TRAIN': ('start', 'train_end'), 'VALIDATION': ('train_end', 'validation_end'), 'TEST': ('validation_end', 'end')}
        low, high = (_stamp(window[k]) for k in bounds[name]); previous = None; seen = set()
        cadence = snapshot['metadata']['cadence_seconds']
        source_clocks = {_stamp(r['observed_at_native']) for r in source_rows.values()}
        period = self.protocol['seasonal_period_minutes'];stride = self.protocol['origin_stride_minutes']*60
        self.require(cadence > 0 and stride % cadence == 0 and period > 0, 'CADENCE_OR_STRIDE_INVALID')
        epoch = datetime(1970,1,1);expected_origins = []
        for origin in sorted(t for t in source_clocks if low <= t < high and int((t-epoch).total_seconds()) % stride == 0):
            features = [origin-timedelta(seconds=cadence*i) for i in reversed(range(self.protocol['lookback_steps']))]
            targets = [origin+timedelta(minutes=h) for h in self.horizons]
            seasons = [target-timedelta(minutes=period*max(1,math.ceil((target-origin).total_seconds()/60/period))) for target in targets]
            if features[0] >= _stamp(window['start']) and max(targets) < high and all(t in source_clocks for t in [*features,*targets,*seasons]):
                expected_origins.append(origin)
        self.require([_stamp(r['origin_time']) for r in rows] == expected_origins, 'COMMON_ELIGIBLE_ORIGIN_POPULATION_MISMATCH')
        for index, row in enumerate(rows):
            origin = _stamp(row['origin_time']); targets = list(map(_stamp, row['target_times']))
            features = list(map(_stamp, row['feature_times'])); seasons = list(map(_stamp, row['seasonal_times']))
            self.require(row['split'] == name and low <= origin < high and max(targets) < high, 'SPLIT_CLOCK_BOUNDARY_FAILURE')
            self.require(previous is None or previous < origin, 'ORIGIN_ORDER_FAILURE'); previous = origin
            self.require(len(features) == x.shape[1] and len(targets) == len(seasons) == y.shape[1], 'MEMBERSHIP_DIMENSION_FAILURE')
            self.require(features[-1] == origin and max(features) <= origin and max(seasons) <= origin, 'FUTURE_FEATURE_OR_SEASONAL_REFERENCE')
            self.require(min(features) >= _stamp(window['start']), 'FEATURE_PRECEDES_FROZEN_TRAIN_START')
            expected_seasons = [target-timedelta(minutes=period*max(1,math.ceil((target-origin).total_seconds()/60/period))) for target in targets]
            self.require(seasons == expected_seasons, 'SEASONAL_NOT_MOST_RECENT_EXACT_CAUSAL_PERIOD')
            self.require(all((b-a).total_seconds() == cadence for a,b in zip(features,features[1:])), 'COMPRESSED_OR_IMPUTED_INPUT_CLOCK')
            self.require(all(target-origin == timedelta(minutes=h) for target,h in zip(targets,self.horizons)), 'HORIZON_ALIGNMENT_FAILURE')
            self.require(row['pair_id'] not in seen and row['pair_id'] == digest(dict(choice_id=self.channel['choice']['choice_id'],
                **{k:v for k,v in row.items() if k != 'pair_id'})), 'ORIGIN_TARGET_PAIR_HASH_FAILURE'); seen.add(row['pair_id'])
            for key, clocks, values in [('feature_row_ids',features,x[index]), ('target_row_ids',targets,y[index]), ('seasonal_row_ids',seasons,seasonal[index])]:
                self.require(len(row[key]) == len(clocks), 'SOURCE_LOCATOR_DIMENSION_FAILURE')
                for ids, clock, value in zip(row[key],clocks,values):
                    self.require(len(ids) == 1 and ids[0] in source_rows, 'SOURCE_HOUR_LOCATOR_MISSING')
                    source = source_rows[ids[0]]
                    self.require(_stamp(source['observed_at_native']) == clock and float(value) == source['value'], 'SOURCE_HOUR_CLOCK_VALUE_MISMATCH')
        return arrays, membership

    def metrics(self, actual, prediction, baseline, expected):
        self.require(actual.shape == prediction.shape == baseline.shape and np.isfinite(prediction).all(), 'PREDICTION_SHAPE_OR_FINITE_FAILURE')
        error = prediction-actual
        self.require(expected['count'] == len(actual), 'METRIC_SAMPLE_COUNT_MISMATCH')
        for key, value in [('mae',np.abs(error).mean()), ('rmse',np.sqrt(np.mean(error**2))), ('bias',error.mean())]:
            self.near(expected[key], float(value))
        self.require(len(expected['per_horizon']) == len(self.horizons), 'METRIC_HORIZON_COUNT_MISMATCH')
        for index, horizon in enumerate(self.horizons):
            cell = expected['per_horizon'][index]; e = error[:,index]
            self.require(cell['horizon_minutes'] == horizon and cell['count'] == len(actual), 'METRIC_HORIZON_OR_POPULATION_MISMATCH')
            rmse = float(np.sqrt(np.mean(e**2))); reference = float(np.sqrt(np.mean((baseline[:,index]-actual[:,index])**2)))
            variance = float(np.sum((actual[:,index]-actual[:,index].mean())**2))
            for key, value in [('mae',float(np.abs(e).mean())), ('rmse',rmse), ('bias',float(e.mean())),
                ('r2',float(1-np.sum(e**2)/variance) if variance else None),
                ('skill_vs_persistence',1-rmse/reference if reference else None)]:
                self.near(cell[key],value)

    def selector(self, result, selector):
        candidates = result['candidates']
        chosen = min(candidates,key=lambda r:(r['validation']['mae'],r['candidate_id']))
        self.require(selector['selected_candidate_id'] == chosen['candidate_id'], 'VALIDATION_GLOBAL_SELECTION_MISMATCH')
        for index, horizon in enumerate(self.horizons):
            chosen = min(candidates,key=lambda r:(r['validation']['per_horizon'][index]['mae'],r['candidate_id']))
            self.require(selector['selected_by_horizon'][str(horizon)] == chosen['candidate_id'], 'VALIDATION_HORIZON_SELECTION_MISMATCH')

    def reuse(self, existing, result):
        expected = {r['candidate_id']:r['artifact']['sha256'] for r in result['candidates']}
        actual = {r['candidate_id']:r['artifact_sha256'] for r in existing.get('models',[])}
        self.require(existing.get('status') == SUCCESS and existing.get('campaign_id') == self.folder.parent.name
            and existing.get('job_id') == self.folder.name and existing.get('test_opened') is True
            and existing.get('selector_verified') is True and existing.get('whole_report_sha256') == _sha(self.folder/'report.json'), 'EXISTING_RECEIPT_BINDING_MISMATCH')
        self.require(actual == expected and len(existing.get('models',[])) == len(expected)
            and {r['candidate_id'] for r in existing.get('test_models',[])} == set(expected)
            and existing.get('actual_model_artifact_reloads',0) >= 2*len(expected), 'EXISTING_RECEIPT_MODEL_BINDING_MISMATCH')

    def fresh(self, result, selector, snapshots):
        from threadpoolctl import threadpool_limits
        from app.ml.prediction_adapters import PredictionAdapter
        window = self.channel['window']; pretest = snapshots['pretest']; test_snapshot = snapshots['test']
        source, policy = self.source(pretest,_stamp(window['validation_end']))
        train, train_membership = self.split('TRAIN',pretest,source)
        validation, val_membership = self.split('VALIDATION',pretest,source)
        source, test_policy = self.source(test_snapshot,_stamp(window['end']))
        self.require(policy == test_policy and pretest['metadata']['cadence_seconds'] == test_snapshot['metadata']['cadence_seconds'], 'TEST_CHANGED_TRAIN_SAMPLING_POLICY')
        test, test_membership = self.split('TEST',test_snapshot,source)
        comparison = self.arrays(self.folder,result['comparison'])
        self.require(np.array_equal(comparison['actual'],test['y'])
            and comparison['pair_ids'].tolist() == [r['pair_id'] for r in test_membership['rows']]
            and comparison['origin_times'].tolist() == [r['origin_time'] for r in test_membership['rows']]
            and comparison['target_times'].tolist() == [r['target_times'] for r in test_membership['rows']], 'TEST_COMMON_COMPARISON_AXES_MISMATCH')
        self.require(comparison['predictions'].shape == (len(test['y']),len(result['candidates']),len(self.horizons)), 'TEST_PREDICTION_POPULATION_MISMATCH')
        neural = any(r['family'] in NEURAL for r in result['candidates'])
        torch = None
        if neural:
            import torch
            previous = (torch.get_num_threads(),torch.are_deterministic_algorithms_enabled(),torch.is_deterministic_algorithms_warn_only_enabled())
            torch.set_num_threads(1);torch.use_deterministic_algorithms(True)
        try:
            with threadpool_limits(limits=1):
                for index, row in enumerate(result['candidates']):
                    cid, family = row['candidate_id'],row['family']; directory = self.folder/'candidates'/cid
                    self.require(row['train_membership_sha256'] == train_membership['membership_sha256']
                        and row['validation_membership_sha256'] == val_membership['membership_sha256'], 'MODEL_COMMON_MEMBERSHIP_MISMATCH')
                    saved = self.arrays(directory,row['validation_predictions'])['prediction']
                    baseline = np.repeat(validation['x'][:,-1:],len(self.horizons),axis=1)
                    self.metrics(validation['y'],saved,baseline,row['validation'])
                    model = PredictionAdapter.load_artifact(directory/row['artifact']['name'],expected_sha256=row['artifact']['sha256'])
                    fit_x = train['seasonal'] if family == 'SeasonalNaive' else train['x']
                    scale = np.std(fit_x,axis=0);scale = np.where(scale<1e-12,1.,scale)
                    target_scale = np.std(train['y'],axis=0);target_scale = np.where(target_scale<1e-12,1.,target_scale)
                    self.require(np.array_equal(model.x_mean,np.mean(fit_x,axis=0)) and np.array_equal(model.x_scale,scale)
                        and np.array_equal(model.y_mean,np.mean(train['y'],axis=0)) and np.array_equal(model.y_scale,target_scale), 'PREPROCESSING_NOT_EXACT_TRAIN_ONLY')
                    self.require(model.model_id == family and model.parameters == row['parameters']
                        and model.runtime['seed'] == self.protocol['seed'], 'LOADED_MODEL_CONFIGURATION_MISMATCH')
                    replay = np.asarray(model.predict(validation['seasonal'] if family == 'SeasonalNaive' else validation['x']))
                    self.require(np.allclose(replay,saved,rtol=1e-6,atol=1e-6), 'VALIDATION_ARTIFACT_REPLAY_MISMATCH')
                    detail = dict(candidate_id=cid,family=family,artifact_sha256=row['artifact']['sha256'],
                        validation_rows=len(saved),metrics_independently_recalculated=True,
                        fresh_replay_max_absolute_difference=float(np.max(np.abs(replay-saved))))
                    summary = row['training_summary']
                    if family in NEURAL:
                        history = summary['history']; minimum = self.protocol['training_options']['min_epochs']
                        self.require(summary['preprocessing_fit'] == 'TRAIN_ONLY' and summary['checkpoint_monitor'] == 'VALIDATION_ONLY'
                            and summary['test_used_for_training'] is False and len(history) == summary['actual_epochs'] >= minimum, 'NEURAL_CHECKPOINT_PROTOCOL_MISMATCH')
                        best = min(history,key=lambda e:(e['validation_loss'],e['epoch']))
                        self.require(best['epoch'] == summary['best_epoch'], 'BEST_EPOCH_NOT_VALIDATION_MINIMUM')
                        vx = torch.as_tensor(model.prepare_features(validation['x']).reshape(-1,model.lookback_steps,model.observation_dimensions),dtype=torch.float32)
                        vy = torch.as_tensor((validation['y']-model.y_mean)/model.y_scale,dtype=torch.float32)
                        total = 0.;batch = model.parameters['batch_size'];model.model.eval()
                        with torch.no_grad():
                            for at in range(0,len(vx),batch):
                                prediction = model.model(vx[at:at+batch])
                                total += float(torch.nn.functional.mse_loss(prediction,vy[at:at+batch]))*len(prediction)
                        self.near(total/len(vx),summary['best_validation_loss'])
                        self.near(best['validation_loss'],summary['best_validation_loss'])
                        if summary['stop_reason'] == 'MAX_EPOCHS':
                            self.require(summary['sufficient_training'] is False and summary['converged'] is False, 'EPOCH_CAP_MISLABELED_CONVERGENCE')
                        detail['learning'] = {k:summary[k] for k in ('actual_epochs','best_epoch','stop_reason','sufficient_training','converged')}
                        detail['best_validation_objective_replayed'] = True
                    self.receipt['models'].append(detail);self.receipt['actual_model_artifact_reloads'] += 1
                    # A second fresh object mirrors separate serving/restart replay.
                    model = PredictionAdapter.load_artifact(directory/row['artifact']['name'],expected_sha256=row['artifact']['sha256'])
                    prediction = np.asarray(model.predict(test['seasonal'] if family == 'SeasonalNaive' else test['x']))
                    saved_test = comparison['predictions'][:,index,:]
                    self.require(np.allclose(prediction,saved_test,rtol=1e-6,atol=1e-6), 'TEST_ARTIFACT_REPLAY_MISMATCH')
                    baseline = np.repeat(test['x'][:,-1:],len(self.horizons),axis=1)
                    self.metrics(test['y'],saved_test,baseline,row['test'])
                    self.receipt['test_models'].append(dict(candidate_id=cid,family=family,test_rows=len(prediction),
                        metrics_independently_recalculated=True,fresh_replay_max_absolute_difference=float(np.max(np.abs(prediction-saved_test)))))
                    self.receipt['actual_model_artifact_reloads'] += 1
        finally:
            if torch is not None:
                torch.use_deterministic_algorithms(previous[1],warn_only=previous[2]);torch.set_num_threads(previous[0])
        self.selector(result,selector)
        self.receipt.update(status=SUCCESS,test_opened=True,selector_verified=True,
            train_rows=len(train['x']),validation_rows=len(validation['x']),test_rows=len(test['x']),
            horizons_minutes=self.horizons,completed_models_verified=len(result['candidates']),
            requested_models=len(self.plan['candidates']),whole_report_sha256=_sha(self.folder/'report.json'),
            test_source_snapshot_sha256=result['test_snapshot_sha256'],
            selected_source={k:self.channel['choice'][k] for k in ('source','station','item','grain')})
        return self.receipt

    def finish_hashes(self):
        for path, descriptor in list(self.dependencies.items()):
            self.file(path,descriptor['sha256'])


def _environment(campaign, plan):
    environment = _read(campaign/'environment.json')
    if digest(environment) != plan['environment_sha256']:
        raise VerificationError('ENVIRONMENT_CONTENT_HASH_MISMATCH')
    sources = environment.get('kernel_sha256')
    if not isinstance(sources,dict) or not sources:
        raise VerificationError('FROZEN_SOURCE_ENVIRONMENT_REQUIRED')
    app = Path(__file__).resolve().parents[1]
    for name, expected in sources.items():
        if not NAME.fullmatch(name):
            raise VerificationError('ENVIRONMENT_FILENAME_INVALID')
        path = app/'ml'/name
        if not path.exists():
            path = app/'services'/name
        if _sha(_safe(path)) != expected:
            raise VerificationError('FROZEN_SOURCE_ENVIRONMENT_CHANGED')
    if environment.get('libraries'):
        import importlib.metadata
        for name, version in environment['libraries'].items():
            if version is not None and importlib.metadata.version(name) != version:
                raise VerificationError('FROZEN_LIBRARY_ENVIRONMENT_CHANGED')


def verify_campaign(campaign_id, *, campaign_root=None, receipt_root=None, lineage_root=None, max_jobs=1):
    """Hash-check/reuse all completed receipts; replay at most max_jobs new jobs.

    verified_jobs includes reused results. Pending TEST-complete jobs without a
    receipt are counted when the replay cap is reached. Incomplete TEST folders
    are never opened. A changed existing receipt/dependency is an error, not an
    automatic rewrite of previously published evidence.
    """
    if not CAMPAIGN.fullmatch(str(campaign_id)):
        raise VerificationError('CAMPAIGN_ID_INVALID')
    if type(max_jobs) is not int or not 1 <= max_jobs <= 100:
        raise VerificationError('MAX_JOBS_INVALID')
    root = _safe(campaign_root or CAMPAIGN_ROOT)
    receipts = _safe(receipt_root or RECEIPT_ROOT)
    lineage = _safe(lineage_root or (Path(os.getenv('ALL_OBSERVATION_DATA_ROOT',str(RECEIPT_ROOT))) / 'hourly-series'))
    campaign = _safe(root/campaign_id,root)
    summary = dict(schema_version='observation-model-verification-summary-1',campaign_id=campaign_id,
        status='PASS',verified_jobs=[],failed_jobs=[],pending_completed_jobs=0,skipped_incomplete_jobs=0,
        new_verified_jobs=0,max_jobs=max_jobs,model_fits=0,operational_writes=0,
        source_model_git_writes=0,created_at_utc=datetime.now(timezone.utc).isoformat())
    with _lease(receipts,campaign_id):
        try:
            plan = _read(campaign/'plan.json');state = _read(campaign/'status.json')
            if _sha(campaign/'plan.json') != state['plan_sha256'] or digest(plan) != state['plan_sha256']:
                raise VerificationError('CAMPAIGN_PLAN_HASH_MISMATCH')
            _environment(campaign,plan)
            seen = set()
            for channel in plan['channels']:
                job_id = channel['task_id']
                if not JOB.fullmatch(str(job_id)) or job_id in seen:
                    raise VerificationError('PLAN_JOB_ID_INVALID_OR_DUPLICATE')
                seen.add(job_id);folder = _safe(campaign/job_id,campaign);status_file = folder/'status.json'
                if not status_file.exists():
                    summary['skipped_incomplete_jobs'] += 1;continue
                job_state = _read(status_file)
                if job_state.get('test_evaluated') is not True:
                    summary['skipped_incomplete_jobs'] += 1;continue
                receipt_path = _safe(receipts/('independent-actual-model-validation-'+job_id+'.json'),receipts)
                existing = _read(receipt_path) if receipt_path.exists() else None
                implementation = existing.get('verification_implementation') if existing else None
                needs_fresh = existing is None or (implementation is not None and implementation.get('source_sha256') != _sha(__file__))
                if needs_fresh and summary['new_verified_jobs'] >= max_jobs:
                    summary['pending_completed_jobs'] += 1;continue
                verifier = Verifier(folder,channel,plan,receipts,lineage)
                try:
                    result, selector, snapshots = verifier.chain(job_state)
                    verifier.selector(result,selector)
                    if existing is not None:
                        verifier.reuse(existing,result)
                    if not needs_fresh:
                        reused=True
                    else:
                        receipt = verifier.fresh(result,selector,snapshots)
                        verifier.finish_hashes()
                        receipt['verification_dependencies'] = verifier.dependencies
                        if existing is not None:
                            history = receipts/'verification-history'
                            _atomic(history/(job_id+'-'+_sha(receipt_path)+'.json'),existing)
                        _atomic(receipt_path,receipt)
                        summary['new_verified_jobs'] += 1;reused=False
                    verifier.finish_hashes()
                    summary['verified_jobs'].append(dict(job_id=job_id,receipt_path=str(receipt_path),
                        receipt_sha256=_sha(receipt_path),report_sha256=job_state['report_sha256'],reused=reused))
                except Exception as error:
                    code = error.code if isinstance(error,VerificationError) else 'VERIFICATION_'+type(error).__name__.upper()
                    failure=dict(job_id=job_id,code=code)
                    summary['failed_jobs'].append(failure)
                    _atomic(receipts/('verification-diagnostic-'+job_id+'.json'),dict(status='FAILED',campaign_id=campaign_id,**failure))
        except Exception as error:
            summary['failed_jobs'].append(dict(job_id=None,code=error.code if isinstance(error,VerificationError) else 'VERIFICATION_'+type(error).__name__.upper()))
        summary['status'] = 'FAILED' if summary['failed_jobs'] else 'PASS'
        _atomic(receipts/('verification-summary-'+campaign_id+'.json'),summary)
    return summary


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--campaign','--campaign-id',dest='campaign_id',required=True)
    parser.add_argument('--campaign-root','--benchmark-root',dest='campaign_root',type=Path)
    parser.add_argument('--receipt-root','--evidence-root',dest='receipt_root',type=Path)
    parser.add_argument('--lineage-root','--source-lineage-root',dest='lineage_root',type=Path)
    parser.add_argument('--max-jobs',type=int,default=1)
    args=parser.parse_args(argv)
    try:
        summary=verify_campaign(args.campaign_id,campaign_root=args.campaign_root,
            receipt_root=args.receipt_root,lineage_root=args.lineage_root,max_jobs=args.max_jobs)
    except VerificationBusy as error:
        print(json.dumps(dict(status='BUSY',code=error.code)));return 2
    except (VerificationError,OSError,ValueError,KeyError) as error:
        print(json.dumps(dict(status='FAILED',code=error.code if isinstance(error,VerificationError) else type(error).__name__)));return 1
    print(json.dumps(summary,ensure_ascii=False))
    return 1 if summary['failed_jobs'] else 0


if __name__=='__main__':
    raise SystemExit(main())
