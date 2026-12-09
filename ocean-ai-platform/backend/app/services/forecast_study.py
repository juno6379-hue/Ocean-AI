"""Reproducible multi-station/season development study; no operational writes.

Plans and all candidate settings are frozen before fitting. API access is read
only except a capability-scoped paired comparison; training is an explicit local
research command so source eligibility cannot be changed from a browser form.
"""
from datetime import datetime,timezone
from pathlib import Path
import hashlib,json,os,re,time
import numpy as np
from app.services import prediction_lab as lab

ROOT=Path(os.getenv('PREDICTION_STUDY_ROOT',r'D:\AI_Observation\outputs\forecast-studies'))
VERSION='seasonal-forecast-study-1'
ID=re.compile(r'^study-[0-9a-f]{20}$')
MODEL_SPECS=[dict(model_id='Persistence',family='Persistence',role='BASELINE',parameters={}),
 dict(model_id='SeasonalNaive',family='SeasonalNaive',role='BASELINE',parameters={}),
 *[dict(model_id='Ridge-a'+format(a,'g'),family='Ridge',role='TRAINED',parameters={'alpha':a}) for a in (.1,1.,10.)],
 dict(model_id='LSTM',family='LSTM',role='NEURAL',parameters={'hidden_size':32,'batch_size':128}),
 dict(model_id='iTransformer',family='iTransformer',role='NEURAL',parameters={'hidden_size':32,'batch_size':128,'n_heads':4,'n_layers':1})]


def _safe_path(path):
 path=Path(path).absolute();root=ROOT.absolute()
 if not path.resolve().is_relative_to(root.resolve()):raise lab.LabError('STUDY_PATH_INVALID',422)
 for parent in [path,*path.parents]:
  if parent.is_symlink() or getattr(parent,'is_junction',lambda:False)():raise lab.LabError('STUDY_REPARSE_REJECTED')
 return path


def _folder(study_id):
 if not ID.fullmatch(str(study_id)):raise lab.LabError('STUDY_ID_INVALID',422)
 root=ROOT.absolute()
 for p in [root,*root.parents]:
  if p.is_symlink() or getattr(p,'is_junction',lambda:False)():raise lab.LabError('STUDY_REPARSE_REJECTED')
 folder=root/study_id
 if not folder.resolve().is_relative_to(root.resolve()):raise lab.LabError('STUDY_PATH_INVALID',422)
 for p in [folder,*folder.parents]:
  if p.is_symlink() or getattr(p,'is_junction',lambda:False)():raise lab.LabError('STUDY_REPARSE_REJECTED')
  if p==root:break
 return folder


def _read(path):
 try:
  envelope=json.loads(_safe_path(path).read_bytes());body=envelope['payload']
  if envelope['sha256']!=lab.digest(body):raise lab.LabError('STUDY_RECORD_HASH_MISMATCH')
  return body
 except lab.LabError:raise
 except (ValueError,KeyError,OSError,TypeError):raise lab.LabError('STUDY_RECORD_UNAVAILABLE',404) from None


def _save(path,body,immutable=False):
 lab._write(_safe_path(path),dict(payload=body,sha256=lab.digest(body)),immutable=immutable)


def _hash(path):
 with _safe_path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


TRAINING_OPTIONS=dict(min_epochs=15,patience=10,learning_rate=.001,lr_patience=4,lr_factor=.5,
 min_learning_rate=1e-5,min_delta=1e-7,weight_decay=0.,gradient_clip_norm=1.)


def protocol(data_spec):
 from app.services.forecast_study_evaluation import build_evaluation_protocol
 return build_evaluation_protocol(model_specs=MODEL_SPECS,horizons_minutes=data_spec['horizons_minutes'],
  allowed_months=sorted({c['choice']['month'] for c in data_spec['cohorts']}),
  origin_stride_minutes=data_spec['origin_stride_minutes'],history_minutes=data_spec['history_span_minutes'],
  input_spacing_seconds=data_spec['input_spacing_seconds'],lookback_steps=data_spec['lookback_steps'],
  min_neural_epochs=15,max_neural_epochs=300)


