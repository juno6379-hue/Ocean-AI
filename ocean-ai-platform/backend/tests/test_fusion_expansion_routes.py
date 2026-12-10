"""Synthetic route fixtures verify real guards and public projection, not model scores."""
import sys
import types

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import routes_prediction_lab as routes
from app.services import prediction_lab as lab
from app.services import fusion_expansion_workspace as workspace


ID = 'fusion-' + 'a' * 24
EXPANSION = 'fexp-' + 'b' * 24
SHA = 'c' * 64
PAIR = 'd' * 64


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(lab, 'ROOT', tmp_path / 'sessions')
    monkeypatch.setattr(routes.settings, 'PREDICTION_LAB_ENABLED', True)
    monkeypatch.setattr(routes.settings, 'ENVIRONMENT', 'test')
    monkeypatch.setattr(routes.settings, 'CORS_ORIGINS', 'http://127.0.0.1:5174')
    calls = []
    catalog = types.ModuleType('app.services.fusion_expansion_catalog')
    catalog.public_catalog = lambda **kwargs: {'schema_version': 'fusion-expansion-catalog-2', 'items': [], 'channels': []}
    engine = types.ModuleType('app.services.fusion_expansion_benchmark')
    engine.list_expansions = lambda **kwargs: {'expansions': []}
    engine.get_expansion = lambda value, **kwargs: {'expansion_id': value, 'cases': []}
    engine.get_campaign = lambda value, **kwargs: {'campaign_id': value, 'stage': 'CLASSICAL'}
    def pending(*args, **kwargs):
        raise lab.LabError('RELIABILITY_NOT_READY', 409)
    engine.get_reliability = pending
    def compare(value, **kwargs):
        calls.append((value, kwargs))
        if kwargs['stage'] != 'CLASSICAL': raise lab.LabError('FUSION_STAGE_MISMATCH', 409)
        if kwargs['expected_pair_population_sha256'] != PAIR: raise lab.LabError('FUSION_PAIR_POPULATION_STALE', 409)
        return {'campaign_id': value, 'stage': kwargs['stage'], 'pair_population_sha256': PAIR}
    engine.compare = compare
    monkeypatch.setitem(sys.modules, catalog.__name__, catalog)
    monkeypatch.setitem(sys.modules, engine.__name__, engine)
    app = FastAPI(); app.include_router(routes.router)
    with TestClient(app) as c:
        session = c.post('/api/prediction-lab/sessions', json={}).json()
        yield c, session, calls, engine


def body():
    return dict(expected_report_sha256=SHA, expected_pair_population_sha256=PAIR,
                stage='CLASSICAL', model_ids=['fm-fixture'], node_index=0,
                horizon_hours=6, split='TEST', limit=50, offset=0)


def path(session):
    return f"/api/prediction-lab/sessions/{session['lab_id']}/fusion-expansion/{ID}/compare"


def headers(session):
    return {'X-Prediction-Lab-Token': session['lab_token']}


@pytest.mark.parametrize('suffix', [
    '/context', '/expansions', '/expansions/' + EXPANSION, '/campaigns/' + ID,
])
def test_read_endpoints_are_no_store_and_do_not_fit_or_open_sessions(client, suffix):
    c, session, calls, _ = client
    result = c.get('/api/prediction-lab/fusion-expansion' + suffix)
    assert result.status_code == 200 and result.headers['cache-control'] == 'no-store'
    assert result.json()['markers'] == lab.markers() and not calls
    assert c.get('/api/prediction-lab/fusion-expansion' + suffix + '?token=forbidden').status_code == 422
    assert c.get('/api/prediction-lab/fusion-expansion' + suffix, headers={'Authorization': 'Bearer fixture'}).status_code == 401


def test_authentication_and_fixed_stage_population_cas_are_both_required(client):
    c, session, calls, _ = client
    assert c.post(path(session), json=body()).status_code == 401
    response = c.post(path(session), json=body(), headers=headers(session))
    assert response.status_code == 200 and calls[-1][1]['expected_pair_population_sha256'] == PAIR
    for update in [{'expected_pair_population_sha256': 'e' * 64}, {'stage': 'DEEP'}]:
        assert c.post(path(session), json={**body(), **update}, headers=headers(session)).status_code == 409
    other = c.post('/api/prediction-lab/sessions', json={}).json()
    assert c.post(path(session), json=body(), headers=headers(other)).status_code == 401


