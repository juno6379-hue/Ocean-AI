"""Synthetic receipts test state/integrity boundaries, not forecast performance."""
import json
import hashlib
import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.services import long_term_forecast_study as study, prediction_lab as lab
from app.api import routes_prediction_lab as routes


@pytest.fixture
def campaign(tmp_path, monkeypatch):
    monkeypatch.setattr(study, 'ROOT', tmp_path / 'campaigns')
    monkeypatch.setattr(lab, 'ROOT', tmp_path / 'sessions')
    return study.register_request(['DT_0001', 'DT_0013'], inventory_sha256='a' * 64,
        preparation_policy={'no_imputation': True, 'validation_start':'2016-01-01 00:00:00',
            'validation_end':'2017-01-01 00:00:00', 'test_start':'2017-01-01 00:00:00',
            'test_end':'2020-01-01 00:00:00', 'target_support_end':'2020-01-31 00:00:00'})


def test_requested_matrix_is_not_fabricated_training(campaign):
    assert campaign['status'] == 'REQUESTED'
    assert campaign['completed_jobs'] == 0 and campaign['total_jobs'] is None
    assert campaign['request']['dataset_frozen'] is False
    assert campaign['request']['horizons_days'] == [7, 14, 30]
    assert len(campaign['request']['families']) == 12
    assert campaign['request']['lookback_hours'] == [6, 12, 24, 48, 72, 168]
    with pytest.raises(lab.LabError, match='COMPLETION_EVIDENCE_REQUIRED'):
        study.update(campaign['study_id'], status='SUCCEEDED')


def test_all_station_preflight_cannot_drop_an_inconvenient_station(campaign):
    readiness = dict(complete=True, stations=[dict(station_code='DT_0001',
        readiness_status='READY', reason_codes=[])])
    with pytest.raises(lab.LabError, match='ALL_STATIONS_REQUIRED'):
        study.publish_preparation(campaign['study_id'], readiness)
    assert study.get(campaign['study_id'])['data_complete'] is False
    readiness['complete'] = False
    study.publish_preparation(campaign['study_id'], readiness)
    assert study.get(campaign['study_id'])['status'] == 'PREPARING_DATA'


def test_tampered_receipt_and_unknown_station_are_rejected(campaign):
    folder = study._folder(campaign['study_id'])
    with pytest.raises(lab.LabError, match='SCOPE_INVALID'):
        study.publish_preparation(campaign['study_id'], dict(complete=False,
            stations=[dict(station_code='OTHER', readiness_status='READY')]))
    path = folder / 'status.json'
    value = json.loads(path.read_text(encoding='utf-8'))
    value['payload']['completed_jobs'] = 123
    path.write_text(json.dumps(value), encoding='utf-8')
    with pytest.raises(lab.LabError, match='HASH_MISMATCH'):
        study.get(campaign['study_id'])


def test_public_progress_does_not_expose_private_nested_worker_fields(campaign):
    study.update(campaign['study_id'], status='RUNNING', current_job={
        'experiment_key': 'LOCAL:6:Ridge', 'model_path': 'C:/private/artifact',
        'worker': {'token': 'secret', 'configuration': 'D:/private/config'}})
    value = study.get(campaign['study_id'])
    assert value['current_job'] == {'experiment_key': 'LOCAL:6:Ridge', 'worker': {'configuration': '[PRIVATE]'}}
    assert 'secret' not in json.dumps(value)


def test_read_only_routes_retain_loopback_guard_and_have_no_training_action(campaign, monkeypatch):
    monkeypatch.setattr(routes.settings, 'PREDICTION_LAB_ENABLED', True)
    monkeypatch.setattr(routes.settings, 'ENVIRONMENT', 'test')
    app = FastAPI(); app.include_router(routes.router)
    with TestClient(app) as client:
        url = '/api/prediction-lab/long-term-studies/' + campaign['study_id']
        assert client.get(url).status_code == 200
        assert client.get(url, headers={'Authorization': 'Bearer test'}).status_code == 401
        assert client.get(url + '?token=test').status_code == 422
        assert client.post(url).status_code == 405
        assert client.get('/api/prediction-lab/long-term-studies').json()['studies'][0]['study_id'] == campaign['study_id']