def register(data_spec,readiness,cache_root):
 """Freeze all inputs, settings, resource policy before any predictions exist."""
 if data_spec.get('spec_sha256')!=lab.digest({k:v for k,v in data_spec.items() if k!='spec_sha256'}):
  raise lab.LabError('STUDY_SPEC_HASH_MISMATCH',422)
 if data_spec.get('performance_evaluated_at_freeze') is not False or len(data_spec.get('cohorts',[]))!=12:
  raise lab.LabError('STUDY_PREFLIGHT_SCOPE_INVALID',422)
 frozen_choices=[c['choice'] for c in data_spec['cohorts']]
 months={'2025-01','2025-04','2025-07','2025-10'};stations={c['station'] for c in frozen_choices}
 if (len(stations)!=3 or len({c['choice_id'] for c in frozen_choices})!=12
     or {(c['station'],c['month']) for c in frozen_choices}!={(s,m) for s in stations for m in months}
     or any(not re.fullmatch(r'DT_[0-9]{4}',c['station']) or not re.fullmatch(r'[0-9a-f]{64}',c['choice_id'])
       or c['source']!='GR_OBS_ST' or c['item']!='TIDE_LEVEL_VEGA' for c in frozen_choices)):
  raise lab.LabError('STUDY_COMPLETE_UNIQUE_GRID_REQUIRED',422)
 if readiness['spec_sha256']!=data_spec['spec_sha256'] or readiness.get('performance_evaluated') is not False:
  raise lab.LabError('STUDY_PREFLIGHT_SCOPE_INVALID',422)
 if len(readiness['cohorts'])!=12 or any(c['availability_status']!='READY' for c in readiness['cohorts']):
  raise lab.LabError('STUDY_ALL_TWELVE_COHORTS_REQUIRED',422)
 expected={(c['choice']['station'],c['choice']['month'],c['choice']['choice_id']) for c in data_spec['cohorts']}
 actual={(c['station'],c['month'],c['choice_id']) for c in readiness['cohorts']}
 if actual!=expected:raise lab.LabError('STUDY_PREFLIGHT_MEMBERSHIP_CHANGED',422)
 if any(type(c['split_counts'].get(k)) is not int or c['split_counts'][k]<minimum
     for c in readiness['cohorts'] for k,minimum in [('TRAIN',60),('VALIDATION',72),('TEST',72)]):
  raise lab.LabError('STUDY_SPLIT_ORIGINS_INSUFFICIENT',422)
 plan=dict(schema_version=VERSION,data_spec=data_spec,readiness=readiness,cache_root=str(Path(cache_root).resolve()),protocol=protocol(data_spec),training_options=TRAINING_OPTIONS)
 plan_sha=lab.digest(plan);study_id='study-'+plan_sha[:20];folder=_folder(study_id)
 _save(folder/'plan.json',plan,immutable=True)
 status_path=folder/'status.json'
 if not status_path.exists():
  _save(status_path,dict(schema_version=VERSION,study_id=study_id,plan_sha256=plan_sha,status='PLANNED',created_at=lab.now(),
   completed_cohorts=0,total_cohorts=12,models_per_cohort=7,model_specifications=MODEL_SPECS,
   protocol=plan['protocol'],training_options=plan['training_options'],generalization_scope='REPEATED_LOCAL_FITS_NOT_UNSEEN_STATION_GENERALIZATION',data_spec_sha256=data_spec['spec_sha256'],source='ACTUAL',markers=lab.markers(),
   cohorts=[dict(cohort_id=c['station']+'-'+c['month'],station=c['station'],month=c['month'],
     split_counts=c['split_counts'],dataset_sha256=c['dataset_sha256'],availability_status=c['availability_status'],status='PENDING') for c in readiness['cohorts']]))
 return get(study_id)


