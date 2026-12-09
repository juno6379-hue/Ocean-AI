"""Synthetic immutable-state fixtures exercise study boundaries, never real fits.

No model trainer or actual data loader is used. Numeric matrices below exist only
to test capability-scoped slicing and hash verification, not model performance.
"""
from datetime import datetime,timedelta
from pathlib import Path
import copy,json
import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api import routes_prediction_lab as routes
from app.services import forecast_study as study,forecast_study_data as data,prediction_lab as lab


def _keys(value):
 if isinstance(value,dict):return set(value)|set().union(*(_keys(v) for v in value.values()))
 if isinstance(value,list):return set().union(*(_keys(v) for v in value)) if value else set()
 return set()


@pytest.fixture
def plan(tmp_path,monkeypatch):
 monkeypatch.setattr(study,'ROOT',tmp_path/'s');monkeypatch.setattr(lab,'ROOT',tmp_path/'cap')
 choices=[]
 for station in ['DT_0001','DT_0013','DT_0014']:
  for month in ['2025-01','2025-04','2025-07','2025-10']:
   identity=dict(source='GR_OBS_ST',station=station,item='TIDE_LEVEL_VEGA',month=month,grain={'depth_step':None,'depth_from':None,'depth_to':None})
   choices.append(dict(**identity,choice_id=lab.digest(identity),kind='TIDE',unit=None,clock_basis='NATIVE_SOURCE_CLOCK_UNVERIFIED_TIMEZONE'))
 spec=data.freeze_spec(tmp_path/'private-cache',data.make_spec(choices,forecast_gap_policy='EXACT_TARGETS_ONLY'))
 ready=dict(spec_sha256=spec['spec_sha256'],performance_evaluated=False,status='READY',cohorts=[dict(station=c['station'],month=c['month'],choice_id=c['choice_id'],availability_status='READY',split_counts={'TRAIN':120,'VALIDATION':90,'TEST':80},dataset_sha256=lab.digest(c)) for c in choices])
 return dict(spec=spec,ready=ready,cache=tmp_path/'private-cache',tmp=tmp_path)


def registered(plan):return study.register(plan['spec'],plan['ready'],plan['cache'])


def succeeded(plan):
 status=registered(plan);folder=study._folder(status['study_id']);horizons=status['protocol']['horizons_minutes'];n=80
 report=dict(schema_version='forecast-study-evaluation-1-report',synthetic_fixture_only=True,selection_scope='FROZEN_COHORT_SEED_HORIZON_LOCAL_VALIDATION_ONLY',test_winner_reselected=False,cohort_metrics=[],macro_per_horizon=[],paired_uncertainty=[],coverage={'cohorts':12,'stations':['DT_0001','DT_0013','DT_0014'],'seasons':['WINTER','SPRING','SUMMER','AUTUMN']},production_approved=False,operational_writes=0)
 selector=dict(schema_version='forecast-study-evaluation-1-selector',synthetic_fixture_only=True,selection_scope='COHORT_SEED_HORIZON_LOCAL_VALIDATION_ONLY_NO_LATER_SEASON_INFORMATION',contexts=[],selectors=[],test_outcomes_used=False,global_historical_deployment_champion=None)
 for c in status['cohorts']:
  directory=folder/c['cohort_id'];directory.mkdir(parents=True)
  month=c['month'];origin=datetime.fromisoformat(month+'-25 00:00:00');times=[origin+timedelta(minutes=10*i) for i in range(n)]
  pairs=dict(pair_ids=['synthetic-pair-'+str(i) for i in range(n)],origin_times=[t.isoformat(sep=' ') for t in times],target_times=[[(t+timedelta(minutes=h)).isoformat(sep=' ') for h in horizons] for t in times])
  study._save(directory/'test-pairs.json',pairs,immutable=True)
  actual=np.arange(n*len(horizons),dtype=float).reshape(n,-1)/100
  arrays=dict(actual=actual,persistence=actual+1,seasonal=actual+2)
  arrays.update({'prediction_'+str(i):actual+(i+1)/10 for i in range(len(status['model_specifications']))})
  with (directory/'test-arrays.npz').open('xb') as stream:np.savez_compressed(stream,**arrays)
  files=[dict(name=name,sha256=study._hash(directory/name)) for name in ('test-pairs.json','test-arrays.npz')]
  study._save(directory/'complete.json',dict(summary={**c,'status':'SUCCEEDED'},files=files,artifacts={},synthetic_fixture_only=True),immutable=True)
 study._save(folder/'report.json',report,immutable=True);study._save(folder/'selector.json',selector,immutable=True)
 status.update(status='SUCCEEDED',phase='SUCCEEDED',completed_cohorts=12,evaluated_cohorts=12,cohorts=[{**c,'status':'SUCCEEDED'} for c in status['cohorts']],report_sha256=lab.digest(report),selector_sha256=lab.digest(selector))
 study._save(folder/'status.json',status)
 session=lab.create_session()
 return dict(status=status,folder=folder,session=session,report=report,selector=selector,cohort=status['cohorts'][0]['cohort_id'],arrays=actual)


