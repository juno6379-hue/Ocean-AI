"""Metrics GET transport/gates only: no DB, model fitting or real TEST source."""
from urllib.parse import urlencode

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
import pytest

from app.api import routes_prediction_lab as routes
from app.core.security import authorize_api
from app.services import long_term_forecast_metrics as metrics
from app.services import long_term_forecast_study as study


STUDY_ID = 'long-study-' + '0' * 20
URL = '/api/prediction-lab/long-term-studies/' + STUDY_ID + '/metrics'
HASH = 'a' * 64
PARAMS = {'expected_report_sha256': HASH}


@pytest.fixture
def api(monkeypatch, tmp_path):
    monkeypatch.setattr(routes.settings, 'PREDICTION_LAB_ENABLED', True)
    monkeypatch.setattr(routes.settings, 'ENVIRONMENT', 'test')
    monkeypatch.setattr(routes.settings, 'CORS_ORIGINS', 'http://127.0.0.1:5174,http://localhost:5174')
    monkeypatch.setattr(routes.settings, 'API_IDENTITIES', {
        'unit-admin': {'token': 'unit-operational-credential', 'role': 'admin'}})
    monkeypatch.setattr(study, 'ROOT', tmp_path / 'isolated-campaigns')
    monkeypatch.setattr(routes.lab, 'ROOT', tmp_path / 'isolated-capabilities')
    def no_session(*args, **kwargs):
        pytest.fail('The read-only metrics GET must not create or consume a session capability')
    monkeypatch.setattr(routes.lab, 'create_session', no_session)
    monkeypatch.setattr(routes.lab, '_session', no_session)
    app = FastAPI(dependencies=[Depends(authorize_api)])
    app.include_router(routes.router)
    return app


@pytest.fixture
def spy(monkeypatch):
    calls = []
    def result(study_id, **kwargs):
        calls.append((study_id, kwargs))
        return {'schema_version': metrics.VERSION, 'study_id': study_id,
                'query': kwargs, 'rows': [], 'returned_rows': 0, 'unit_test_only': True}
    monkeypatch.setattr(metrics, 'metrics', result)
    return calls


def test_metrics_get_defaults_are_read_only_and_uncacheable(api, spy):
    with TestClient(api) as client:
        response = client.get(URL, params=PARAMS)
    assert response.status_code == 200
    assert response.headers['cache-control'] == 'no-store'
    assert response.headers['referrer-policy'] == 'no-referrer'
    assert spy == [(STUDY_ID, dict(expected_report_sha256=HASH, scope='LOCAL',
        features='UNIVARIATE', lookback_hours=6, target_mode='DIRECT', horizon_days=7,
        station_code=None, period=None, aggregation='STATION', limit=200, offset=0))]
    assert not (routes.lab.ROOT).exists()


def test_all_filter_and_paging_conditions_reach_the_bounded_service_exactly(api, spy):
    query = dict(expected_report_sha256=HASH, scope='POOLED', features='MULTIVARIATE',
        lookback_hours=168, target_mode='HARMONIC_RESIDUAL', horizon_days=30,
        station_code='DT_0001', period='2019-12', aggregation='MICRO', limit=2, offset=3)
    with TestClient(api) as client:
        response = client.get(URL, params=query, headers={'Origin': 'http://127.0.0.1:5174'})
    assert response.status_code == 200 and spy == [(STUDY_ID, query)]
    assert response.json()['query'] == query
    assert response.headers['cache-control'] == 'no-store'


@pytest.mark.parametrize('headers', [
    {'Authorization': 'Bearer unit-operational-credential'},
    {'authorization': 'Bearer unit-operational-credential'},
    {'Cookie': 'operator_session=unit-session'},
    [('Authorization', ''), ('Authorization', 'Bearer unit-operational-credential')],
    [('Cookie', ''), ('Cookie', 'operator_session=unit-session')],
])
def test_operational_identity_is_rejected_even_when_registered_or_duplicated(api, spy, headers):
    with TestClient(api) as client:
        response = client.get(URL, params=PARAMS, headers=headers)
    assert response.status_code == 401
    assert response.json()['detail']['code'] == 'OPERATIONAL_IDENTITY_NOT_ACCEPTED'
    assert response.json()['detail']['operational_writes'] == 0
    assert spy == [] and 'unit-operational-credential' not in response.text


@pytest.mark.parametrize('key', ['token', 'lab_token', 'x-prediction-lab-token',
    'Authorization', 'api_key', 'file', 'path'])
def test_url_credentials_and_unregistered_query_fields_are_rejected(api, spy, key):
    secret = 'prediction-lab-unit-do-not-echo'
    with TestClient(api) as client:
        response = client.get(URL, params={**PARAMS, key: secret})
    assert response.status_code == 422 and response.json()['detail']['code'] == 'LAB_QUERY_NOT_SUPPORTED'
    assert spy == [] and secret not in response.text


