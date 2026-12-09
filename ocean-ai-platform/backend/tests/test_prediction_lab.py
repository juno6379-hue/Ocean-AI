"""Isolated fixture files exercise the real engine; never touch operational DB/files."""
import copy
from datetime import datetime,timedelta
import hashlib,json,time
import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.services import prediction_lab as lab
from app.services import prediction_lab_data as data
from app.api import routes_prediction_lab as routes


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def fixture_source(tmp_path,monkeypatch):
    source=tmp_path/'actual-fixture-input.json';source.write_text('{"test_fixture_only":true}',encoding='utf8')
    manifest=tmp_path/'manifest.json';manifest.write_text(json.dumps({'file':source.name,'sha256':sha(source)}),encoding='utf8')
    files=[dict(path=str(source),sha256=sha(source),bytes=source.stat().st_size,manifest_path=str(manifest),manifest_sha256=sha(manifest))]
    start=datetime(2026,7,1);n=1200
    choice=dict(choice_id='fixture-choice',kind='TIDE',source='ISOLATED_TEST_FIXTURE',station='TEST',item='TIDE_LEVEL_VEGA',month='2026-07',grain={'depth_step':None,'depth_from':None,'depth_to':None},unit=None,clock_basis='NATIVE_SOURCE_CLOCK_UNVERIFIED_TIMEZONE',available_start=start.isoformat(),available_end=(start+timedelta(minutes=n-1)).isoformat())
    rows=[dict(row_id='raw-'+str(i),observed_at_native=(start+timedelta(minutes=i)).isoformat(),value=float(np.sin(i/25)+.003*i),source_refs=[dict(sha256=sha(source),locator='fixture-row='+str(i))]) for i in range(n)]
    packet=dict(choice=choice,files=files,rows=rows)
    catalogue=dict(month='2026-07',catalog_sha256=lab.digest(choice),choices=[choice])
    monkeypatch.setattr(lab,'ROOT',tmp_path/'experiments')
    monkeypatch.setattr(data,'catalog',lambda month=None:copy.deepcopy(catalogue))
    monkeypatch.setattr(data,'load_series',lambda *a,**k:copy.deepcopy(packet))
    body=dict(request_key='fixture-request-0001',expected_session_revision=1,catalog_sha256=catalogue['catalog_sha256'],choice_id=choice['choice_id'],month='2026-07',start=start.isoformat(),end=(start+timedelta(minutes=n)).isoformat(),train_end=(start+timedelta(minutes=700)).isoformat(),validation_end=(start+timedelta(minutes=950)).isoformat(),lookback_steps=12,horizons_minutes=[1,10],alphas=[.1,1.],current_encoding='RAW_SCALAR',model_ids=['Persistence','Ridge','HistGradientBoosting'],parameters={'HistGradientBoosting':{'max_iter':5}},device='CPU',epochs=1,seasonal_period_minutes=60)
    yield dict(packet=packet,choice=choice,catalogue=catalogue,body=body,source=source,manifest=manifest,start=start)
    for future in list(lab._JOBS.values()):
        try:future.result(timeout=30)
        except Exception:pass


def completed(fixture_source):
    session=lab.create_session();sid,token=session['lab_id'],session['lab_token']
    queued=lab.create_run(sid,token,fixture_source['body'])
    lab._JOBS[(sid,queued['run_id'])].result(timeout=40)
    run=lab.get_run(sid,token,queued['run_id'])
    assert run['status']=='SUCCEEDED',run
    return sid,token,run


