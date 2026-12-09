"""Isolated synthetic TRAIN/VAL fixtures for publication and job boundaries."""
from datetime import datetime, timedelta
from pathlib import Path
import copy
import json
import os

import numpy as np
import pytest

from app.ml.long_term_forecasters import candidate_specs
from app.services import long_term_forecast_prefit as prefit
from app.services import long_term_forecast_runner as runner
from app.services.long_term_forecast_training import run_candidate_job


def fixture_job():
    spec = next(s for s in candidate_specs() if s['candidate_id'] == 'Ridge-a1')
    job = dict(schema_version='long-term-model-job-1', job_id='fit-isolated-prefit-fixture',
               experiment_key='ISOLATED_SYNTHETIC_NO_OPERATIONAL_AUTHORITY', stations=['FIXTURE'], spec=spec,
               config=dict(training_profile='LONG_TERM_STUDY_V1', source='ISOLATED_SYNTHETIC_TEST_FIXTURE',
                   forecast_mode='DIRECT', observation_dimensions=1, lookback_steps=6,
                   source_snapshot_sha256='1' * 64, target_variable_indices=[0],
                   horizons_minutes=[10080, 20160, 43200], cadence_seconds=3600,
                   input_spacing_seconds=3600, epochs=300,
                   split_boundaries=dict(start='2003-01-01', train_end='2016-01-01', validation_end='2017-01-01')))

    def packet(start, rows, offset):
        origin = [datetime.fromisoformat(start) + timedelta(days=i) for i in range(rows)]
        x = np.sin(np.arange(rows * 6).reshape(rows, 6) / 11) + offset
        y = x[:, -1:] * np.asarray([[.7, .8, .9]]) + np.asarray([[1, 2, 3]])
        return dict(x=x, y=y, origin_times=np.asarray([d.isoformat(sep=' ') for d in origin]),
                    target_times=np.asarray([[(d + timedelta(days=h)).isoformat(sep=' ') for h in (7, 14, 30)] for d in origin]),
                    station_ids=np.repeat('FIXTURE', rows), pair_ids=np.asarray(['fixture-' + start + '-' + str(i) for i in range(rows)]),
                    seasonal_baseline=np.repeat(x[:, -1:], 3, axis=1))
    train, val = packet('2005-01-01', 40, 0.), packet('2016-05-01', 12, .1)
    binding = dict(job_id=job['job_id'], job_sha256=prefit.data.digest(job),
                   source_snapshot_sha256=job['config']['source_snapshot_sha256'],
                   matrix_sha256='2' * 64, preparation_plan_sha256='3' * 64)
    return job, train, val, binding


windows = pytest.mark.skipif(os.name != 'nt', reason='Exclusive directory publication is explicitly Windows-only')


@windows
def test_real_fit_relocated_replayed_published_and_adopted_by_main(tmp_path):
    job, train, val, binding = fixture_job()
    canonical = tmp_path / 'jobs'
    proof = prefit.prepare_and_publish(job, train, val, staging_root=tmp_path / 'staging',
                                      canonical_jobs=canonical, binding=binding, verify_context=lambda: None)
    assert proof['status'] == 'PUBLISHED'
    folder = canonical / job['job_id']
    status, arrays = runner._verify_committed_fit(folder, job)
    assert status['artifact']['sha256'] == proof['artifact_sha256']
    assert status['validation_axes']['sha256'] == proof['validation_axes_sha256']
    assert Path(status['artifact']['path']).parent == folder
    assert np.array_equal(arrays['actual'], val['y'])
    resumed = run_candidate_job(job, train, val, canonical)
    assert resumed['resumed_verified'] is True
    assert not status['test_opened']
    assert not list(folder.glob('*test*')) and not list(tmp_path.rglob('selector.json'))
    assert not (tmp_path / 'staging' / 'fit' / job['job_id']).exists()