def compare(fixture,**overrides):
 session=fixture['session'];status=fixture['status'];kwargs=dict(expected_report_sha256=status['report_sha256'],cohort_id=fixture['cohort'],horizon_minutes=60,limit=3);kwargs.update(overrides)
 return study.compare(session['lab_id'],session['lab_token'],status['study_id'],**kwargs)


def test_register_freezes_plan_and_public_status_has_no_private_input_paths(plan):
 status=registered(plan);again=registered(plan)
 assert status['study_id']==again['study_id'] and status['status']=='PLANNED'
 assert status['total_cohorts']==12 and status['generalization_scope']=='REPEATED_LOCAL_FITS_NOT_UNSEEN_STATION_GENERALIZATION'
 assert status['protocol']['max_neural_epochs']==300 and status['protocol']['min_neural_epochs']==15
 assert status['markers']['operational_writes']==0 and status['markers']['production_eligible'] is False
 serialized=json.dumps(status)
 assert str(plan['cache']) not in serialized
 assert not _keys(status)&{'cache_root','readiness','source_rows','source_refs','files','coef_','state_dict','value_raw'}
 assert study.list_studies()['studies'][0]['study_id']==status['study_id']


@pytest.mark.parametrize('change', ['sha','performance','count','not_ready','membership','duplicate','insufficient_train','insufficient_validation','insufficient_test'])
def test_register_rejects_unfrozen_or_unready_membership(plan,change):
 spec,ready=copy.deepcopy(plan['spec']),copy.deepcopy(plan['ready'])
 if change=='sha':spec['input_spacing_seconds']=1200
 elif change=='performance':ready['performance_evaluated']=True
 elif change=='count':ready['cohorts'].pop()
 elif change=='not_ready':ready['cohorts'][0]['availability_status']='INSUFFICIENT_TEST'
 elif change=='membership':ready['cohorts'][0]['choice_id']='f'*64
 elif change=='duplicate':ready['cohorts'][0]=copy.deepcopy(ready['cohorts'][1])
 elif change.startswith('insufficient_'):ready['cohorts'][0]['split_counts'][change.split('_',1)[1].upper()]=1
 with pytest.raises(lab.LabError):study.register(spec,ready,plan['cache'])
 assert not study.ROOT.exists()


@pytest.mark.parametrize('change',['foreign_source','foreign_item','reused_choice','previous_exposed_month'])
def test_register_semantic_grid_checks_are_not_replaced_by_a_self_consistent_hash(plan,change):
 spec,ready=copy.deepcopy(plan['spec']),copy.deepcopy(plan['ready']);choice=spec['cohorts'][0]['choice']
 if change=='foreign_source':choice['source']='OTHER_SOURCE'
 elif change=='foreign_item':choice['item']='TIDE_LEVEL_LASER'
 elif change=='reused_choice':choice['choice_id']=spec['cohorts'][1]['choice']['choice_id']
 else:choice['month']='2026-07'
 spec['spec_sha256']=lab.digest({k:v for k,v in spec.items() if k!='spec_sha256'});ready['spec_sha256']=spec['spec_sha256']
 with pytest.raises(lab.LabError):study.register(spec,ready,plan['cache'])
 assert not study.ROOT.exists()