def test_exact_multihorizon_common_origins_and_purged_fixed_membership(fixture_source):
    f=fixture_source;s=lab._validate_selection(f['body']);snapshot,metadata=lab.build_dataset(f['packet'],s)
    assert metadata['horizons_minutes']==[1,10]
    assert metadata['clock_basis']=='NATIVE_SOURCE_CLOCK_UNVERIFIED_TIMEZONE'
    assert metadata['components'][0]['unit'] is None
    by_id={row['row_id']:row for row in snapshot['source_rows']}
    for row in snapshot['membership']:
        origin=lab._native(row['origin_time'])
        assert all(lab._native(by_id[r]['observed_at_native'])<=origin for r in row['feature_row_ids'])
        assert [lab._native(t)-origin for t in row['target_times']]==[timedelta(minutes=1),timedelta(minutes=10)]
        if row['split']=='TRAIN':assert max(map(lab._native,row['target_times']))<lab._native(s['train_end'])
        if row['split']=='VALIDATION':assert origin>=lab._native(s['train_end']) and max(map(lab._native,row['target_times']))<lab._native(s['validation_end'])
        if row['split']=='TEST':assert origin>=lab._native(s['validation_end'])
    assert lab.digest(snapshot)==metadata['snapshot_sha256']


def test_duplicate_and_gap_rows_are_excluded_without_imputation(fixture_source):
    f=fixture_source;packet=copy.deepcopy(f['packet']);packet['rows'].append(copy.deepcopy(packet['rows'][200]));packet['rows'].pop(400)
    snapshot,meta=lab.build_dataset(packet,lab._validate_selection(f['body']))
    assert meta['exclusions']['duplicate_clock_rows']==2
    assert meta['exclusions']['lookback_gap']>0
    assert all('raw-200' not in row['feature_row_ids'] and 'raw-400' not in row['feature_row_ids'] for row in snapshot['membership'])


def test_causal_seasonal_lookup_freezes_common_membership(fixture_source):
    f=fixture_source;body={**f['body'],'model_ids':['Persistence','SeasonalNaive','Ridge'],'seasonal_period_minutes':60,'parameters':{}}
    snapshot,meta=lab.build_dataset(f['packet'],lab._validate_selection(body))
    assert meta['exclusions']['missing_causal_seasonal_reference']>0
    for row in snapshot['membership']:
        assert len(row['seasonal_times'])==2
        assert all(lab._native(t)<=lab._native(row['origin_time']) for t in row['seasonal_times'])
        for t,target in zip(row['seasonal_times'],row['target_times']):assert (lab._native(target)-lab._native(t)).total_seconds()%3600==0


def test_cadence_fit_and_training_membership_ignore_test_clock_distribution(fixture_source):
    f=fixture_source;selection=lab._validate_selection(f['body'])
    original,meta=lab.build_dataset(f['packet'],selection)
    changed=copy.deepcopy(f['packet'])
    # Add many sub-minute TEST clocks; TRAIN native clock policy must stay fixed.
    additions=[]
    for row in changed['rows'][960:1100]:
        for seconds in range(5,60,5):
            added=copy.deepcopy(row);added['row_id']+='-second-'+str(seconds)
            added['observed_at_native']=(lab._native(row['observed_at_native'])+timedelta(seconds=seconds)).isoformat();additions.append(added)
    # Preserve a sufficient unchanged late TEST interval for the exact-pair gate.
    changed['rows'].extend(additions)
    altered,changed_meta=lab.build_dataset(changed,selection)
    assert changed_meta['cadence_seconds']==meta['cadence_seconds']==60
    assert changed_meta['cadence_fit']=='TRAIN_CLOCKS_ONLY'
    assert [original['membership'][i] for i in original['splits']['TRAIN']]==[altered['membership'][i] for i in altered['splits']['TRAIN']]


