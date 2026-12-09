"""Strict dev-only fusion route fixtures; no training, files or operating DB."""
import sys
import types
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api import routes_prediction_lab as routes
from app.services import prediction_lab as lab


ID='fusion-'+'a'*24
TOKEN='prediction-lab-isolated-fusion-capability'


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(routes.settings,'PREDICTION_LAB_ENABLED',True)
    monkeypatch.setattr(routes.settings,'ENVIRONMENT','test')
    monkeypatch.setattr(routes.settings,'CORS_ORIGINS','http://127.0.0.1:5174')
    def session(lab_id,token):
        if lab_id!='plab-fixture' or token!=TOKEN:raise lab.LabError('LAB_TOKEN_INVALID',401)
        return {'revision':1}
    monkeypatch.setattr(lab,'_session',session)
    calls=[]
    fake=types.ModuleType('app.services.fusion_benchmark')
    fake.list_campaigns=lambda:(calls.append('list') or {'schema_version':'fusion-benchmark-1','campaigns':[]})
    fake.get_campaign=lambda cid:(calls.append(('get',cid)) or {'campaign_id':cid})
    fake.compare=lambda cid,**kwargs:(calls.append(('compare',cid,kwargs)) or {'campaign_id':cid,'scope':kwargs})
    monkeypatch.setitem(sys.modules,'app.services.fusion_benchmark',fake)
    import app.services as services
    monkeypatch.setattr(services,'fusion_benchmark',fake,raising=False)
    app=FastAPI();app.include_router(routes.router)
    with TestClient(app) as c:yield c,calls


def body():
    return dict(expected_report_sha256='b'*64,model_ids=['fm-test'],node_index=1,horizon_hours=6,split='TEST',limit=5,offset=2)


def test_reconciliation_is_read_only_and_uses_the_same_development_guard(client,monkeypatch):
    from app.services import fusion_workspace
    monkeypatch.setattr(fusion_workspace,'reconciliation',lambda:{'station_entity_count':325})
    c,calls=client
    response=c.get('/api/prediction-lab/fusion/reconciliation')
    assert response.status_code==200 and response.json()['station_entity_count']==325
    assert response.headers['cache-control']=='no-store' and not calls
    assert c.get('/api/prediction-lab/fusion/reconciliation?token=forbidden').status_code==422
    assert c.get('/api/prediction-lab/fusion/reconciliation',headers={'Cookie':'operator=fixture'}).status_code==401


def test_direct_contrasts_remain_read_only_and_unready_is_not_zero_success(client,monkeypatch):
    from app.services import fusion_workspace
    c,_=client
    def pending(cid):raise lab.LabError('FUSION_CONTRAST_NOT_READY',409)
    monkeypatch.setattr(fusion_workspace,'contrasts',pending)
    path=f'/api/prediction-lab/fusion/campaigns/{ID}/contrasts'
    assert c.get(path).status_code==409
    assert c.get(path+'?compute=true').status_code==422
    assert c.post(path).status_code==405
    assert c.get(path,headers={'Authorization':'Bearer operator'}).status_code==401


def test_comparison_uses_isolated_session_and_exact_scope(client):
    c,calls=client
    result=c.post(f'/api/prediction-lab/sessions/plab-fixture/fusion/{ID}/compare',json=body(),headers={'X-Prediction-Lab-Token':TOKEN})
    assert result.status_code==200 and result.headers['cache-control']=='no-store'
    assert calls[-1]==('compare',ID,body())


@pytest.mark.parametrize('mutate',[
    lambda b:b.update(node_index=True),lambda b:b.update(horizon_hours=True),lambda b:b.update(limit=2001),
    lambda b:b.update(offset=-1),lambda b:b.update(model_ids=[]),lambda b:b.update(extra='not allowed'),
    lambda b:b.update(expected_report_sha256='not a digest')])
def test_invalid_comparison_body_never_reaches_the_numerical_service(client,mutate):
    c,calls=client;b=body();mutate(b)
    result=c.post(f'/api/prediction-lab/sessions/plab-fixture/fusion/{ID}/compare',json=b,headers={'X-Prediction-Lab-Token':TOKEN})
    assert result.status_code==422 and not calls


@pytest.mark.parametrize('header',[{}, {'Authorization':'Bearer operator'}, {'Cookie':'anything'}, {'X-Prediction-Lab-Token':'wrong'}])
def test_operating_identity_or_missing_capability_cannot_access_comparison(client,header):
    c,calls=client
    result=c.post(f'/api/prediction-lab/sessions/plab-fixture/fusion/{ID}/compare',json=body(),headers=header)
    assert result.status_code==401 and not calls


@pytest.mark.parametrize('suffix',['?month=2026-07','?token=must-not-be-used','?limit=1&limit=2'])
def test_metadata_get_rejects_unlisted_or_duplicate_query_inputs(client,suffix):
    c,calls=client
    assert c.get('/api/prediction-lab/fusion/campaigns'+suffix).status_code==422
    assert not calls


def test_foreign_origin_is_rejected_before_service_calls(client):
    c,calls=client
    assert c.get('/api/prediction-lab/fusion/campaigns',headers={'Origin':'https://example.invalid'}).status_code==403
    assert not calls