def _update(folder,**values):
 value=_read(folder/'status.json');value.update(updated_at=lab.now(),**values);_save(folder/'status.json',value)


def _packet(cohort,prepared,split,predictions,training):
 indices=np.asarray(prepared['splits'][split],dtype=int);members=[prepared['membership'][i] for i in indices]
 choice=cohort['choice'];grain=choice['grain'];month=choice['month']
 return dict(cohort_id=choice['station']+'-'+month,kind='TIDE',station=choice['station'],
  season={'01':'WINTER','04':'SPRING','07':'SUMMER','10':'AUTUMN'}[month[-2:]],seed=20261209,split=split,
  source=dict(source_group=choice['source'],station_code=choice['station'],item_code=choice['item'],month=month,**grain),
  dimensions=1,horizons_minutes=prepared['metadata']['horizons_minutes'],origin_times=[m['origin_time'] for m in members],
  target_times=[m['target_times'] for m in members],pair_ids=[m['pair_id'] for m in members],
  actual=prepared['y'][indices].tolist(),predictions={mid:pred[indices].tolist() for mid,pred in predictions.items()},
  persistence=prepared['persistence'][indices].tolist(),seasonal_naive=prepared['seasonal_x'][indices].tolist(),
  split_boundaries=prepared['metadata']['split_boundaries'],training=training,
  provenance=dict(dataset_sha256=prepared['metadata']['dataset_sha256'],spec_sha256=prepared['metadata']['spec_sha256'],
   input_spacing_seconds=prepared['metadata']['input_spacing_seconds'],history_span_minutes=prepared['metadata']['history_span_minutes'],
   origin_stride_minutes=prepared['metadata']['origin_stride_minutes'],unit=None,unit_approved=False,
   physical_sensor_continuity_confirmed=False,source_qc_interpreted=False))