def test_async_train_validation_selection_deploy_compare_future_and_rollback(fixture_source):
    sid,token,run=completed(fixture_source);rid=run['run_id'];evaluation=run['evaluation']
    assert len(evaluation['candidates'])==4 and evaluation['trained_candidate_count']==3
    assert evaluation['selection_scope']=='VALIDATION_ONLY'
    chosen=min(evaluation['candidates'],key=lambda row:(row['validation']['mae'],row['model_id']))
    assert chosen['model_id']==evaluation['selected_model_id']
    assert len({row['fit_membership_sha256'] for row in evaluation['candidates']})==1
    assert all(row['test']['threshold_events']['status']=='NOT_EVALUATED' for row in evaluation['candidates'])
    release=lab.deploy(sid,token,rid,run['artifact_sha256'],run['run_sha256'])
    comparison=lab.compare(sid,token,rid,release['release_sha256'],limit=2000)
    assert len({row['pair_id'] for row in comparison['rows']})==comparison['returned_rows']
    assert comparison['total_rows']==evaluation['test_count']*2
    assert all(np.allclose(np.asarray(row['prediction'])-row['actual'],row['error']) for row in comparison['rows'])
    forecast=lab.predict(sid,token,rid,release['release_sha256'])
    assert forecast['future_actual_input'] is False and forecast['native_cutoff']==lab._clock(fixture_source['start']+timedelta(minutes=1199))
    assert forecast['metrics'] is None
    assert all(row['actual']==[None] and row['error']==[None] and row['actual_available'] is False for row in forecast['rows'])
    assert all(lab._native(row['target_time'])>lab._native(forecast['native_cutoff']) for row in forecast['rows'])
    challenger=next(row for row in evaluation['candidates'] if row['model_id']!=chosen['model_id'])
    challenge=lab.compare(sid,token,rid,release['release_sha256'],model_id=challenger['model_id'])
    assert challenge['serving_mode']=='UNDEPLOYED_CHALLENGER_FROZEN_TEST_REPLAY'
    with pytest.raises(lab.LabError,match='ACTIVE_RELEASE_STALE'):lab.deploy(sid,token,rid,challenger['artifact_sha256'],run['run_sha256'],challenger['model_id'])
    switched=lab.deploy(sid,token,rid,challenger['artifact_sha256'],run['run_sha256'],challenger['model_id'],release['release_sha256'])
    assert len(lab.get_run(sid,token,rid)['release_history'])==2
    with pytest.raises(lab.LabError,match='SELECTION_STALE'):lab.compare(sid,token,rid,release['release_sha256'])
    rolled=lab.rollback(sid,token,rid,switched['release_sha256'],release['release_id'])
    assert rolled['release_id']==release['release_id']


def test_idempotency_revision_scope_and_disk_reload(fixture_source):
    sid,token,run=completed(fixture_source)
    same=lab.create_run(sid,token,fixture_source['body']);assert same['run_id']==run['run_id']
    with pytest.raises(lab.LabError,match='REQUEST_KEY_SCOPE_CONFLICT'):lab.create_run(sid,token,{**fixture_source['body'],'horizons_minutes':[1]})
    with pytest.raises(lab.LabError,match='SELECTION_STALE'):lab.create_run(sid,token,{**fixture_source['body'],'request_key':'different-request-0002'})
    with pytest.raises(lab.LabError,match='TOKEN_INVALID'):lab.get_run(sid,'prediction-lab-wrong',run['run_id'])
    other=lab.create_session()
    with pytest.raises(lab.LabError):lab.get_run(other['lab_id'],other['lab_token'],run['run_id'])
    lab._JOBS.pop((sid,run['run_id']))
    assert lab.get_run(sid,token,run['run_id'])['status']=='SUCCEEDED'