def test_get_completed_metadata_is_read_only_and_never_exposes_matrices_or_weights(plan):
 f=succeeded(plan);before={str(p):lab._hash(p) for p in study.ROOT.rglob('*') if p.is_file()}
 result=study.get(f['status']['study_id'])
 assert result['report']['test_winner_reselected'] is False and result['selector']['test_outcomes_used'] is False
 assert str(f['folder']) not in json.dumps(result)
 assert not _keys(result)&{'actual','predictions','cache_root','source_refs','source_rows','coef_','intercept_','state_dict','files'}
 assert before=={str(p):lab._hash(p) for p in study.ROOT.rglob('*') if p.is_file()}


def test_capability_comparison_is_exact_horizon_slice_and_bounded(plan):
 f=succeeded(plan);result=compare(f,limit=2)
 assert result['total_rows']==80 and result['returned_rows']==2 and result['horizon_minutes']==60
 assert result['clock_basis']=='NATIVE_SOURCE_CLOCK_UNVERIFIED_TIMEZONE' and result['unit'] is None
 index=f['status']['protocol']['horizons_minutes'].index(60)
 assert [r['actual'] for r in result['rows']]==f['arrays'][:2,index].tolist()
 for row in result['rows']:
  assert datetime.fromisoformat(row['target_time'])-datetime.fromisoformat(row['origin_time'])==timedelta(minutes=60)
  assert set(row['predictions'])=={m['model_id'] for m in study.MODEL_SPECS}
 assert not _keys(result)&{'source_refs','source_rows','files','path','coef_','state_dict'}


def test_stale_report_is_rejected_before_opening_forecast_matrices(plan,monkeypatch):
 f=succeeded(plan)
 def forbidden(*args,**kwargs):raise AssertionError('Stale scope attempted matrix access')
 monkeypatch.setattr(np,'load',forbidden)
 with pytest.raises(lab.LabError,match='STUDY_REPORT_STALE'):compare(f,expected_report_sha256='0'*64)


@pytest.mark.parametrize('change',['token','cross_session','expired'])
def test_invalid_or_expired_capability_cannot_read_pairs(plan,change):
 f=succeeded(plan);session=f['session']
 if change=='token':session['lab_token']='prediction-lab-invalid'
 elif change=='cross_session':session['lab_token']=lab.create_session()['lab_token']
 else:
  path=lab._path(session['lab_id'],'session.json');record=lab._read(path);record['expires_at']='2020-01-01T00:00:00+00:00';lab._save(path,record)
 with pytest.raises(lab.LabError) as caught:compare(f)
 assert caught.value.status==401


@pytest.mark.parametrize('change',['matrix','pairs','report','selector'])
def test_tampered_saved_artifact_or_report_is_rejected(plan,change):
 f=succeeded(plan)
 path=f['folder']/f['cohort']/('test-arrays.npz' if change=='matrix' else 'test-pairs.json') if change in {'matrix','pairs'} else f['folder']/(change+'.json')
 with path.open('ab') as stream:stream.write(b'CORRUPTED_FIXTURE')
 with pytest.raises(lab.LabError):compare(f)


@pytest.mark.parametrize('field,value',[('cohort_id','../escape'),('cohort_id','DT_9999-2025-01'),('horizon_minutes',2),('limit',0),('limit',2001),('limit',True)])
def test_comparison_scope_and_limits_are_rejected(plan,field,value):
 f=succeeded(plan)
 with pytest.raises(lab.LabError):compare(f,**{field:value})