def run(study_id):
 """Fit all cohorts and freeze local selectors BEFORE opening TEST predictions."""
 from app.services.forecast_study_data import prepare_window
 from app.services.forecast_study_evaluation import freeze_validation_selection,evaluate_test
 from app.ml.prediction_adapters import fit_model,load_model
 folder=_folder(study_id);plan=_read(folder/'plan.json');status=get(study_id)
 if status['status']=='SUCCEEDED':return status
 if status['status']=='RUNNING':raise lab.LabError('STUDY_ALREADY_RUNNING')
 _update(folder,status='RUNNING',phase='TRAIN_AND_VALIDATION',started_at=lab.now(),error=None)
 validations=[];tests=[];public_cohorts=[];p=plan['protocol']
 def prepare(cohort):
  choice=cohort['choice'];prepared=prepare_window(plan['data_spec'],choice['choice_id'],plan['cache_root'])
  frozen=next(c for c in plan['readiness']['cohorts'] if c['choice_id']==choice['choice_id'])
  if prepared['metadata']['availability_status']!='READY' or prepared['metadata']['dataset_sha256']!=frozen['dataset_sha256']:
   raise lab.LabError('STUDY_FROZEN_DATASET_CHANGED')
  return prepared
 def verify_files(directory,files):
  for descriptor in files:
   if _hash(directory/descriptor['name'])!=descriptor['sha256']:raise lab.LabError('STUDY_COMPLETED_ARTIFACT_CHANGED')
 try:
  # Nothing in this phase predicts or computes a metric for TEST.
  for index,cohort in enumerate(plan['data_spec']['cohorts']):
   choice=cohort['choice'];cid=choice['station']+'-'+choice['month'];directory=_safe_path(folder/cid);directory.mkdir(parents=True,exist_ok=True)
   if (directory/'trained.json').exists():
    trained=_read(directory/'trained.json');verify_files(directory,trained['files'])
    validations.append(_read(directory/'validation.json'));public_cohorts.append(trained['summary']);continue
   prepared=prepare(cohort);train=np.asarray(prepared['splits']['TRAIN'],dtype=int);val=np.asarray(prepared['splits']['VALIDATION'],dtype=int)
   y=prepared['y'];predictions={};training={};artifacts={};candidates=[]
   for model_index,model in enumerate(p['model_specs']):
    mid=model['model_id'];family=model['family'];x=prepared['seasonal_x'] if family=='SeasonalNaive' else prepared['x']
    filename='model-'+hashlib.sha256(mid.encode()).hexdigest()[:16]+'.artifact'
    config=dict(observation_dimensions=1,target_dimensions=y.shape[1],lookback_steps=p['lookback_steps'],cadence_seconds=60,
     input_spacing_seconds=p['input_spacing_seconds'],horizons_minutes=p['horizons_minutes'],seed=20261209,device='cpu',
     parameters=model['parameters'],seasonal_auxiliary=family=='SeasonalNaive',x_validation=x[val],y_validation=y[val],
     training_profile='SEASONAL_STUDY_V1' if model['role']=='NEURAL' else 'DEFAULT',epochs=p['max_neural_epochs'],training_options=plan['training_options'])
    def callback(event):
     safe={k:v for k,v in event.items() if isinstance(v,(str,int,float,bool,type(None)))}
     _update(folder,current_cohort=cid,current_model=mid,model_index=model_index,completed_cohorts=index,training=safe)
    _update(folder,current_cohort=cid,current_model=mid,model_index=model_index,completed_cohorts=index,training={})
    begin=time.perf_counter();fitted=fit_model(family,x[train],y[train],config,progress_callback=callback)
    receipt=fitted.save_artifact(directory/filename);restored=load_model(receipt['path'],expected_sha256=receipt['sha256'])
    summary=fitted.fit_summary
    if model['role']=='NEURAL' and (summary['actual_epochs']<p['min_neural_epochs'] or summary.get('stop_reason')=='BUDGET_STOP'):
     raise lab.LabError('STUDY_TRAINING_PROTOCOL_NOT_COMPLETED')
    prediction=np.full(y.shape,np.nan);prediction[val]=restored.predict(x[val])
    np.testing.assert_allclose(restored.predict(x[val[:3]]),fitted.predict(x[val[:3]]),rtol=1e-6,atol=1e-6)
    predictions[mid]=prediction;artifacts[mid]=dict(name=filename,sha256=receipt['sha256'],bytes=receipt['bytes'])
    training[mid]=dict(seed=20261209,checkpoint_sha256=receipt['sha256'],preprocessing_fit='TRAIN_ONLY',
     actual_epochs=summary.get('actual_epochs',0),best_epoch=summary.get('best_epoch',0),
     checkpoint_selection='VALIDATION_ONLY' if model['role']=='NEURAL' else 'TRAIN_FIT_NO_EPOCH_SELECTION')
    candidates.append(dict(model_id=mid,family=family,parameters=model['parameters'],wall_seconds=time.perf_counter()-begin,
     artifact_sha256=receipt['sha256'],training_summary=summary,runtime=fitted.runtime))
   packet=_packet(cohort,prepared,'VALIDATION',predictions,training);_save(directory/'validation.json',packet,immutable=True)
   summary=dict(cohort_id=cid,station=choice['station'],month=choice['month'],season=packet['season'],status='TRAINED',
    dataset_sha256=prepared['metadata']['dataset_sha256'],split_counts=prepared['metadata']['split_counts'],exclusions=prepared['metadata']['exclusions'],
    input_spacing_seconds=p['input_spacing_seconds'],history_minutes=p['history_minutes'],candidates=candidates)
   files=[dict(name=name,sha256=_hash(directory/name)) for name in ['validation.json',*[a['name'] for a in artifacts.values()]]]
   _save(directory/'trained.json',dict(summary=summary,files=files,artifacts=artifacts,training=training,dataset_receipt=prepared['files']),immutable=True)
   validations.append(packet);public_cohorts.append(summary)
   _update(folder,completed_cohorts=index+1,cohorts=public_cohorts+status['cohorts'][index+1:],training={})
  selector=freeze_validation_selection(validations,p);_save(folder/'selector.json',selector,immutable=True)
  _update(folder,phase='INDEPENDENT_TEST',selector_sha256=lab.digest(selector),evaluated_cohorts=0)
  # TEST is inferred only after every fit and every per-horizon selector is fixed.
  for index,cohort in enumerate(plan['data_spec']['cohorts']):
   choice=cohort['choice'];cid=choice['station']+'-'+choice['month'];directory=folder/cid;trained=_read(directory/'trained.json')
   if (directory/'complete.json').exists():
    complete=_read(directory/'complete.json');verify_files(directory,complete['files'])
    public_cohorts[index]=complete['summary'];tests.append(_read(directory/'test.json'));continue
   prepared=prepare(cohort);indices=np.asarray(prepared['splits']['TEST'],dtype=int);predictions={};arrays={'actual':prepared['y'][indices],
    'persistence':prepared['persistence'][indices],'seasonal':prepared['seasonal_x'][indices]}
   for j,model in enumerate(p['model_specs']):
    descriptor=trained['artifacts'][model['model_id']];verify_files(directory,[descriptor])
    fitted=load_model(directory/descriptor['name'],expected_sha256=descriptor['sha256'])
    x=prepared['seasonal_x'] if model['family']=='SeasonalNaive' else prepared['x']
    prediction=np.full(prepared['y'].shape,np.nan);prediction[indices]=fitted.predict(x[indices]);predictions[model['model_id']]=prediction
    arrays['prediction_'+str(j)]=prediction[indices]
   packet=_packet(cohort,prepared,'TEST',predictions,trained['training']);_save(directory/'test.json',packet,immutable=True)
   array_file=directory/'test-arrays.npz'
   if array_file.exists():
    with np.load(array_file,allow_pickle=False) as saved:
     if set(saved.files)!=set(arrays) or any(not np.array_equal(saved[k],v) for k,v in arrays.items()):raise lab.LabError('STUDY_TEST_ARRAYS_CHANGED')
   else:
    with array_file.open('xb') as stream:np.savez_compressed(stream,**arrays)
   _save(directory/'test-pairs.json',dict(origin_times=packet['origin_times'],target_times=packet['target_times'],pair_ids=packet['pair_ids']),immutable=True)
   files=trained['files']+[dict(name=name,sha256=_hash(directory/name)) for name in ['test.json','test-arrays.npz','test-pairs.json']]
   summary=dict(trained['summary'],status='SUCCEEDED')
   _save(directory/'complete.json',dict(summary=summary,files=files,artifacts=trained['artifacts'],dataset_receipt=prepared['files']),immutable=True)
   tests.append(packet);public_cohorts[index]=summary
   _update(folder,evaluated_cohorts=index+1,cohorts=public_cohorts,current_cohort=cid,training={})
  report=evaluate_test(tests,selector,p);_save(folder/'report.json',report,immutable=True)
  _update(folder,status='SUCCEEDED',phase='SUCCEEDED',completed_cohorts=12,evaluated_cohorts=12,cohorts=public_cohorts,
   finished_at=lab.now(),report_sha256=lab.digest(report),selector_sha256=lab.digest(selector),training={},current_model=None,
   interpretation='REPEATED_LOCAL_CHRONOLOGICAL_EVALUATION_NOT_UNSEEN_STATION_OR_SEASON_GENERALIZATION')
 except Exception as error:
  import traceback
  _save(folder/'failure-private.json',dict(type=type(error).__name__,message=str(error),traceback=traceback.format_exc()))
  _update(folder,status='FAILED',error=dict(type=type(error).__name__,code=error.code if isinstance(error,lab.LabError) else 'STUDY_RESEARCH_RUN_FAILED'),finished_at=lab.now());raise
 return get(study_id)


