"""Two private TRAIN/VALIDATION workers; only the coordinator publishes views/TEST.

No model setting, fit order inside a job, numerical kernel or TEST gate changes.
Completed jobs move between private locations and replay before an exclusive
Windows directory rename makes the whole job visible to the coordinator.
"""
from __future__ import annotations

from pathlib import Path
from datetime import datetime, timezone
import hashlib
import json
import os
import secrets
import sys
import time

import numpy as np

from app.services import long_term_forecast_runner as runner
from app.services import long_term_forecast_data as data
from app.services import long_term_forecast_study as campaign
from app.services.long_term_forecast_training import run_candidate_job

VERSION = 'long-term-staged-prefit-1'
WORKERS = 2


def _now():
    return datetime.now(timezone.utc).isoformat()


def _safe(path, root):
    return data._safe(path, root)


def _write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.' + secrets.token_hex(8) + '.tmp')
    with temporary.open('xb') as stream:
        stream.write(data.canonical(value))
    os.replace(temporary, path)


def _read(path):
    return json.loads(Path(path).read_bytes())


def _hash(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _rename_exclusive(source, destination):
    """Never replace a directory the authoritative writer has already created."""
    if os.name != 'nt':
        raise ValueError('PREFIT_EXCLUSIVE_DIRECTORY_PUBLICATION_REQUIRES_WINDOWS')
    deadline = time.monotonic() + 2.
    while True:
        try:
            os.rename(source, destination)
            return True
        except OSError as error:
            if Path(destination).exists():
                return False
            if (not isinstance(error, PermissionError)
                    or getattr(error, 'winerror', None) not in {5, 32}
                    or time.monotonic() >= deadline):
                raise
            time.sleep(.05)


def _artifact_integrity(descriptor, folder, job):
    artifact = _safe(descriptor['path'], folder)
    if artifact.parent != Path(folder).absolute() or _hash(artifact) != descriptor['sha256']:
        raise ValueError('PREFIT_ARTIFACT_BINDING_CHANGED')
    state = _read(artifact)
    if (state.get('spec') != job['spec']
            or state.get('config', {}).get('source_snapshot_sha256') != job['config']['source_snapshot_sha256']):
        raise ValueError('PREFIT_MODEL_SOURCE_OR_SETTINGS_CHANGED')
    if state.get('adapter'):
        name = state['adapter']['file']
        if Path(name).name != name or Path(name).is_absolute():
            raise ValueError('PREFIT_INTERNAL_MODEL_PATH_MUST_BE_RELATIVE_BASENAME')
        weights = _safe(Path(folder) / name, folder)
        if _hash(weights) != state['adapter']['sha256']:
            raise ValueError('PREFIT_MODEL_WEIGHTS_CHANGED')


def _axis_integrity(path, descriptor, packet, prediction):
    if Path(descriptor['name']).name != descriptor['name'] or _hash(path) != descriptor['sha256']:
        raise ValueError('PREFIT_VALIDATION_AXES_HASH_CHANGED')
    with np.load(path, allow_pickle=False) as arrays:
        if set(arrays.files) != {'origin_times', 'target_times', 'pair_ids', 'station_ids', 'actual', 'prediction'}:
            raise ValueError('PREFIT_VALIDATION_AXES_SCHEMA_CHANGED')
        for key in ('origin_times', 'target_times', 'pair_ids', 'station_ids'):
            if not np.array_equal(arrays[key], np.asarray(packet[key])):
                raise ValueError('PREFIT_VALIDATION_POPULATION_CHANGED')
        if (not np.array_equal(arrays['actual'], packet['y'])
                or not np.array_equal(arrays['prediction'], prediction)
                or not np.isfinite(arrays['prediction']).all()):
            raise ValueError('PREFIT_VALIDATION_VALUES_CHANGED')


def _job_binding(job, binding):
    if (data.digest(job) != binding['job_sha256']
            or job['job_id'] != binding['job_id']
            or job['config']['source_snapshot_sha256'] != binding['source_snapshot_sha256']):
        raise ValueError('PREFIT_FROZEN_JOB_BINDING_CHANGED')


def _only_train_validation(packet):
    allowed = {'x', 'y', 'origin_times', 'target_times', 'station_ids', 'pair_ids',
               'seasonal_baseline', 'harmonic_times', 'harmonic_values', 'harmonic_station_ids'}
    if not isinstance(packet, dict) or set(packet) - allowed:
        raise ValueError('PREFIT_ACCEPTS_TRAIN_VALIDATION_PACKETS_ONLY')


def prepare_and_publish(job, train, validation, *, staging_root, canonical_jobs, binding,
                        verify_context, callback=None, publication_allowed=lambda: True):
    """One exact frozen job, no selector/index/TEST writes or canonical overwrite."""
    _job_binding(job, binding)
    _only_train_validation(train)
    _only_train_validation(validation)
    staging_root, canonical_jobs = Path(staging_root).absolute(), Path(canonical_jobs).absolute()
    if (staging_root.resolve().is_relative_to(canonical_jobs.resolve())
            or canonical_jobs.resolve().is_relative_to(staging_root.resolve())):
        raise ValueError('PREFIT_STAGING_MUST_BE_SEPARATE_FROM_CANONICAL_JOBS')
    staging_root.mkdir(parents=True, exist_ok=True)
    canonical_jobs.mkdir(parents=True, exist_ok=True)
    canonical = _safe(canonical_jobs / job['job_id'], canonical_jobs)
    if canonical.exists():
        return dict(status='SKIPPED_CANONICAL_OWNED', job_id=job['job_id'], test_opened=False)
    verify_context()
    stage_jobs = _safe(staging_root / 'fit', staging_root)
    status = run_candidate_job(job, train, validation, stage_jobs, callback)
    stage = _safe(stage_jobs / job['job_id'], staging_root)
    if (status['status'] != 'SUCCEEDED' or status.get('test_opened') is not False
            or _read(stage / 'job.json') != job or status['job_sha256'] != data.digest(job)):
        raise ValueError('PREFIT_JOB_DID_NOT_COMPLETE_AS_FROZEN')
    _artifact_integrity(status['artifact'], stage, job)
    with np.load(stage / 'validation-predictions.npz', allow_pickle=False) as arrays:
        prediction = arrays['prediction'].copy()
    status.update(validation_axes=runner._write_predictions(stage / 'validation-axes.npz', validation, prediction),
                  train_target_max_time=max(map(str, np.asarray(train['target_times']).reshape(-1))))
    _axis_integrity(stage / 'validation-axes.npz', status['validation_axes'], validation, prediction)
    _write(stage / 'status.json', status)
    artifact_sha = status['artifact']['sha256']
    axes_sha = status['validation_axes']['sha256']

    # A real relocation inside private staging proves internal model references
    # are relative; the old absolute directory no longer exists during replay.
    relocated_parent = _safe(staging_root / 'relocation-verified', staging_root)
    relocated_parent.mkdir(exist_ok=True)
    relocated = _safe(relocated_parent / job['job_id'], staging_root)
    if not _rename_exclusive(stage, relocated):
        raise ValueError('PREFIT_PRIVATE_RELOCATION_DESTINATION_ALREADY_EXISTS')
    status['artifact']['path'] = str(relocated / Path(status['artifact']['path']).name)
    _write(relocated / 'status.json', status)
    replay = run_candidate_job(job, train, validation, relocated_parent)
    if not replay.get('resumed_verified'):
        raise ValueError('PREFIT_RELOCATED_CHECKPOINT_NOT_REPLAYED')
    _artifact_integrity(status['artifact'], relocated, job)
    _axis_integrity(relocated / 'validation-axes.npz', status['validation_axes'], validation, prediction)
    verify_context()
    _job_binding(job, binding)
    if any(p.name.lower().startswith('test') or p.name.lower().startswith('selector')
           for p in relocated.iterdir()):
        raise ValueError('PREFIT_FORBIDDEN_TEST_OR_SELECTOR_FILE')
    if not publication_allowed():
        return dict(status='RETAINED_STAGED_OWNER_STOPPED', job_id=job['job_id'],
                    artifact_sha256=artifact_sha, validation_axes_sha256=axes_sha, test_opened=False)

    status['artifact']['path'] = str(canonical / Path(status['artifact']['path']).name)
    _write(relocated / 'status.json', status)
    proof = dict(schema_version=VERSION, job_id=job['job_id'], binding=binding,
                 publisher_pid=os.getpid(), publication='EXCLUSIVE_COMPLETE_DIRECTORY_RENAME',
                 numerical_settings_changed=False, artifact_bytes_changed=False,
                 original_artifact_sha256=artifact_sha, validation_axes_sha256=axes_sha,
                 private_relocation_fresh_replay_verified=True, test_opened=False,
                 index_or_selector_written=False, ready_at=_now(), resource=resource_snapshot(),
                 execution_concurrency=dict(prefit_processes=2, coordinator_fit_processes=1,
                     inference_environment_preserved=True, original_training_threads=1),
                 wall_time_is_actual_concurrent_execution_not_serial_benchmark=True)
    _write(relocated / 'prefit-publication.json', proof)
    allowed = publication_allowed()
    if allowed and _rename_exclusive(relocated, canonical):
        return dict(status='PUBLISHED', job_id=job['job_id'], artifact_sha256=artifact_sha,
                    validation_axes_sha256=axes_sha, test_opened=False,
                    private_relocation_fresh_replay_verified=True)
    # A main-writer race never damages either candidate. Retain the staged copy
    # with its own valid outer path, and leave canonical bytes entirely alone.
    status['artifact']['path'] = str(relocated / Path(status['artifact']['path']).name)
    _write(relocated / 'status.json', status)
    return dict(status='RETAINED_STAGED_CANONICAL_OWNED' if allowed else 'RETAINED_STAGED_OWNER_STOPPED', job_id=job['job_id'],
                artifact_sha256=artifact_sha, validation_axes_sha256=axes_sha, test_opened=False)


def _context(folder, preparation_plan, data_root, expected_matrix_sha256=None):
    folder, data_root = Path(folder).absolute(), Path(data_root).absolute()
    frozen = _read(_safe(folder / 'execution-matrix.json', folder))
    if (frozen.get('matrix_sha256') != data.digest({k: v for k, v in frozen.items() if k != 'matrix_sha256'})
            or expected_matrix_sha256 not in (None, frozen['matrix_sha256'])):
        raise ValueError('PREFIT_EXECUTION_MATRIX_CHANGED')
    plan = _read(preparation_plan)
    data._verified_plan(plan)
    if frozen['preparation_plan_sha256'] != plan['plan_sha256']:
        raise ValueError('PREFIT_PREPARATION_PLAN_CHANGED')
    runner._verify_execution_environment(folder)
    runner._verify_population_identity(frozen, data_root)
    return frozen, plan


def owner_stop_reason(folder, owner):
    lock = Path(folder) / 'runner.lock'
    if not lock.exists():
        return 'COORDINATOR_LOCK_REMOVED'
    if lock.is_symlink() or getattr(lock, 'is_junction', lambda: False)():
        return 'COORDINATOR_LOCK_REPARSE_REJECTED'
    try:
        if (lock.read_text().strip() != str(owner['pid'])
                or lock.stat().st_mtime_ns != owner['lock_mtime_ns']):
            return 'COORDINATOR_OWNER_CHANGED'
    except (FileNotFoundError, PermissionError):
        return 'COORDINATOR_OWNERSHIP_UNAVAILABLE'
    if not runner._pid_alive(owner['pid']):
        return 'COORDINATOR_EXITED'
    birth = _process_birth(owner['pid'])
    if birth is None or owner.get('create_time') is None:
        return 'COORDINATOR_IDENTITY_UNVERIFIABLE'
    if birth != owner['create_time']:
        return 'COORDINATOR_PID_REUSED'
    control = Path(folder) / 'runner-control.json'
    if control.exists():
        try:
            command = _read(control)
        except FileNotFoundError:
            return 'COORDINATOR_CONTROL_TRANSITION'
        if (command.get('command') == 'STOP_AFTER_CURRENT_JOB'
                and command.get('expected_worker_pid') in (None, owner['pid'])):
            return 'COORDINATOR_STOP_REQUESTED'
    return None


def resource_snapshot():
    try:
        import psutil
    except ImportError:
        return dict(available_memory_bytes=None, process_rss_bytes=None,
                    telemetry='PSUTIL_UNAVAILABLE_NO_FIT_ALLOWED')
    return dict(available_memory_bytes=psutil.virtual_memory().available,
                process_rss_bytes=psutil.Process().memory_info().rss,
                logical_cpu_count=psutil.cpu_count(), telemetry='ACTUAL_PSUTIL')


def _process_birth(pid):
    try:
        import psutil
        return psutil.Process(pid).create_time()
    except (ImportError, OSError):
        return None
    except Exception as error:
        # psutil NoSuchProcess/AccessDenied are deliberately treated as unknown,
        # never as permission to keep an unowned background queue alive.
        if type(error).__name__ in {'NoSuchProcess', 'AccessDenied', 'ZombieProcess'}:
            return None
        raise


def supervisor_stop_reason(supervisor):
    birth = _process_birth(supervisor['pid'])
    if birth is None:
        return 'PREFIT_SUPERVISOR_EXITED_OR_UNVERIFIABLE'
    if birth != supervisor['create_time']:
        return 'PREFIT_SUPERVISOR_PID_REUSED'
    return None


def _stop_reason(folder, launch):
    return owner_stop_reason(folder, launch['owner']) or supervisor_stop_reason(launch['supervisor'])


def freeze_launch(study_id, preparation_plan, data_root, *, expected_owner_pid,
                  job_ids=None, max_jobs_per_worker=None, minimum_available_memory_bytes=8 * 1024**3):
    if os.name != 'nt':
        raise ValueError('PREFIT_EXCLUSIVE_DIRECTORY_PUBLICATION_REQUIRES_WINDOWS')
    if max_jobs_per_worker is not None and (type(max_jobs_per_worker) is not int or max_jobs_per_worker < 1):
        raise ValueError('PREFIT_JOB_BOUND_MUST_BE_POSITIVE')
    if type(minimum_available_memory_bytes) is not int or minimum_available_memory_bytes < 1024**3:
        raise ValueError('PREFIT_MEMORY_RESERVE_MUST_BE_AT_LEAST_ONE_GIB')
    folder = campaign._folder(study_id)
    frozen, plan = _context(folder, preparation_plan, data_root)
    lock = _safe(folder / 'runner.lock', folder)
    owner = dict(pid=expected_owner_pid, lock_mtime_ns=lock.stat().st_mtime_ns,
                 create_time=_process_birth(expected_owner_pid))
    reason = owner_stop_reason(folder, owner)
    if reason:
        raise ValueError('PREFIT_REQUIRES_ACTIVE_BOUND_COORDINATOR:' + reason)
    birth = _process_birth(os.getpid())
    if birth is None:
        raise ValueError('PREFIT_SUPERVISOR_IDENTITY_UNVERIFIABLE')
    eligible = [job['job_id'] for job in reversed(frozen['jobs']) if job['spec']['role'] != 'BASELINE']
    if job_ids is not None:
        if not job_ids or len(set(job_ids)) != len(job_ids) or set(job_ids) - set(eligible):
            raise ValueError('PREFIT_EXPLICIT_JOBS_MUST_BE_UNIQUE_FROZEN_NON_BASELINES')
        eligible = list(job_ids)
    batch = folder / 'prefit-staging' / ('batch-' + secrets.token_hex(8))
    batch.mkdir(parents=True, exist_ok=False)
    launch = dict(schema_version=VERSION, study_id=study_id, campaign_folder=str(folder),
                  preparation_plan=str(Path(preparation_plan).absolute()), data_root=str(Path(data_root).absolute()),
                  matrix_sha256=frozen['matrix_sha256'], preparation_plan_sha256=plan['plan_sha256'],
                  owner=owner, supervisor=dict(pid=os.getpid(), create_time=birth),
                  workers=WORKERS, job_ids=eligible, max_jobs_per_worker=max_jobs_per_worker,
                  minimum_available_memory_bytes=minimum_available_memory_bytes,
                  scheduling='REVERSE_FROZEN_MATRIX_METADATA_ONLY' if job_ids is None else 'EXPLICIT_FROZEN_IDS_BEFORE_FIT_NO_METRIC_PRIORITY',
                  inference_threads_expected=6, numerical_settings_changed=False,
                  test_access_allowed=False, coordinator_is_only_index_selector_test_publisher=True,
                  prefit_source_sha256=_hash(__file__), created_at=_now())
    launch['launch_sha256'] = data.digest(launch)
    _write(batch / 'launch.json', launch)
    return batch / 'launch.json', launch


def worker_loop(launch_path, worker_index):
    """Finite static shard. Owner changes/stop requests end after the current job."""
    launch_path = Path(launch_path).absolute()
    campaign._safe(launch_path)
    launch = _read(launch_path)
    if (launch.get('launch_sha256') != data.digest({k: v for k, v in launch.items() if k != 'launch_sha256'})
            or launch.get('prefit_source_sha256') != _hash(__file__)
            or launch.get('workers') != WORKERS or worker_index not in range(WORKERS)):
        raise ValueError('PREFIT_LAUNCH_BINDING_CHANGED')
    folder = campaign._folder(launch['study_id'])
    if Path(launch['campaign_folder']) != folder or not launch_path.resolve().is_relative_to((folder / 'prefit-staging').resolve()):
        raise ValueError('PREFIT_LAUNCH_PATH_ESCAPE')
    import torch
    if torch.get_num_threads() != launch['inference_threads_expected']:
        raise ValueError('PREFIT_INFERENCE_THREAD_ENVIRONMENT_MISMATCH_NO_AUTOMATIC_CHANGE')
    state_path = launch_path.parent / ('worker-' + str(worker_index) + '.json')
    state = dict(schema_version=VERSION, worker_index=worker_index, pid=os.getpid(), status='RUNNING',
                 owner=launch['owner'], launch_sha256=launch['launch_sha256'], published=0, retained=0,
                 skipped=0, failed=0, completed_jobs=0, test_opened=False, started_at=_now(),
                 torch_inference_threads=torch.get_num_threads(), train_threads='ORIGINAL_KERNEL_FIXED_ONE',
                 thread_environment={k: os.environ.get(k) for k in ('OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'OPENBLAS_NUM_THREADS')},
                 resource=resource_snapshot(), maximum_observed_rss_bytes=0)
    _write(state_path, state)
    jobs_for_worker = launch['job_ids'][worker_index::WORKERS]
    for job_id in jobs_for_worker:
        reason = _stop_reason(folder, launch)
        if reason:
            state['stop_reason'] = reason
            break
        if launch['max_jobs_per_worker'] is not None and state['completed_jobs'] >= launch['max_jobs_per_worker']:
            state['stop_reason'] = 'EXPLICIT_PER_WORKER_JOB_BOUND'
            break
        if (folder / 'jobs' / job_id).exists():
            state['skipped'] += 1
            continue
        while True:
            resources = resource_snapshot()
            reason = _stop_reason(folder, launch)
            if reason:
                state['stop_reason'] = reason
                break
            if resources['available_memory_bytes'] is None:
                state['stop_reason'] = 'RESOURCE_TELEMETRY_UNAVAILABLE'
                break
            if resources['available_memory_bytes'] >= launch['minimum_available_memory_bytes']:
                break
            state.update(status='WAITING_MEMORY', resource=resources, updated_at=_now())
            _write(state_path, state)
            time.sleep(1.)
        if state.get('stop_reason'):
            break
        try:
            frozen, plan = _context(folder, launch['preparation_plan'], launch['data_root'], launch['matrix_sha256'])
            job = next(j for j in frozen['jobs'] if j['job_id'] == job_id)
            experiment = next(e for e in frozen['experiments'] if e['experiment_key'] == job['experiment_key'])
            source_context = {s: frozen['training_readiness'][s] for s in job['stations']}
            if data.digest(source_context) != job['config']['source_snapshot_sha256']:
                raise ValueError('PREFIT_SOURCE_SNAPSHOT_CHANGED')

            def verify_context():
                _context(folder, launch['preparation_plan'], launch['data_root'], launch['matrix_sha256'])
                runner._verify_source_context(launch['data_root'], source_context)

            verify_context()
            design = runner._build(plan, job['stations'], launch['data_root'], experiment, ('TRAIN', 'VALIDATION'))
            if design['splits']['TEST'] or set(design['metadata']['included_splits']) != {'TRAIN', 'VALIDATION'}:
                raise ValueError('PREFIT_TEST_PACKET_FORBIDDEN')
            train, validation = runner._subset(design, 'TRAIN'), runner._subset(design, 'VALIDATION')
            for key in ('harmonic_times', 'harmonic_values', 'harmonic_station_ids'):
                train[key] = design[key]
            state.update(status='FITTING_PRIVATE_TRAIN_VALIDATION', current_job=job_id,
                         resource=resource_snapshot(), updated_at=_now())
            _write(state_path, state)

            def progress(event):
                resources = resource_snapshot()
                state.update(training=event, resource=resources, updated_at=_now())
                state['maximum_observed_rss_bytes'] = max(state['maximum_observed_rss_bytes'], resources['process_rss_bytes'] or 0)
                state['owner_stop_observed_after_current_job'] = _stop_reason(folder, launch)
                _write(state_path, state)

            binding = dict(matrix_sha256=launch['matrix_sha256'], job_sha256=data.digest(job), job_id=job_id,
                           source_snapshot_sha256=job['config']['source_snapshot_sha256'],
                           preparation_plan_sha256=plan['plan_sha256'], owner=launch['owner'],
                           launch_sha256=launch['launch_sha256'], worker_index=worker_index)
            staging = launch_path.parent / ('worker-' + str(worker_index)) / ('attempt-' + secrets.token_hex(6))
            result = prepare_and_publish(job, train, validation, staging_root=staging,
                                         canonical_jobs=folder / 'jobs', binding=binding,
                                         verify_context=verify_context, callback=progress,
                                         publication_allowed=lambda: _stop_reason(folder, launch) is None)
            state['completed_jobs'] += 1
            state['published' if result['status'] == 'PUBLISHED' else 'retained' if result['status'].startswith('RETAINED') else 'skipped'] += 1
            state['last_result'] = result
            del design, train, validation
        except Exception as error:
            state['failed'] += 1
            state['completed_jobs'] += 1
            state['last_result'] = dict(status='FAILED_PRIVATE_STAGE_ONLY', job_id=job_id,
                                        error_type=type(error).__name__, test_opened=False)
            _write(launch_path.parent / ('worker-' + str(worker_index) + '-failure-' + job_id + '.json'),
                   dict(error_type=type(error).__name__, private_message=str(error)[:800], job_id=job_id,
                        source_or_model_values_published=False, test_opened=False))
            # A stale numerical/source binding is not a recoverable candidate failure.
            if isinstance(error, ValueError) and any(word in str(error) for word in ('CHANGED', 'DRIFT', 'FORBIDDEN', 'BINDING')):
                state['stop_reason'] = 'FROZEN_CONTEXT_INVALID'
        state.update(status='BETWEEN_JOBS', resource=resource_snapshot(), updated_at=_now())
        _write(state_path, state)
        if state.get('stop_reason'):
            break
    state.setdefault('stop_reason', 'FROZEN_SHARD_EXHAUSTED')
    state.update(status='STOPPED', finished_at=_now(), resource=resource_snapshot())
    _write(state_path, state)
    return state