@windows
def test_existing_coordinator_directory_is_never_written(tmp_path):
    job, train, val, binding = fixture_job()
    folder = tmp_path / 'jobs' / job['job_id']
    folder.mkdir(parents=True)
    (folder / 'owner').write_bytes(b'authoritative-unfinished-job')
    before = list(folder.iterdir())
    result = prefit.prepare_and_publish(job, train, val, staging_root=tmp_path / 'staging',
                                       canonical_jobs=folder.parent, binding=binding,
                                       verify_context=lambda: pytest.fail('existing job must be skipped before fitting'))
    assert result['status'] == 'SKIPPED_CANONICAL_OWNED'
    assert list(folder.iterdir()) == before
    assert (folder / 'owner').read_bytes() == b'authoritative-unfinished-job'


@windows
def test_coordinator_creation_during_fit_retains_valid_staged_copy(tmp_path):
    job, train, val, binding = fixture_job()
    canonical = tmp_path / 'jobs' / job['job_id']
    calls = []

    def context():
        calls.append(1)
        if len(calls) == 2:
            canonical.mkdir()
            (canonical / 'owner').write_bytes(b'coordinator-won-race')

    result = prefit.prepare_and_publish(job, train, val, staging_root=tmp_path / 'staging',
                                       canonical_jobs=canonical.parent, binding=binding, verify_context=context)
    assert result['status'] == 'RETAINED_STAGED_CANONICAL_OWNED'
    assert [p.name for p in canonical.iterdir()] == ['owner']
    assert (canonical / 'owner').read_bytes() == b'coordinator-won-race'
    retained_parent = tmp_path / 'staging' / 'relocation-verified'
    assert run_candidate_job(job, train, val, retained_parent)['resumed_verified']


@windows
def test_owner_stop_finishes_private_job_without_canonical_commit(tmp_path):
    job, train, val, binding = fixture_job()
    result = prefit.prepare_and_publish(job, train, val, staging_root=tmp_path / 'staging',
                                       canonical_jobs=tmp_path / 'jobs', binding=binding,
                                       verify_context=lambda: None, publication_allowed=lambda: False)
    assert result['status'] == 'RETAINED_STAGED_OWNER_STOPPED'
    assert not (tmp_path / 'jobs' / job['job_id']).exists()
    assert run_candidate_job(job, train, val, tmp_path / 'staging' / 'relocation-verified')['resumed_verified']


def test_stale_job_binding_and_test_packet_are_rejected_before_fit(tmp_path):
    job, train, val, binding = fixture_job()
    changed = copy.deepcopy(job)
    changed['config']['source_snapshot_sha256'] = '4' * 64
    with pytest.raises(ValueError, match='FROZEN_JOB_BINDING'):
        prefit.prepare_and_publish(changed, train, val, staging_root=tmp_path / 'staging',
                                   canonical_jobs=tmp_path / 'jobs', binding=binding, verify_context=lambda: None)
    with pytest.raises(ValueError, match='TRAIN_VALIDATION_PACKETS_ONLY'):
        prefit.prepare_and_publish(job, {**train, 'test_metrics': {}}, val, staging_root=tmp_path / 'staging',
                                   canonical_jobs=tmp_path / 'jobs', binding=binding, verify_context=lambda: None)
    assert not (tmp_path / 'jobs').exists()


@windows
def test_source_change_after_fit_prevents_any_publication(tmp_path):
    job, train, val, binding = fixture_job()
    calls = []

    def context():
        calls.append(1)
        if len(calls) == 2:
            raise ValueError('FROZEN_SOURCE_CHANGED')

    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        prefit.prepare_and_publish(job, train, val, staging_root=tmp_path / 'staging',
                                   canonical_jobs=tmp_path / 'jobs', binding=binding, verify_context=context)
    assert not (tmp_path / 'jobs' / job['job_id']).exists()


@windows
def test_corrupt_validation_axes_not_published(tmp_path, monkeypatch):
    job, train, val, binding = fixture_job()
    original = runner._write_predictions

    def corrupt(path, packet, prediction):
        descriptor = original(path, packet, prediction)
        Path(path).write_bytes(b'changed-after-hash')
        return descriptor

    monkeypatch.setattr(runner, '_write_predictions', corrupt)
    with pytest.raises(ValueError, match='AXES_HASH_CHANGED'):
        prefit.prepare_and_publish(job, train, val, staging_root=tmp_path / 'staging',
                                   canonical_jobs=tmp_path / 'jobs', binding=binding, verify_context=lambda: None)
    assert not (tmp_path / 'jobs' / job['job_id']).exists()