def list_studies():
 values=[]
 if ROOT.exists():
  for folder in ROOT.glob('study-*'):
   if ID.fullmatch(folder.name):
    try:
     status=_read(_folder(folder.name)/'status.json')
     values.append({k:status.get(k) for k in ('study_id','status','plan_sha256','created_at','updated_at','completed_cohorts','total_cohorts')})
    except lab.LabError:values.append(dict(study_id=folder.name,status='INVALID'))
 return dict(schema_version=VERSION,studies=sorted(values,key=lambda x:x.get('created_at') or '',reverse=True)[:20],markers=lab.markers())


def get(study_id):
 folder=_folder(study_id);status=_read(folder/'status.json')
 if status['status']=='SUCCEEDED':
  report=_read(folder/'report.json');selector=_read(folder/'selector.json')
  if lab.digest(report)!=status['report_sha256'] or lab.digest(selector)!=status['selector_sha256']:
   raise lab.LabError('STUDY_REPORT_CHANGED')
  return dict(**status,report=report,selector=selector)
 return status


def compare(lab_id,token,study_id,expected_report_sha256,cohort_id,horizon_minutes,limit=600):
 lab._session(lab_id,token);status=get(study_id)
 if status['status']!='SUCCEEDED' or status['report_sha256']!=expected_report_sha256:raise lab.LabError('STUDY_REPORT_STALE')
 if cohort_id not in {c['cohort_id'] for c in status['cohorts']} or horizon_minutes not in status['protocol']['horizons_minutes']:
  raise lab.LabError('STUDY_COMPARISON_SCOPE_INVALID',422)
 if type(limit) is not int or not 1<=limit<=2000:raise lab.LabError('STUDY_COMPARISON_LIMIT_INVALID',422)
 folder=_folder(study_id)/cohort_id;complete=_read(folder/'complete.json');pairs=_read(folder/'test-pairs.json')
 for name in ('test-arrays.npz','test-pairs.json'):
  descriptor=next(d for d in complete['files'] if d['name']==name)
  if _hash(folder/name)!=descriptor['sha256']:raise lab.LabError('STUDY_FORECAST_MATRIX_CHANGED')
 index=status['protocol']['horizons_minutes'].index(horizon_minutes);models=status['model_specifications']
 with np.load(_safe_path(folder/'test-arrays.npz'),allow_pickle=False) as saved:
  expected={'actual','persistence','seasonal',*['prediction_'+str(j) for j in range(len(models))]}
  if set(saved.files)!=expected:raise lab.LabError('STUDY_FORECAST_ARRAY_SCHEMA_CHANGED')
  values={key:saved[key] for key in expected}
 shape=(len(pairs['pair_ids']),len(status['protocol']['horizons_minutes']))
 if any(array.shape!=shape or not np.isfinite(array).all() for array in values.values()):
  raise lab.LabError('STUDY_FORECAST_ARRAY_VALUES_INVALID')
 rows=[dict(pair_id=pairs['pair_ids'][i],origin_time=pairs['origin_times'][i],target_time=pairs['target_times'][i][index],
   actual=float(values['actual'][i,index]),persistence=float(values['persistence'][i,index]),seasonal=float(values['seasonal'][i,index]),
   predictions={m['model_id']:float(values['prediction_'+str(j)][i,index]) for j,m in enumerate(models)}) for i in range(min(limit,len(pairs['pair_ids'])))]
 return dict(schema_version=VERSION,study_id=study_id,report_sha256=status['report_sha256'],cohort_id=cohort_id,
  horizon_minutes=horizon_minutes,total_rows=len(pairs['pair_ids']),returned_rows=len(rows),rows=rows,
  clock_basis='NATIVE_SOURCE_CLOCK_UNVERIFIED_TIMEZONE',unit=None,markers=lab.markers())