@pytest.mark.parametrize('changes', [
    {'expected_pair_population_sha256': None}, {'expected_pair_population_sha256': 'bad'},
    {'stage': 'classical'}, {'stage': None}, {'node_index': True}, {'horizon_hours': 1.0},
    {'limit': 2001}, {'offset': -1}, {'model_ids': []}, {'extra': 'not allowed'},
])
def test_invalid_scope_never_reaches_the_benchmark(client, changes):
    c, session, calls, _ = client
    assert c.post(path(session), json={**body(), **changes}, headers=headers(session)).status_code == 422
    assert not calls


def test_pending_reliability_is_an_error_not_zero_confidence(client):
    c, _, _, _ = client
    result = c.get(f'/api/prediction-lab/fusion-expansion/campaigns/{ID}/reliability')
    assert result.status_code == 409 and result.json()['detail']['code'] == 'FUSION_TEST_NOT_READY'


@pytest.mark.parametrize('secret', [
    {'nested': {'lab_token': 'fixture'}}, {'array': [{'token_sha256': 'f' * 64}]},
    {'path': 'D:/private/weights.zip'}, {'path': r'\\server\private\model'},
    {'rmse': float('nan')}, {'rmse': float('inf')},
])
def test_public_projection_refuses_private_paths_and_credentials(client, secret):
    c, _, _, engine = client
    engine.get_campaign = lambda *args, **kwargs: secret
    result = c.get(f'/api/prediction-lab/fusion-expansion/campaigns/{ID}')
    assert result.status_code == 409 and 'fixture' not in result.text


def test_context_and_cas_remain_opt_in_loopback_and_reject_operational_identity(client, monkeypatch):
    c, session, calls, _ = client
    for h in [{'Cookie': 'operator=fixture'}, {'Authorization': 'Bearer fixture'}, {'Origin': 'https://external.invalid'}]:
        expected = 403 if 'Origin' in h else 401
        assert c.post(path(session), json=body(), headers={**headers(session), **h}).status_code == expected
    assert c.post(path(session) + '?run=true', json=body(), headers=headers(session)).status_code == 422
    monkeypatch.setattr(routes.settings, 'ENVIRONMENT', 'production')
    assert c.get('/api/prediction-lab/fusion-expansion/context').status_code == 404
    assert not calls


def test_bad_identifiers_do_not_resolve_or_read_files():
    with pytest.raises(lab.LabError) as e:
        workspace.get_expansion('../outside')
    assert e.value.status == 404


def test_case_subset_query_is_bounded_unique_and_forwarded_without_other_parameters(client):
    c, _, _, engine = client
    seen = []
    engine.get_expansion = lambda value, **kwargs: (seen.append(kwargs) or {'expansion_id': value, 'cases': []})
    prefix = '/api/prediction-lab/fusion-expansion/expansions/' + EXPANSION
    first, second = 'fcase-' + '1' * 24, 'fcase-' + '2' * 24
    assert c.get(prefix, params={'case_ids': first + ',' + second}).status_code == 200
    assert seen[-1]['case_ids'] == [first, second]
    for query in [f'case_ids={first},{first}', 'case_ids=../outside', 'case_ids=',
                  f'case_ids={first}&case_ids={second}', f'case_ids={first}&token=forbidden',
                  'case_ids=' + ','.join('fcase-' + f'{i:024x}' for i in range(51))]:
        assert c.get(prefix + '?' + query).status_code == 422
    assert len(seen) == 1


def test_data_domain_errors_are_normalized_without_disclosing_private_paths(client):
    c, _, _, engine = client
    class DataError(Exception):
        code = 'SOURCE_NOT_READY'
        status_code = 409
    def fail(*args, **kwargs):
        raise DataError('D:/private/source.parquet')
    engine.get_campaign = fail
    result = c.get('/api/prediction-lab/fusion-expansion/campaigns/' + ID)
    assert result.status_code == 409 and result.json()['detail']['code'] == 'SOURCE_NOT_READY'
    assert 'private' not in result.text


def test_exactly_fifty_case_ids_fit_the_real_page_query(client):
    c, _, _, engine = client
    received = []
    engine.get_expansion = lambda value, **kwargs: (received.append(kwargs['case_ids']) or {'expansion_id':value,'cases':[]})
    cases = ['fcase-' + f'{i:024x}' for i in range(50)]
    joined = ','.join(cases)
    assert len(joined)==1549
    response = c.get('/api/prediction-lab/fusion-expansion/expansions/'+EXPANSION, params={'case_ids':joined})
    assert response.status_code==200 and received==[cases]