def test_seasonal_auxiliary_fit_reload_and_future_prediction_are_real(fixture_source):
    f=fixture_source;f['body'].update(model_ids=['Persistence','SeasonalNaive','MovingAverage','Harmonic','Ridge'],parameters={})
    sid,token,run=completed(f)
    assert not run['evaluation']['blocked']
    assert {r['method'] for r in run['evaluation']['candidates']}=={'Persistence','SeasonalNaive','MovingAverage','Harmonic','Ridge'}
    selected=next(r for r in run['evaluation']['candidates'] if r['method']=='SeasonalNaive')
    release=lab.deploy(sid,token,run['run_id'],selected['artifact_sha256'],run['run_sha256'],selected['model_id'])
    comparison=lab.compare(sid,token,run['run_id'],release['release_sha256'])
    source=f['packet']['rows'];by_time={lab._clock(lab._native(r['observed_at_native'])):r['value'] for r in source}
    for row in comparison['rows']:
        target=lab._native(row['target_time']);origin=lab._native(row['origin_time'])
        seasonal=target-timedelta(minutes=60)*max(1,int(np.ceil((target-origin).total_seconds()/3600)))
        assert row['prediction'][0]==pytest.approx(by_time[lab._clock(seasonal)])
    future=lab.predict(sid,token,run['run_id'],release['release_sha256'])
    assert len(future['rows'])==2 and all(r['actual']==[None] for r in future['rows'])


@pytest.mark.parametrize('target',['artifact','source','manifest','dataset','result'])
def test_hash_chain_rejects_changes(fixture_source,target):
    sid,token,run=completed(fixture_source);rid=run['run_id'];release=lab.deploy(sid,token,rid,run['artifact_sha256'],run['run_sha256'])
    result=lab._verify_result(sid,rid)
    path={'source':fixture_source['source'],'manifest':fixture_source['manifest'],'dataset':lab._path(sid,rid,'dataset.json'),'result':lab._path(sid,rid,'result.json'),'artifact':lab._path(sid,rid,result['files']['artifacts'][result['evaluation']['selected_model_id']]['name'])}[target]
    with path.open('ab') as stream:stream.write(b'changed')
    with pytest.raises(lab.LabError):lab.predict(sid,token,rid,release['release_sha256'])


def test_conditional_polar_is_explicit_and_preserves_unknown_physical_metadata(fixture_source):
    f=fixture_source;packet=copy.deepcopy(f['packet']);packet['choice']['kind']='CURRENT'
    for i,row in enumerate(packet['rows']):row.update(value=2.,speed=2.,direction=(359+i%3)%360,direction_source_refs=[{'sha256':sha(f['source']),'locator':'direction-'+str(i)}])
    body={**f['body'],'current_encoding':'RAW_POLAR_NUMERIC_DEGREES_CONDITIONAL'}
    snapshot,meta=lab.build_dataset(packet,lab._validate_selection(body))
    assert meta['conditional_representation'] is True and len(meta['components'])==2
    assert meta['representation']=='RAW_NUMERIC_POLAR_MATH_NOT_PHYSICAL_UV'
    assert snapshot['source_rows'][0]['direction_source_refs']
    actual=np.array([[np.cos(np.deg2rad(359)),np.sin(np.deg2rad(359))]])
    predicted=np.array([[np.cos(np.deg2rad(1)),np.sin(np.deg2rad(1))]])
    assert lab.metrics(actual,predicted,polar=True)['direction_mae_degrees']==pytest.approx(2)


def test_router_guard_token_and_atomic_request_validation(fixture_source,monkeypatch):
    monkeypatch.setattr(routes.settings,'PREDICTION_LAB_ENABLED',True);monkeypatch.setattr(routes.settings,'ENVIRONMENT','test')
    app=FastAPI();app.include_router(routes.router);client=TestClient(app)
    assert client.get('/api/prediction-lab/context').status_code==200
    assert client.get('/api/prediction-lab/context?token=secret').status_code==422
    assert client.post('/api/prediction-lab/sessions',json={},headers={'Authorization':'Bearer operator'}).status_code==401
    assert client.post('/api/prediction-lab/sessions',json={},headers={'Origin':'https://attacker.example'}).status_code==403
    session=client.post('/api/prediction-lab/sessions',json={}).json();sid=session['lab_id']
    assert client.get('/api/prediction-lab/sessions/'+sid+'/runs').status_code==401
    headers={'X-Prediction-Lab-Token':session['lab_token']}
    assert client.get('/api/prediction-lab/sessions/'+sid+'/runs',headers=headers).status_code==200
    assert client.post('/api/prediction-lab/sessions/'+sid+'/runs',headers=headers,json={**fixture_source['body'],'approved':True}).status_code==422
    assert client.post('/api/prediction-lab/sessions/'+sid+'/runs',headers=headers,json={**fixture_source['body'],'lookback_steps':True}).status_code==422
    monkeypatch.setattr(routes.settings,'ENVIRONMENT','production')
    assert client.get('/api/prediction-lab/context').status_code==404


