"""Session-resource lifecycle tests use isolated files and no training or DB."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json

import pytest
from pydantic import ValidationError

from app.core.config import Settings, settings
from app.services import prediction_lab as lab
from app.services import prediction_lab_lifecycle as lifecycle


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(lab, 'ROOT', tmp_path / 'sessions')
    monkeypatch.delenv('PREDICTION_LAB_MAX_ACTIVE_SESSIONS', raising=False)
    monkeypatch.setattr(settings, 'PREDICTION_LAB_MAX_ACTIVE_SESSIONS', 64)
    return lab.ROOT


def unchanged(path, before):
    if path.read_bytes() != before:
        pytest.fail('SESSION_OR_ARTIFACT_BYTES_CHANGED')


def test_default_64_is_bounded_and_preserves_existing_32(isolated):
    old = [lab.create_session() for _ in range(32)]
    before = {r['lab_id']: lab._path(r['lab_id'], 'session.json').read_bytes() for r in old}
    more = [lab.create_session() for _ in range(32)]
    with pytest.raises(lab.LabError, match='LAB_SESSION_LIMIT') as failure:
        lab.create_session()
    assert failure.value.status == 429
    assert len(list(isolated.glob('plab-*/session.json'))) == 64
    for key, binary in before.items():
        unchanged(lab._path(key, 'session.json'), binary)
    for row in old + more:
        stored = lab._read(lab._path(row['lab_id'], 'session.json'))
        duration = datetime.fromisoformat(stored['expires_at']) - datetime.fromisoformat(stored['created_at'])
        assert 86399 < duration.total_seconds() < 86401


@pytest.mark.parametrize('value', ['0', '129', '-1', '1.0', 'unbounded', ''])
def test_invalid_runtime_limit_fails_closed(isolated, monkeypatch, value):
    monkeypatch.setenv('PREDICTION_LAB_MAX_ACTIVE_SESSIONS', value)
    with pytest.raises(lab.LabError, match='LAB_SESSION_LIMIT_CONFIG_INVALID'):
        lab.create_session()
    assert not isolated.exists()


def test_setting_upper_bound_rejects_129():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, PREDICTION_LAB_MAX_ACTIVE_SESSIONS=129)


def test_explicit_limit_and_concurrent_creation_remain_bounded(isolated, monkeypatch):
    monkeypatch.setenv('PREDICTION_LAB_MAX_ACTIVE_SESSIONS', '2')
    def create(_):
        try:
            lab.create_session()
            return 'CREATED'
        except lab.LabError as error:
            return error.code
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(create, range(8)))
    assert results.count('CREATED') == 2
    assert results.count('LAB_SESSION_LIMIT') == 6
    assert len(list(isolated.glob('plab-*/session.json'))) == 2


def test_authenticated_empty_close_preserves_record_and_reclaims_slot(isolated, monkeypatch):
    monkeypatch.setenv('PREDICTION_LAB_MAX_ACTIVE_SESSIONS', '1')
    session = lab.create_session()
    path = lab._path(session['lab_id'], 'session.json')
    original = lab._read(path)
    result = lifecycle.close_empty_session(session['lab_id'], session['lab_token'], 1)
    assert result['status'] == 'CLOSED' and result['session_revision'] == 2
    assert result['session_preserved'] is True and result['artifacts_deleted'] == 0
    assert result['markers'] == lab.markers()
    assert 'token' not in json.dumps(result).lower()
    after = lab._read(path)
    assert after['created_at'] == original['created_at']
    assert after['previous_expires_at'] == original['expires_at']
    assert after['expires_at'] == after['closed_at']
    assert after['runs'] == [] and after['requests'] == {}
    if after['token_sha256'] != original['token_sha256']:
        pytest.fail('STORED_CAPABILITY_CHANGED')
    with pytest.raises(lab.LabError, match='LAB_SESSION_EXPIRED'):
        lab._session(session['lab_id'], session['lab_token'])
    lab.create_session()
    assert path.exists() and len(list(isolated.glob('plab-*/session.json'))) == 2


def test_wrong_capability_and_operational_identity_cannot_close(isolated):
    first, second = lab.create_session(), lab.create_session()
    path = lab._path(first['lab_id'], 'session.json'); before = path.read_bytes()
    for credential in [second['lab_token'], 'Bearer operational-identity', None]:
        with pytest.raises(lab.LabError) as failure:
            lifecycle.close_empty_session(first['lab_id'], credential, 1)
        assert failure.value.status == 401
        unchanged(path, before)


def test_cas_mismatch_never_changes_session(isolated):
    session = lab.create_session(); path = lab._path(session['lab_id'], 'session.json'); before = path.read_bytes()
    with pytest.raises(lab.LabError, match='LAB_SELECTION_STALE'):
        lifecycle.close_empty_session(session['lab_id'], session['lab_token'], 2)
    unchanged(path, before)
    for revision in [True, 0, -1, '1']:
        with pytest.raises(lab.LabError, match='SESSION_REVISION_REQUIRED'):
            lifecycle.close_empty_session(session['lab_id'], session['lab_token'], revision)
        unchanged(path, before)


@pytest.mark.parametrize('activity', ['RUN', 'REQUEST', 'DEPLOYMENT', 'UNKNOWN_FILE'])
def test_any_run_request_deployment_or_unknown_artifact_forbids_close(isolated, activity):
    session = lab.create_session(); directory = lab._path(session['lab_id']); path = directory / 'session.json'
    record = lab._read(path)
    if activity == 'RUN':
        record.update(runs=['run-' + '1' * 32], revision=2)
        lab._save(path, record)
    elif activity == 'REQUEST':
        record['requests'] = {'synthetic-request': {'run_id': 'run-' + '1' * 32}}
        lab._save(path, record)
    else:
        artifact = directory / ('deployment.json' if activity == 'DEPLOYMENT' else 'unknown.pending')
        artifact.write_bytes(b'SYNTHETIC_TEST_ONLY_RETAIN_THIS_FILE')
    before = {p: p.read_bytes() for p in directory.iterdir()}
    with pytest.raises(lab.LabError, match='LAB_SESSION_NOT_EMPTY|LAB_SESSION_HAS_ARTIFACTS'):
        lifecycle.close_empty_session(session['lab_id'], session['lab_token'], record['revision'])
    for file, binary in before.items():
        unchanged(file, binary)


def test_closed_or_expired_capability_does_not_reopen(isolated):
    session = lab.create_session()
    lifecycle.close_empty_session(session['lab_id'], session['lab_token'], 1)
    path = lab._path(session['lab_id'], 'session.json'); before = path.read_bytes()
    with pytest.raises(lab.LabError, match='LAB_SESSION_EXPIRED'):
        lifecycle.close_empty_session(session['lab_id'], session['lab_token'], 2)
    unchanged(path, before)


def test_two_concurrent_closes_have_only_one_success(isolated):
    session = lab.create_session()
    def close(_):
        try:
            lifecycle.close_empty_session(session['lab_id'], session['lab_token'], 1)
            return 'CLOSED'
        except lab.LabError as error:
            return error.code
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(close, range(2)))
    assert results.count('CLOSED') == 1
    assert results.count('LAB_SESSION_EXPIRED') == 1
    assert lab._read(lab._path(session['lab_id'], 'session.json'))['revision'] == 2


@pytest.fixture
def api(isolated, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api import routes_prediction_lab as routes
    monkeypatch.setattr(routes.settings, 'PREDICTION_LAB_ENABLED', True)
    monkeypatch.setattr(routes.settings, 'ENVIRONMENT', 'test')
    monkeypatch.setattr(routes.settings, 'CORS_ORIGINS', 'http://127.0.0.1:5174')
    app = FastAPI(); app.include_router(routes.router)
    with TestClient(app) as client:
        session = client.post('/api/prediction-lab/sessions', json={}).json()
        yield client, app, session


def close_request(client, session, *, body=None, headers=None, suffix=''):
    return client.post('/api/prediction-lab/sessions/' + session['lab_id'] + '/close' + suffix,
                       json=body if body is not None else {'expected_session_revision': 1},
                       headers=headers if headers is not None else {'X-Prediction-Lab-Token': session['lab_token']})


def test_real_router_authenticated_close_and_headers(api):
    client, _, session = api
    response = close_request(client, session)
    assert response.status_code == 200 and response.json()['status'] == 'CLOSED'
    assert response.headers['cache-control'] == 'no-store'
    assert response.headers['referrer-policy'] == 'no-referrer'
    assert response.json()['markers'] == lab.markers()
    assert 'token' not in response.text.lower()
    assert close_request(client, session).status_code == 401


@pytest.mark.parametrize('body', [
    {}, {'expected_session_revision': True}, {'expected_session_revision': '1'},
    {'expected_session_revision': 1.0}, {'expected_session_revision': 0},
    {'expected_session_revision': -1}, {'expected_session_revision': 1, 'extra': 'forbidden'},
])
def test_real_router_rejects_invalid_revision_and_extra_fields_without_mutation(api, body):
    client, _, session = api; path = lab._path(session['lab_id'], 'session.json'); before = path.read_bytes()
    assert close_request(client, session, body=body).status_code == 422
    unchanged(path, before)


def test_real_router_missing_duplicate_cross_cap_and_stale_cas(api):
    client, _, session = api; path = lab._path(session['lab_id'], 'session.json'); before = path.read_bytes()
    assert close_request(client, session, headers={}).status_code == 401
    duplicate = [('X-Prediction-Lab-Token', session['lab_token'])] * 2
    assert close_request(client, session, headers=duplicate).status_code == 401
    other = client.post('/api/prediction-lab/sessions', json={}).json()
    assert close_request(client, session, headers={'X-Prediction-Lab-Token': other['lab_token']}).status_code == 401
    assert close_request(client, session, body={'expected_session_revision': 2}).status_code == 409
    unchanged(path, before)


@pytest.mark.parametrize('extra_headers,query,status', [
    ({'Authorization': 'Bearer isolated-operational-fixture'}, '', 401),
    ({'Cookie': 'operator=isolated-fixture'}, '', 401),
    ({}, '?token=forbidden', 422),
    ({}, '?other=forbidden', 422),
    ({'Origin': 'https://external.example'}, '', 403),
])
def test_real_router_keeps_operator_origin_and_query_boundaries(api, extra_headers, query, status):
    client, _, session = api; path = lab._path(session['lab_id'], 'session.json'); before = path.read_bytes()
    headers = {'X-Prediction-Lab-Token': session['lab_token'], **extra_headers}
    assert close_request(client, session, headers=headers, suffix=query).status_code == status
    unchanged(path, before)


def test_real_router_is_still_opt_in_development_and_loopback_only(api, monkeypatch):
    from fastapi.testclient import TestClient
    client, app, session = api; path = lab._path(session['lab_id'], 'session.json'); before = path.read_bytes()
    monkeypatch.setattr(settings, 'PREDICTION_LAB_ENABLED', False)
    assert close_request(client, session).status_code == 404
    monkeypatch.setattr(settings, 'PREDICTION_LAB_ENABLED', True)
    monkeypatch.setattr(settings, 'ENVIRONMENT', 'production')
    assert close_request(client, session).status_code == 404
    monkeypatch.setattr(settings, 'ENVIRONMENT', 'test')
    with TestClient(app, client=('198.51.100.8', 4000)) as remote:
        assert close_request(remote, session).status_code == 404
    unchanged(path, before)


def test_limit_upper_boundary_can_be_selected_without_unbounded_values(isolated, monkeypatch):
    monkeypatch.setenv('PREDICTION_LAB_MAX_ACTIVE_SESSIONS', '128')
    assert lifecycle.active_session_limit() == 128