def test_owner_death_change_and_stop_are_explicit(tmp_path, monkeypatch):
    lock = tmp_path / 'runner.lock'
    lock.write_text(str(os.getpid()))
    owner = dict(pid=os.getpid(), lock_mtime_ns=lock.stat().st_mtime_ns, create_time=100.)
    monkeypatch.setattr(prefit, '_process_birth', lambda pid: 100.)
    monkeypatch.setattr(runner, '_pid_alive', lambda pid: True)
    assert prefit.owner_stop_reason(tmp_path, owner) is None
    (tmp_path / 'runner-control.json').write_text(json.dumps(dict(command='STOP_AFTER_CURRENT_JOB', expected_worker_pid=os.getpid())))
    assert prefit.owner_stop_reason(tmp_path, owner) == 'COORDINATOR_STOP_REQUESTED'
    (tmp_path / 'runner-control.json').unlink()
    monkeypatch.setattr(runner, '_pid_alive', lambda pid: False)
    assert prefit.owner_stop_reason(tmp_path, owner) == 'COORDINATOR_EXITED'
    lock.write_text(str(os.getpid() + 1))
    assert prefit.owner_stop_reason(tmp_path, owner) == 'COORDINATOR_OWNER_CHANGED'
    lock.unlink()
    assert prefit.owner_stop_reason(tmp_path, owner) == 'COORDINATOR_LOCK_REMOVED'


def test_staging_must_not_overlap_canonical_namespace(tmp_path):
    job, train, val, binding = fixture_job()
    with pytest.raises(ValueError, match='STAGING_MUST_BE_SEPARATE'):
        prefit.prepare_and_publish(job, train, val, staging_root=tmp_path / 'jobs' / 'staging',
                                   canonical_jobs=tmp_path / 'jobs', binding=binding, verify_context=lambda: None)


def test_model_paths_cannot_escape_staged_job(tmp_path):
    folder = tmp_path / 'job'
    folder.mkdir()
    outside = tmp_path / 'outside.json'
    outside.write_bytes(b'{}')
    job, _, _, _ = fixture_job()
    with pytest.raises(ValueError, match='PATH_ESCAPE'):
        prefit._artifact_integrity(dict(path=str(outside), sha256=prefit._hash(outside)), folder, job)


def test_supervisor_death_and_pid_reuse_cannot_keep_workers_alive(monkeypatch):
    supervisor = dict(pid=12345, create_time=100.)
    monkeypatch.setattr(prefit, '_process_birth', lambda pid: 100.)
    assert prefit.supervisor_stop_reason(supervisor) is None
    monkeypatch.setattr(prefit, '_process_birth', lambda pid: 101.)
    assert prefit.supervisor_stop_reason(supervisor) == 'PREFIT_SUPERVISOR_PID_REUSED'
    monkeypatch.setattr(prefit, '_process_birth', lambda pid: None)
    assert prefit.supervisor_stop_reason(supervisor) == 'PREFIT_SUPERVISOR_EXITED_OR_UNVERIFIABLE'


def test_stale_coordinator_lock_cannot_authorize_reused_pid(tmp_path, monkeypatch):
    lock = tmp_path / 'runner.lock'
    lock.write_text('12345')
    owner = dict(pid=12345, lock_mtime_ns=lock.stat().st_mtime_ns, create_time=100.)
    monkeypatch.setattr(runner, '_pid_alive', lambda pid: True)
    monkeypatch.setattr(prefit, '_process_birth', lambda pid: 101.)
    assert prefit.owner_stop_reason(tmp_path, owner) == 'COORDINATOR_PID_REUSED'
    monkeypatch.setattr(prefit, '_process_birth', lambda pid: None)
    assert prefit.owner_stop_reason(tmp_path, owner) == 'COORDINATOR_IDENTITY_UNVERIFIABLE'


def test_worker_rejects_launch_outside_campaign_before_reading_json(tmp_path):
    path = tmp_path / 'unrelated.json'
    path.write_bytes(b'not-json-and-must-never-be-parsed')
    with pytest.raises(Exception) as raised:
        prefit.worker_loop(path, 0)
    assert type(raised.value).__name__ != 'JSONDecodeError'
