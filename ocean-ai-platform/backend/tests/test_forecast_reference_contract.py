from datetime import datetime
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from app.api import routes_forecasting as routes
from app.models.domain import ObservationRaw,ObservationStandard

@pytest.fixture
def case():
    engine=create_engine('sqlite://',connect_args={'check_same_thread':False},poolclass=StaticPool)
    for model in (ObservationRaw,ObservationStandard):model.__table__.create(engine)
    with Session(engine) as db:
        def add(oid,at,value,raw=True):
            fields=dict(station_id='DT_FIXTURE',sensor_id='TEST_SENSOR',variable_code='TIDE',timestamp_utc=at)
            db.add(ObservationStandard(**fields,observation_id=oid,value_raw=value,value_standard=value,source_unit='cm',standard_unit='cm',conversion_rule='TEST_IDENTITY',standardization_version='ISOLATED_TEST',source_item_code='TIDE_LEVEL'))
            if raw:db.add(ObservationRaw(**fields,value_raw=value,source_system='ISOLATED_FIXTURE'))
            db.commit()
        add('past',datetime(2026,7,9,6,40),100.25)
        add('future-trap',datetime(2026,7,10,6,40),999)
        app=FastAPI();app.include_router(routes.router);app.dependency_overrides[routes.get_db]=lambda:db
        with TestClient(app) as client:yield client,db,add

def test_reference_metadata_and_raw_utc_cutoff_exclude_future_observations(case):
    client,_,_=case
    response=client.post('/api/forecasting/baseline',json=dict(station_id='DT_FIXTURE',horizon_hours=3,as_of_utc='2026-07-09T15:41:20+09:00'))
    assert response.status_code==200
    packet=response.json()
    assert packet['source_observation']['observation_id']=='past'
    assert packet['source_observation']['standard_unit']=='cm'
    assert packet['source_observation']['observed_at_utc']=='2026-07-09T06:40:00+00:00'
    assert packet['source_observation']['clock_basis']=='MATCHED_RAW_UTC'
    assert packet['predictions'][0]['predicted_at_utc']=='2026-07-09T07:40:00+00:00'
    assert [row['predicted_value'] for row in packet['predictions']]==[100.25]*3
    assert packet['trained_model'] is False and packet['approval_required'] is True
    assert packet['source_observation']['final_qc_approved'] is False

def test_naive_cutoff_is_rejected_and_default_latest_remains_compatible(case):
    client,_,_=case
    assert client.post('/api/forecasting/baseline',json=dict(station_id='DT_FIXTURE',as_of_utc='2026-07-09T06:40:00')).status_code==422
    packet=client.post('/api/forecasting/baseline',json=dict(station_id='DT_FIXTURE',horizon_hours=1)).json()
    assert packet['predictions'][0]['predicted_value']==999 and packet['as_of_utc'] is None

def test_unmatched_standard_clock_cannot_satisfy_a_raw_utc_cutoff(case):
    client,db,add=case
    db.query(ObservationRaw).delete();db.commit()
    assert client.post('/api/forecasting/baseline',json=dict(station_id='DT_FIXTURE',as_of_utc='2026-07-09T06:41:20Z')).status_code==404
    assert client.post('/api/forecasting/baseline',json=dict(station_id='DT_FIXTURE',horizon_hours=1)).status_code==404

def test_latest_and_cutoff_never_substitute_simulated_demo_or_sample_sources(case):
    client,db,_=case
    future=db.query(ObservationRaw).filter_by(timestamp_utc=datetime(2026,7,10,6,40)).one()
    future.source_system='MDC_WEB_OBS_ST_SIMULATED';db.commit()
    for body in [dict(station_id='DT_FIXTURE',horizon_hours=1),dict(station_id='DT_FIXTURE',horizon_hours=1,as_of_utc='2026-07-11T00:00:00Z')]:
        packet=client.post('/api/forecasting/baseline',json=body).json()
        assert packet['predictions'][0]['predicted_value']==100.25
        assert packet['simulated_included'] is False and packet['data_mode']=='ACTUAL'
    past=db.query(ObservationRaw).filter_by(timestamp_utc=datetime(2026,7,9,6,40)).one()
    for excluded in ['DEMO_OBSERVATION','SAMPLE_TIDE','']:
        past.source_system=excluded;db.commit()
        assert client.post('/api/forecasting/baseline',json=dict(station_id='DT_FIXTURE',horizon_hours=1)).status_code==404
