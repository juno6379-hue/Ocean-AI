"""Isolated metadata/capability boundaries, not model performance evidence."""
import sys
from types import ModuleType
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api import routes_prediction_lab as routes
from app.services import prediction_lab as lab
import app.services as services

ID='abench-'+'a'*24
JOB='channel-'+'b'*20
SHA='c'*64

@pytest.fixture
def api(tmp_path,monkeypatch):
    monkeypatch.setattr(routes.settings,'PREDICTION_LAB_ENABLED',True)
    monkeypatch.setattr(routes.settings,'ENVIRONMENT','test')
    monkeypatch.setattr(lab,'ROOT',tmp_path/'sessions')
    calls=[]
    data=ModuleType('app.services.all_observation_data')
    def catalog():
        calls.append('catalog')
        return dict(schema_version='fixture-catalog',inventory_sha256=SHA,items=[],channels=[dict(choice_id='x',months=['2024-01'],monthly_coverage=[{'held_rows':99}],unit_evidence=[{'sql':'DT.sql'}])])
    data.public_catalog=catalog
    benchmark=ModuleType('app.services.all_observation_benchmark')
    benchmark.list_campaigns=lambda:dict(campaigns=[],markers=lab.markers())
    benchmark.get_campaign=lambda identifier:dict(campaign_id=identifier,markers=lab.markers())
    def compare(identifier,job,**options):
        calls.append(dict(campaign_id=identifier,job_id=job,**options))
        return dict(ok=True,markers=lab.markers())
    benchmark.compare=compare
    query=ModuleType('app.services.all_observation_query')
    query.compare=compare
    for name,module in [('all_observation_data',data),('all_observation_benchmark',benchmark),('all_observation_query',query)]:
        monkeypatch.setitem(sys.modules,'app.services.'+name,module)
        monkeypatch.setattr(services,name,module,raising=False)
    app=FastAPI();app.include_router(routes.router)
    with TestClient(app) as client:yield client,calls

def payload():return dict(expected_report_sha256=SHA,model_ids=['Persistence','Ridge-a1'],horizon_hours=6,split='TEST',limit=20,offset=0)

def session(client):
    value=client.post('/api/prediction-lab/sessions',json={}).json()
    return '/api/prediction-lab/sessions/'+value['lab_id']+'/all-observations/'+ID+'/channels/'+JOB+'/compare',{'X-Prediction-Lab-Token':value['lab_token']}

def test_context_is_read_only_dependency_metadata_with_purpose_requirements(api):
    client,calls=api
    result=client.get('/api/prediction-lab/all-observations/context')
    assert result.status_code==200 and calls==['catalog']
    value=result.json();assert value['schema_version']=='all-observation-model-context-1'
    assert value['inventory_schema_version']=='fixture-catalog'
    assert value['markers']==lab.markers()
    assert {r['purpose'] for r in value['purpose_readiness']}=={'FORECASTING','ANOMALY_DETECTION','QUALITY_CONTROL'}
    assert all(r['metrics'] is None for r in value['purpose_readiness'] if r['purpose']!='FORECASTING')
    assert result.headers['Cache-Control']=='no-store'
    assert value['channels']==[dict(choice_id='x',months=['2024-01'])]

@pytest.mark.parametrize('suffix',['?month=2026-07','?token=secret','?limit=2','?lab_token=secret'])
def test_inventory_rejects_ignored_filters_and_url_credentials(api,suffix):
    client,calls=api
    assert client.get('/api/prediction-lab/all-observations/context'+suffix).status_code==422
    assert not calls

@pytest.mark.parametrize('headers',[[('Authorization','')],[('Authorization',''),('Authorization','operator')],[('Cookie','')],[('Cookie',''),('Cookie','operator=x')]])
def test_inventory_rejects_operational_identity_even_blank_first_header(api,headers):
    client,calls=api
    assert client.get('/api/prediction-lab/all-observations/context',headers=headers).status_code==401
    assert not calls

def test_compare_requires_session_before_reading_or_delegating_source(api):
    client,calls=api;path,headers=session(client)
    assert client.post(path,json=payload()).status_code==401
    assert client.post(path,headers={'X-Prediction-Lab-Token':'prediction-lab-foreign'},json=payload()).status_code==401
    assert calls==[]
    response=client.post(path,headers=headers,json=payload())
    assert response.status_code==200 and response.headers['Cache-Control']=='no-store'
    assert calls==[dict(campaign_id=ID,job_id=JOB,**payload())]

@pytest.mark.parametrize('change',[{'horizon_hours':True},{'horizon_hours':'1'},{'horizon_hours':2},{'limit':2001},{'offset':-1},{'split':'TRAIN'},{'extra':'forbidden'},{'expected_report_sha256':'stale'}])
def test_comparison_enforces_bounded_explicit_conditions_before_delegate(api,change):
    client,calls=api;path,headers=session(client)
    assert client.post(path,headers=headers,json={**payload(),**change}).status_code==422
    assert calls==[]

def test_test_not_ready_error_preserves_markers_and_no_store(api,monkeypatch):
    client,calls=api;path,headers=session(client)
    def blocked(*args,**kwargs):raise lab.LabError('TEST_NOT_READY',409)
    monkeypatch.setattr(services.all_observation_query,'compare',blocked)
    response=client.post(path,headers=headers,json=payload())
    assert response.status_code==409 and response.json()['detail']['operational_writes']==0
    assert response.headers['Cache-Control']=='no-store'