def test_global_history_survives_capability_expiry_without_exposing_inputs(fixture_source):
    sid,token,run=completed(fixture_source);rid=run['run_id']
    release=lab.deploy(sid,token,rid,run['artifact_sha256'],run['run_sha256'])
    session_path=lab._path(sid,'session.json');session=lab._read(session_path)
    session['expires_at']='2020-01-01T00:00:00+00:00';lab._save(session_path,session)
    before={str(path):sha(path) for path in lab.ROOT.rglob('*') if path.is_file()}
    result=lab.history();summary=result['runs'][0]
    assert summary['run_id']==rid and summary['integrity']=='VERIFIED'
    assert summary['status']=='SUCCEEDED' and summary['model_count']==4
    assert summary['selected_model_id']==run['evaluation']['selected_model_id']
    assert summary['validation']['mae'] is not None and summary['test']['rmse'] is not None
    assert summary['release']['release_id']==release['release_id']
    assert summary['read_only'] is True and summary['production_eligible'] is False
    serialized=json.dumps(result)
    assert token not in serialized and session['token_sha256'] not in serialized and sid not in serialized
    assert str(fixture_source['source']) not in serialized and str(lab.ROOT) not in serialized
    def keys(value):
        if isinstance(value,dict):return set(value)|set().union(*(keys(child) for child in value.values()))
        if isinstance(value,list):return set().union(*(keys(child) for child in value)) if value else set()
        return set()
    assert not keys(result)&{'lab_id','lab_token','token_sha256','source_files','source_refs','source_rows','feature_row_ids','files','path','selection','membership'}
    assert before=={str(path):sha(path) for path in lab.ROOT.rglob('*') if path.is_file()}
    with pytest.raises(lab.LabError,match='SESSION_EXPIRED'):lab.get_run(sid,token,rid)


def test_global_history_marks_corrupt_artifacts_invalid(fixture_source):
    sid,token,run=completed(fixture_source);rid=run['run_id'];result=lab._verify_result(sid,rid)
    descriptor=result['files']['artifacts'][run['evaluation']['selected_model_id']]
    with lab._path(sid,rid,descriptor['name']).open('ab') as stream:stream.write(b'corrupt')
    summary=lab.history()['runs'][0]
    assert summary['run_id']==rid and summary['status']=='INVALID' and summary['integrity']=='INVALID'
    assert summary['invalid_reason']=='LAB_ARTIFACT_CHANGED'


def test_history_route_is_read_only_credential_free_and_still_development_gated(fixture_source,monkeypatch):
    monkeypatch.setattr(routes.settings,'PREDICTION_LAB_ENABLED',True);monkeypatch.setattr(routes.settings,'ENVIRONMENT','test')
    app=FastAPI();app.include_router(routes.router);client=TestClient(app)
    response=client.get('/api/prediction-lab/history')
    assert response.status_code==200 and response.json()['schema_version']=='prediction-lab-history-1'
    assert response.headers['cache-control']=='no-store'
    assert client.post('/api/prediction-lab/history',json={}).status_code==405
    assert client.get('/api/prediction-lab/history?token=secret').status_code==422
    assert client.get('/api/prediction-lab/history',headers={'Authorization':'Bearer operation'}).status_code==401
    assert client.get('/api/prediction-lab/sessions/plab-no-cap/runs').status_code==401
    monkeypatch.setattr(routes.settings,'PREDICTION_LAB_ENABLED',False)
    assert client.get('/api/prediction-lab/history').status_code==404