@pytest.mark.parametrize(('key', 'value'), [
    ('expected_report_sha256', HASH), ('scope', 'LOCAL'), ('features', 'UNIVARIATE'),
    ('lookback_hours', '6'), ('target_mode', 'DIRECT'), ('horizon_days', '7'),
    ('station_code', 'DT_0001'), ('period', '2019-12'), ('aggregation', 'STATION'),
    ('limit', '2'), ('offset', '0'),
])
def test_duplicate_queries_are_rejected_including_identical_values(api, spy, key, value):
    query = list(PARAMS.items())
    if key != 'expected_report_sha256':
        query.append((key, value))
    query.append((key, value))
    with TestClient(api) as client:
        response = client.get(URL + '?' + urlencode(query))
    assert response.status_code == 422 and response.json()['detail']['code'] == 'LAB_QUERY_NOT_SUPPORTED'
    assert spy == []


@pytest.mark.parametrize('query', [
    {}, {'expected_report_sha256': 'not-a-sha'},
    {**PARAMS, 'scope': 'PRODUCTION'}, {**PARAMS, 'features': 'UNKNOWN'},
    {**PARAMS, 'target_mode': 'FUTURE_METEOROLOGY'},
    {**PARAMS, 'lookback_hours': 5}, {**PARAMS, 'lookback_hours': 169},
    {**PARAMS, 'horizon_days': 6}, {**PARAMS, 'horizon_days': 31},
    {**PARAMS, 'station_code': '../private'}, {**PARAMS, 'period': '2019-13'},
    {**PARAMS, 'aggregation': 'WINNER_FROM_TEST'},
    {**PARAMS, 'limit': 201}, {**PARAMS, 'limit': 0},
    {**PARAMS, 'offset': -1}, {**PARAMS, 'offset': 10_000_001},
])
def test_transport_bounds_fail_before_service_execution(api, spy, query):
    with TestClient(api) as client:
        response = client.get(URL, params=query)
    assert response.status_code == 422 and spy == []


@pytest.mark.parametrize(('environment', 'enabled', 'host'), [
    ('production', True, '127.0.0.1'), ('test', False, '127.0.0.1'),
    ('test', True, '198.51.100.7'),
])
def test_loopback_and_explicit_development_opt_in_are_required(api, spy, monkeypatch, environment, enabled, host):
    monkeypatch.setattr(routes.settings, 'ENVIRONMENT', environment)
    monkeypatch.setattr(routes.settings, 'PREDICTION_LAB_ENABLED', enabled)
    with TestClient(api, client=(host, 43210)) as client:
        response = client.get(URL, params=PARAMS)
    assert response.status_code == 404 and spy == []


def test_external_origin_cannot_read_development_metrics(api, spy):
    with TestClient(api) as client:
        response = client.get(URL, params=PARAMS, headers={'Origin': 'https://external.example'})
    assert response.status_code == 403 and spy == []


@pytest.mark.parametrize('state', [
    {'selection_frozen': False, 'test_evaluated': False},
    {'selection_frozen': True, 'test_evaluated': False},
    {'selection_frozen': False, 'test_evaluated': True},
])
def test_actual_unpublished_test_gate_blocks_before_any_parquet_or_dataset_access(api, monkeypatch, state):
    # A temporary status-only namespace deliberately has no report, selector,
    # Parquet, observations or model. Exercise the real service gate, not a stub.
    folder = study._folder(STUDY_ID)
    study._save(folder / 'status.json', dict(status='RUNNING', **state))
    def forbidden(*args, **kwargs):
        pytest.fail('Closed TEST metrics must not open a dataset or evaluate a query')
    monkeypatch.setattr(metrics, '_verify_files', forbidden)
    import duckdb
    monkeypatch.setattr(duckdb, 'connect', forbidden)
    with TestClient(api) as client:
        response = client.get(URL, params=PARAMS)
    assert response.status_code == 409
    body = response.json()['detail']
    assert body['code'] == 'LONG_STUDY_METRICS_TEST_NOT_READY'
    assert body['operational_writes'] == body['model_registry_writes'] == body['final_qc_writes'] == 0
    assert response.headers.get('cache-control') == 'no-store'
    assert response.headers.get('referrer-policy') == 'no-referrer'
    assert set(p.name for p in folder.iterdir()) == {'status.json'}


def test_metrics_resource_has_no_write_method(api, spy):
    with TestClient(api) as client:
        response = client.post(URL, json={})
    assert response.status_code == 405 and spy == []