def comparison(campaign, *, split='VALIDATION', wrong_horizon=False):
    folder=study._folder(campaign['study_id'])/'comparisons';folder.mkdir()
    file=folder/'isolated.npz';actual=np.array([1.,2.,3.])
    np.savez_compressed(file,origin_times=np.array(['2016-01-01 00:00:00','2016-01-02 00:00:00','2016-01-03 00:00:00']),
        target_times=np.array(['2016-01-08 00:00:01' if wrong_horizon else '2016-01-08 00:00:00',
            '2016-01-09 00:00:00','2016-01-10 00:00:00']),pair_ids=np.array(['a','b','c']),
        actual=actual,predictions=np.column_stack([np.full(3,2.),actual+.25]))
    value=dict(view_id='b'*20,split=split,station_code='DT_0001',scope='LOCAL',features='UNIVARIATE',
        lookback_hours=6,target_mode='DIRECT',horizon_days=7,rows=3,
        models=[dict(experiment_key='LOCAL:UNIVARIATE:L6:DIRECT:Persistence',family='Persistence',checkpoint_sha256='c'*64),
                dict(experiment_key='LOCAL:UNIVARIATE:L6:DIRECT:Ridge-a1',family='Ridge',checkpoint_sha256='d'*64)],
        file=dict(name=file.name,sha256=hashlib.sha256(file.read_bytes()).hexdigest()))
    index=dict(schema_version='long-term-comparison-index-1',views=[value])
    study._save(folder/'index.json',index)
    session=lab.create_session()
    arguments=dict(lab_id=session['lab_id'],token=session['lab_token'],study_id=campaign['study_id'],
        view_id=value['view_id'],expected_index_sha256=lab.digest(index),
        expected_file_sha256=value['file']['sha256'],experiment_keys=['LOCAL:UNIVARIATE:L6:DIRECT:Ridge-a1'],limit=2,offset=1)
    return arguments,file


def test_actual_prediction_pair_scope_and_full_population_metrics(campaign):
    args,_=comparison(campaign)
    result=study.compare(**args)
    assert result['split']=='VALIDATION' and result['total_rows']==3 and result['returned_rows']==2
    assert result['rows'][0]['actual']==2. and result['rows'][0]['predictions']=={'LOCAL:UNIVARIATE:L6:DIRECT:Ridge-a1':2.25}
    assert result['models'][0]['metrics']['rmse']==.25
    assert result['models'][0]['metrics']['rows']==3
    assert result['models'][0]['metrics']['skill_vs_persistence']==pytest.approx(1-.25/np.sqrt(2/3))
    with pytest.raises(lab.LabError,match='TOKEN_INVALID'):
        study.compare(**{**args,'token':'prediction-lab-wrong'})
    with pytest.raises(lab.LabError,match='SCOPE_INVALID'):
        study.compare(**{**args,'experiment_keys':['foreign']})


def test_no_test_curves_before_validation_selection_freeze(campaign):
    args,_=comparison(campaign,split='TEST')
    with pytest.raises(lab.LabError,match='TEST_NOT_RELEASED'):
        study.compare(**args)


def test_self_consistent_receipt_cannot_hide_wrong_forecast_horizon(campaign):
    args,_=comparison(campaign,wrong_horizon=True)
    with pytest.raises(lab.LabError,match='HORIZON_INVALID'):
        study.compare(**args)


def test_changed_comparison_files_and_stale_index_are_rejected(campaign):
    args,file=comparison(campaign)
    with pytest.raises(lab.LabError,match='INDEX_CHANGED'):
        study.compare(**{**args,'expected_index_sha256':'e'*64})
    with file.open('ab') as stream:stream.write(b'tampered')
    with pytest.raises(lab.LabError,match='FILE_CHANGED'):
        study.compare(**args)


@pytest.mark.parametrize('mismatch',['station','model_scope'])
def test_self_consistent_foreign_station_or_model_cannot_cross_comparison_scope(campaign,mismatch):
    comparison(campaign)
    path=study._folder(campaign['study_id'])/'comparisons'/'index.json'
    body=study._read(path)
    if mismatch=='station':body['views'][0]['station_code']='DT_9999'
    else:body['views'][0]['models'][1]['experiment_key']='POOLED:UNIVARIATE:L6:DIRECT:Ridge-a1'
    study._save(path,body)
    with pytest.raises(lab.LabError):study.comparison_catalog(campaign['study_id'])