@pytest.mark.parametrize('target',['study_folder','cohort_folder','status','matrix','pairs','report','selector'])
def test_reparse_paths_are_rejected_even_with_matching_hash_content(plan,monkeypatch,target):
 f=succeeded(plan);paths={'study_folder':f['folder'],'cohort_folder':f['folder']/f['cohort'],'status':f['folder']/'status.json','matrix':f['folder']/f['cohort']/'test-arrays.npz','pairs':f['folder']/f['cohort']/'test-pairs.json','report':f['folder']/'report.json','selector':f['folder']/'selector.json'}
 blocked=paths[target].absolute();original=Path.is_symlink
 # Windows junction/symlink detection is represented by a deterministic kernel
 # predicate fixture, avoiding machine-dependent Developer Mode privileges.
 monkeypatch.setattr(Path,'is_symlink',lambda self:self.absolute()==blocked or original(self))
 with pytest.raises(lab.LabError,match='REPARSE|PATH'):compare(f)


def test_failed_prepare_does_not_leak_private_error_and_never_calls_trainer(plan,monkeypatch):
 status=registered(plan);canary='PRIVATE_SOURCE_PATH_CANARY_723'
 from app.ml import prediction_adapters
 def forbidden(*args,**kwargs):raise AssertionError('Boundary fixture attempted model training')
 def bad_prepare(*args,**kwargs):raise FileNotFoundError(canary)
 monkeypatch.setattr(data,'prepare_window',bad_prepare);monkeypatch.setattr(prediction_adapters,'fit_model',forbidden)
 with pytest.raises(FileNotFoundError):study.run(status['study_id'])
 public=study.get(status['study_id'])
 assert public['status']=='FAILED' and canary not in json.dumps(public)
 assert 'message' not in public['error'] and public['error']['type']=='FileNotFoundError'


@pytest.mark.parametrize('predicate',['is_symlink','is_junction'])
def test_research_source_file_reparse_is_rejected_before_any_model_fit(plan,monkeypatch,predicate):
 status=registered(plan);raw=plan['tmp']/'fixture-source.bin';raw.write_bytes(b'ISOLATED_SOURCE_ONLY')
 manifest=plan['tmp']/'fixture-manifest.json';manifest.write_text('{}')
 descriptor=dict(path=str(raw),sha256=lab._hash(raw),bytes=raw.stat().st_size,manifest_path=str(manifest),manifest_sha256=lab._hash(manifest))
 original=getattr(Path,predicate,lambda self:False)
 monkeypatch.setattr(Path,predicate,lambda self:self.absolute()==raw.absolute() or original(self),raising=False)
 def prepare(*args,**kwargs):
  data._verify_files([descriptor])
  raise AssertionError('A source reparse fixture was incorrectly accepted')
 from app.ml import prediction_adapters
 def no_fit(*args,**kwargs):raise AssertionError('Source reparse reached a model trainer')
 monkeypatch.setattr(data,'prepare_window',prepare);monkeypatch.setattr(prediction_adapters,'fit_model',no_fit)
 with pytest.raises(ValueError,match='REPARSE'):study.run(status['study_id'])
 assert study.get(status['study_id'])['status']=='FAILED'


