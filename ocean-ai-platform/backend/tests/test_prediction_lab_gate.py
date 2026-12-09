"""The development namespace never grants operational write authority."""
import pytest
from fastapi import FastAPI,Depends
from fastapi.testclient import TestClient
from app.core.config import settings
from app.core.security import authorize_api

@pytest.fixture
def gate(monkeypatch):
 monkeypatch.setattr(settings,'PREDICTION_LAB_ENABLED',True)
 monkeypatch.setattr(settings,'ENVIRONMENT','development')
 monkeypatch.setattr(settings,'API_IDENTITIES',{})
 monkeypatch.setattr(settings,'CORS_ORIGINS','http://127.0.0.1:5174')
 app=FastAPI(dependencies=[Depends(authorize_api)])
 @app.post('/api/prediction-lab/sessions')
 def local_session():return {'test_gate_only':True}
 @app.post('/api/mlops/models')
 def operational_write():pytest.fail('The lab cannot authorize an operational write')
 return app

def test_lab_must_be_opted_in_and_loopback_and_local_origin(gate,monkeypatch):
 with TestClient(gate,client=('127.0.0.1',1234)) as client:
  assert client.post('/api/prediction-lab/sessions',headers={'Origin':'http://127.0.0.1:5174'}).status_code==200
  assert client.post('/api/prediction-lab/sessions',headers={'Origin':'https://external.example'}).status_code==403
  monkeypatch.setattr(settings,'PREDICTION_LAB_ENABLED',False)
  assert client.post('/api/prediction-lab/sessions').status_code==404
 monkeypatch.setattr(settings,'PREDICTION_LAB_ENABLED',True)
 with TestClient(gate,client=('198.51.100.1',1234)) as client:
  assert client.post('/api/prediction-lab/sessions').status_code==404
 monkeypatch.setattr(settings,'ENVIRONMENT','production')
 with TestClient(gate,client=('127.0.0.1',1234)) as client:
  assert client.post('/api/prediction-lab/sessions').status_code==404

def test_lab_namespace_does_not_authorize_model_registry_write(gate):
 with TestClient(gate,client=('127.0.0.1',1234)) as client:
  assert client.post('/api/mlops/models',headers={'X-Prediction-Lab-Token':'plab-test-token'}).status_code==503