def test_all_validation_is_read_and_selector_frozen_before_any_test_outcome_open(plan,monkeypatch):
 status=registered(plan);folder=study._folder(status['study_id']);observed=[]
 from app.services import forecast_study_evaluation as evaluation
 from app.ml import prediction_adapters
 for c in status['cohorts']:
  directory=folder/c['cohort_id'];directory.mkdir()
  for name,split in [('validation.json','VALIDATION'),('test.json','TEST')]:study._save(directory/name,dict(cohort_id=c['cohort_id'],split=split,synthetic_state_fixture_only=True),immutable=True)
  vf=dict(name='validation.json',sha256=study._hash(directory/'validation.json'));tf=dict(name='test.json',sha256=study._hash(directory/'test.json'))
  study._save(directory/'trained.json',dict(summary=c,files=[vf],artifacts={},training={},synthetic_state_fixture_only=True),immutable=True)
  study._save(directory/'complete.json',dict(summary=c,files=[vf,tf],artifacts={},synthetic_state_fixture_only=True),immutable=True)
 def no_fit(*args,**kwargs):raise AssertionError('Phase-boundary fixture attempted fitting/loading source data')
 monkeypatch.setattr(data,'prepare_window',no_fit);monkeypatch.setattr(prediction_adapters,'fit_model',no_fit);monkeypatch.setattr(prediction_adapters,'load_model',no_fit)
 selector=dict(synthetic_state_fixture_only=True,test_outcomes_used=False)
 def freeze(packets,protocol):
  assert len(packets)==12 and all(p['split']=='VALIDATION' for p in packets)
  observed.append('ALL_VALIDATION_FROZEN');return selector
 original=study._read
 def read_checked(path):
  if Path(path).name=='test.json':
   assert observed and observed[0]=='ALL_VALIDATION_FROZEN'
   assert original(folder/'selector.json')==selector
   assert original(folder/'status.json')['phase']=='INDEPENDENT_TEST'
   observed.append('TEST_OUTCOME_OPEN')
  return original(path)
 def evaluate(packets,frozen,protocol):
  assert len(packets)==12 and all(p['split']=='TEST' for p in packets) and frozen==selector
  raise ValueError('STOP_BEFORE_ANY_PERFORMANCE_CALCULATION')
 monkeypatch.setattr(evaluation,'freeze_validation_selection',freeze);monkeypatch.setattr(evaluation,'evaluate_test',evaluate);monkeypatch.setattr(study,'_read',read_checked)
 with pytest.raises(ValueError,match='STOP_BEFORE_ANY_PERFORMANCE'):study.run(status['study_id'])
 assert observed.count('TEST_OUTCOME_OPEN')==12


def test_router_study_get_is_local_read_only_and_compare_requires_isolated_capability(plan,monkeypatch):
 f=succeeded(plan);sid=f['status']['study_id'];session=f['session'];base='/api/prediction-lab'
 monkeypatch.setattr(routes.settings,'PREDICTION_LAB_ENABLED',True);monkeypatch.setattr(routes.settings,'ENVIRONMENT','test')
 app=FastAPI();app.include_router(routes.router);client=TestClient(app)
 assert client.get(base+'/studies').status_code==200
 response=client.get(base+'/studies/'+sid);assert response.status_code==200 and response.headers['cache-control']=='no-store'
 assert client.get(base+'/studies/'+sid+'?token=secret').status_code==422
 assert client.post(base+'/studies',json={'train':True}).status_code==405
 assert client.post(base+'/studies/'+sid+'/run',json={}).status_code==404
 path=base+'/sessions/'+session['lab_id']+'/studies/'+sid+'/compare'
 body=dict(expected_report_sha256=f['status']['report_sha256'],cohort_id=f['cohort'],horizon_minutes=60,limit=2)
 assert client.post(path,json=body).status_code==401
 headers={'X-Prediction-Lab-Token':session['lab_token']}
 assert client.post(path,json=body,headers=headers).status_code==200
 assert client.post(path,json={**body,'train':True},headers=headers).status_code==422
 assert client.post(path,json={**body,'horizon_minutes':True},headers=headers).status_code==422
 assert client.post(path,json=body,headers={**headers,'Authorization':'Bearer operator'}).status_code==401
 assert client.get(base+'/studies/'+sid,headers={'Cookie':'operator=session'}).status_code==401
 assert client.get(base+'/studies',headers={'Origin':'https://attacker.example'}).status_code==403
 assert TestClient(app,client=('198.51.100.20',51000)).get(base+'/studies').status_code==404
 monkeypatch.setattr(routes.settings,'ENVIRONMENT','production')
 assert client.get(base+'/studies').status_code==404
