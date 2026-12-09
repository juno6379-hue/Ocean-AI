"""Disk-backed development prediction experiments on manifest-verified actual data.

There is no operational DB, model registry, QC approval or production deployment
write in this module. Native source clocks and unknown units remain unchanged.
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta,timezone
from pathlib import Path
from threading import RLock
import hashlib,json,math,os,re,secrets,time
import numpy as np

ROOT=Path(os.getenv('PREDICTION_LAB_ROOT',r'D:\AI_Observation\outputs\prediction-lab'))
VERSION='prediction-lab-1'
LIMITS=dict(max_rows=80000,max_lookback_steps=120,max_horizon_minutes=4320,min_train=60,min_validation=20,min_test=20,max_pending_jobs=4,max_epochs=30,max_model_families=18,max_feature_values=12000000)
HORIZONS=[1,10,30,60,180,360,720,1440,2880,4320]
_LOCK=RLock()
_EXECUTOR=ThreadPoolExecutor(max_workers=1,thread_name_prefix='actual-prediction-lab')
_JOBS={}
_LAB=re.compile(r'^plab-[0-9a-f]{32}$')
_RUN=re.compile(r'^run-[0-9a-f]{32}$')
_SHA=re.compile(r'^[0-9a-f]{64}$')
_KEY=re.compile(r'^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$')


class LabError(ValueError):
    def __init__(self,code,status=409):self.code,self.status=code,status;super().__init__(code)


def markers():
    return dict(source='ACTUAL',is_sample=False,development_only=True,production_eligible=False,
                operational_writes=0,model_registry_writes=0,final_qc_writes=0,training_queue_writes=0)


def canonical(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf8')
def digest(value):return hashlib.sha256(canonical(value)).hexdigest()
def now():return datetime.now(timezone.utc).isoformat()


def _hash(path):
    result=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(4*1024*1024),b''):result.update(block)
    return result.hexdigest()


def _path(*parts):
    for parent in [ROOT.absolute(),*ROOT.absolute().parents]:
        if parent.is_symlink() or getattr(parent,'is_junction',lambda:False)():raise LabError('LAB_REPARSE_REJECTED')
    root=ROOT.resolve();path=root.joinpath(*parts)
    if not path.resolve().is_relative_to(root):raise LabError('LAB_PATH_INVALID',422)
    for parent in [path,*path.parents]:
        if parent.is_symlink() or getattr(parent,'is_junction',lambda:False)():raise LabError('LAB_REPARSE_REJECTED')
        if parent==root:break
    return path


def _write(path,value,immutable=False):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    raw=canonical(value)
    if immutable:
        if path.exists():
            if path.read_bytes()!=raw:raise LabError('LAB_IMMUTABLE_FILE_CHANGED')
        else:
            with path.open('xb') as stream:stream.write(raw)
    else:
        temp=path.with_name(path.name+'.tmp-'+secrets.token_hex(4));temp.write_bytes(raw);temp.replace(path)
    return hashlib.sha256(raw).hexdigest()


def _save(path,payload):return _write(path,dict(payload=payload,sha256=digest(payload)))


def _read(path):
    try:
        obj=json.loads(Path(path).read_bytes());payload=obj['payload']
        if obj['sha256']!=digest(payload):raise LabError('LAB_RECORD_INTEGRITY_FAILED')
        return payload
    except LabError:raise
    except (OSError,ValueError,KeyError,TypeError):raise LabError('LAB_RECORD_UNAVAILABLE',404) from None


def _native(value):
    if not isinstance(value,str):raise LabError('NATIVE_CLOCK_REQUIRED',422)
    try:result=datetime.fromisoformat(value)
    except ValueError:raise LabError('NATIVE_CLOCK_INVALID',422) from None
    if result.tzinfo is not None:raise LabError('NATIVE_CLOCK_OFFSET_NOT_ACCEPTED',422)
    return result


def _clock(value):return value.isoformat(sep=' ')


def _catalog(month=None):
    from app.services import prediction_lab_data as data
    result=data.catalog(month=month)
    if not isinstance(result,dict) or not isinstance(result.get('choices'),list):raise LabError('LAB_CATALOG_INVALID',503)
    if not _SHA.fullmatch(str(result.get('catalog_sha256',''))):result={**result,'catalog_sha256':digest(result)}
    return result


def context(month=None):
    from app.ml.prediction_adapters import available_models
    result=_catalog(month or '2026-07')
    choices=[]
    for choice in result['choices']:
        value=dict(choice)
        if not value.get('default_config'):
            try:
                start=_native(value['available_start']);end=_native(value['available_end'])+timedelta(minutes=1)
                total=end-start
                a=(start+total*.6).replace(second=0,microsecond=0);b=(start+total*.8).replace(second=0,microsecond=0)
                value['default_config']=dict(start=_clock(start),end=_clock(end),train_end=_clock(a),validation_end=_clock(b),lookback_steps=12,horizon_minutes=60,alphas=[.1,1.,10.],current_encoding='RAW_SCALAR')
            except (LabError,KeyError,TypeError):pass
        choices.append(value)
    try:
        import torch
        gpu=bool(torch.cuda.is_available())
    except ImportError:gpu=False
    return {**result,'schema_version':'prediction-lab-context-1','choices':choices,'methods':[m for m in available_models() if m.get('task')=='FORECASTING'],'limits':LIMITS,'markers':markers(),
            'devices':[dict(id='CPU',status='AVAILABLE'),dict(id='GPU',status='AVAILABLE' if gpu else 'BLOCKED',reason=None if gpu else 'CUDA_NOT_AVAILABLE')],
            'horizons_minutes':HORIZONS,'split_policy':'FIXED_CHRONOLOGICAL_COMMON_ORIGINS_ALL_TARGETS_IN_SAME_SPLIT','selection_policy':'VALIDATION_ONLY','end_boundary':'EXCLUSIVE'}


def create_session():
    from app.services.prediction_lab_lifecycle import active_session_limit
    with _LOCK:
        maximum = active_session_limit()
        root=_path();root.mkdir(parents=True,exist_ok=True)
        active=0
        for file in root.glob('plab-*/session.json'):
            try:active+=datetime.fromisoformat(_read(file)['expires_at'])>datetime.now(timezone.utc)
            except (LabError,ValueError,KeyError):continue
        if active>=maximum:raise LabError('LAB_SESSION_LIMIT',429)
        lab_id='plab-'+secrets.token_hex(16);token='prediction-lab-'+secrets.token_urlsafe(32)
        payload=dict(schema_version=VERSION,lab_id=lab_id,token_sha256=hashlib.sha256(token.encode()).hexdigest(),created_at=now(),expires_at=(datetime.now(timezone.utc)+timedelta(hours=24)).isoformat(),revision=1,runs=[],requests={})
        _save(_path(lab_id,'session.json'),payload)
        return dict(lab_id=lab_id,lab_token=token,session_revision=1,expires_at=payload['expires_at'],markers=markers())


def _session(lab_id,token):
    if not _LAB.fullmatch(str(lab_id)) or not isinstance(token,str) or not token.startswith('prediction-lab-'):raise LabError('LAB_TOKEN_REQUIRED',401)
    payload=_read(_path(lab_id,'session.json'))
    if not secrets.compare_digest(payload['token_sha256'],hashlib.sha256(token.encode()).hexdigest()):raise LabError('LAB_TOKEN_INVALID',401)
    if datetime.fromisoformat(payload['expires_at'])<=datetime.now(timezone.utc):raise LabError('LAB_SESSION_EXPIRED',401)
    return payload


def _run(lab_id,run_id):
    if not _RUN.fullmatch(str(run_id)):raise LabError('LAB_RUN_NOT_FOUND',404)
    record=_read(_path(lab_id,run_id,'run.json'))
    if record.get('lab_id')!=lab_id or record.get('run_id')!=run_id:raise LabError('LAB_RUN_SCOPE_MISMATCH')
    return record


def _public(record):
    return {key:value for key,value in record.items() if key!='lab_id'}|{'markers':markers()}


def _validate_selection(body):
    if not _KEY.fullmatch(str(body.get('request_key',''))):raise LabError('REQUEST_KEY_INVALID',422)
    if type(body.get('expected_session_revision')) is not int:raise LabError('SESSION_REVISION_REQUIRED',422)
    if not _SHA.fullmatch(str(body.get('catalog_sha256',''))):raise LabError('CATALOG_HASH_REQUIRED',422)
    start,end,a,b=(_native(body.get(key)) for key in ('start','end','train_end','validation_end'))
    if not start<a<b<end or end-start>timedelta(days=32):raise LabError('CHRONOLOGICAL_SPLITS_INVALID',422)
    lookback=body.get('lookback_steps',12)
    horizons=body.get('horizons_minutes',body.get('horizon_minutes',60))
    if type(horizons) is int:horizons=[horizons]
    if type(lookback) is not int or not 2<=lookback<=LIMITS['max_lookback_steps'] or not isinstance(horizons,list) or not 1<=len(horizons)<=10 or any(type(h) is not int or h not in HORIZONS for h in horizons) or len(set(horizons))!=len(horizons):raise LabError('LOOKBACK_OR_HORIZON_INVALID',422)
    alphas=body.get('alphas',[.1,1.,10.])
    if not isinstance(alphas,list) or not 1<=len(alphas)<=4 or any(isinstance(x,bool) or not isinstance(x,(int,float)) or not math.isfinite(x) or x<=0 or x>10000 for x in alphas) or len(set(alphas))!=len(alphas):raise LabError('RIDGE_ALPHAS_INVALID',422)
    encoding=body.get('current_encoding','RAW_SCALAR')
    if encoding not in ('RAW_SCALAR','RAW_POLAR_NUMERIC_DEGREES_CONDITIONAL'):raise LabError('CURRENT_ENCODING_INVALID',422)
    models=body.get('model_ids',['Persistence','Ridge','HistGradientBoosting'])
    if not isinstance(models,list) or not 1<=len(models)<=LIMITS['max_model_families'] or any(not isinstance(x,str) or not re.fullmatch('[A-Za-z][A-Za-z0-9_]{1,50}',x) for x in models) or len(set(models))!=len(models):raise LabError('MODEL_IDS_INVALID',422)
    from app.ml.prediction_adapters import available_models
    available={m.get('model_id',m.get('id')):m for m in available_models() if m.get('task')=='FORECASTING'}
    if any(m not in available for m in models):raise LabError('MODEL_ID_UNKNOWN',422)
    if any(available[m].get('status')!='AVAILABLE' for m in models):raise LabError('MODEL_NOT_AVAILABLE',422)
    # Persistence is always evaluated on the identical rows as an explicit baseline.
    if 'Persistence' not in models:models=['Persistence',*models]
    device=body.get('device','CPU')
    if device not in ('CPU','GPU'):raise LabError('DEVICE_INVALID',422)
    if device=='GPU':
        import torch
        if not torch.cuda.is_available():raise LabError('CUDA_NOT_AVAILABLE',422)
    epochs=body.get('epochs',5)
    if type(epochs) is not int or not 1<=epochs<=LIMITS['max_epochs']:raise LabError('EPOCH_BOUND_INVALID',422)
    parameters=body.get('parameters',{})
    if not isinstance(parameters,dict) or any(k not in models or not isinstance(v,dict) for k,v in parameters.items()) or len(canonical(parameters))>4096:raise LabError('MODEL_PARAMETERS_INVALID',422)
    seasonal=body.get('seasonal_period_minutes',1440)
    if type(seasonal) is not int or not 1<=seasonal<=4320:raise LabError('SEASONAL_PERIOD_INVALID',422)
    return dict(choice_id=body.get('choice_id'),start=_clock(start),end=_clock(end),train_end=_clock(a),validation_end=_clock(b),lookback_steps=lookback,horizon_minutes=max(horizons),horizons_minutes=sorted(horizons),alphas=sorted(float(x) for x in alphas),current_encoding=encoding,model_ids=models,device=device,epochs=epochs,parameters=parameters,seasonal_period_minutes=seasonal)


def create_run(lab_id,token,body):
    selection=_validate_selection(body)
    catalogue=_catalog(body.get('month') or '2026-07')
    if catalogue['catalog_sha256']!=body['catalog_sha256']:raise LabError('LAB_CATALOG_STALE')
    matches=[choice for choice in catalogue['choices'] if choice.get('choice_id')==selection['choice_id']]
    if len(matches)!=1:raise LabError('LAB_CHOICE_NOT_FOUND',422)
    choice=matches[0]
    if choice.get('kind') not in ('TIDE','CURRENT','WATER_TEMP'):raise LabError('LAB_KIND_UNSUPPORTED',422)
    if selection['current_encoding']!='RAW_SCALAR' and (choice['kind']!='CURRENT' or not choice.get('paired_available',choice.get('paired_direction_item'))):raise LabError('CURRENT_PAIR_NOT_AVAILABLE',422)
    selection['choice']=choice;selection['catalog_sha256']=catalogue['catalog_sha256']
    fingerprint=digest(selection)
    with _LOCK:
        session=_session(lab_id,token)
        prior=session['requests'].get(body['request_key'])
        if prior:
            if prior['fingerprint']!=fingerprint:raise LabError('REQUEST_KEY_SCOPE_CONFLICT')
            return {**_public(_run(lab_id,prior['run_id'])),'session_revision':session['revision']}
        if session['revision']!=body['expected_session_revision']:raise LabError('LAB_SELECTION_STALE')
        if any(get_run(lab_id,token,run_id)['status'] in ('QUEUED','RUNNING') for run_id in session['runs']):raise LabError('LAB_RUN_IN_PROGRESS')
        if sum(not job.done() for job in _JOBS.values())>=LIMITS['max_pending_jobs']:raise LabError('LAB_WORKER_QUEUE_FULL',429)
        if len(session['runs'])>=30:raise LabError('LAB_RUN_LIMIT',429)
        run_id='run-'+secrets.token_hex(16)
        record=dict(schema_version=VERSION,lab_id=lab_id,run_id=run_id,status='QUEUED',stage='QUEUED',progress=0,created_at=now(),selection=selection,error=None)
        _save(_path(lab_id,run_id,'run.json'),record)
        session['revision']+=1;session['runs'].append(run_id);session['requests'][body['request_key']]=dict(fingerprint=fingerprint,run_id=run_id)
        _save(_path(lab_id,'session.json'),session)
        _JOBS[(lab_id,run_id)]=_EXECUTOR.submit(_work,lab_id,run_id)
        return {**_public(record),'session_revision':session['revision']}


def _stage(lab_id,run_id,stage,progress,**values):
    with _LOCK:
        record=_run(lab_id,run_id);record.update(status='RUNNING',stage=stage,progress=progress,updated_at=now(),**values)
        _save(_path(lab_id,run_id,'run.json'),record)


def _verify_sources(files):
    if not isinstance(files,list) or not files:raise LabError('SOURCE_FILES_REQUIRED')
    for descriptor in files:
        try:
            path=Path(descriptor['path']);before=path.stat()
            for parent in [path,*path.parents]:
                if parent.is_symlink() or getattr(parent,'is_junction',lambda:False)():raise LabError('LAB_SOURCE_REPARSE_REJECTED')
            if not _SHA.fullmatch(str(descriptor.get('sha256',''))) or not descriptor.get('manifest_path') or not _SHA.fullmatch(str(descriptor.get('manifest_sha256',''))):raise LabError('SOURCE_STRICT_MANIFEST_REQUIRED')
            if _hash(path)!=descriptor['sha256'] or (descriptor.get('bytes') is not None and before.st_size!=descriptor['bytes']):raise LabError('LAB_SOURCE_FILE_CHANGED')
            if before.st_mtime_ns!=path.stat().st_mtime_ns:raise LabError('LAB_SOURCE_FILE_CHANGED')
            if descriptor.get('manifest_path') and _hash(descriptor['manifest_path'])!=descriptor.get('manifest_sha256'):raise LabError('LAB_SOURCE_MANIFEST_CHANGED')
        except LabError:raise
        except (OSError,ValueError,KeyError,TypeError):raise LabError('LAB_SOURCE_UNAVAILABLE') from None


def _number(value):
    if value is None or isinstance(value,bool):return None
    try:result=float(value)
    except (ValueError,TypeError):return None
    return result if math.isfinite(result) else None


def build_dataset(packet,selection):
    """Exact native timestamp targets; every duplicate clock is excluded."""
    choice=packet['choice'];rows=packet['rows'];counts=Counter(raw_rows=len(rows));groups={}
    polar=selection['current_encoding']=='RAW_POLAR_NUMERIC_DEGREES_CONDITIONAL'
    unit=choice.get('unit');components=[dict(key='value',label='원천 유속 숫자값' if choice['kind']=='CURRENT' else '원천 관측 숫자값',unit=unit)]
    if polar:components=[dict(key='math_x',label='조건부 수치 X · 물리 U 아님',unit=unit),dict(key='math_y',label='조건부 수치 Y · 물리 V 아님',unit=unit)]
    for raw in rows:
        try:at=_native(raw.get('observed_at_native'))
        except LabError:counts['invalid_clock']+=1;continue
        if not _native(selection['start'])<=at<_native(selection['end']):counts['outside_window']+=1;continue
        groups.setdefault(at,[]).append(raw)
    clean=[]
    for at,members in sorted(groups.items()):
        if len(members)!=1:counts['duplicate_clock_rows']+=len(members);continue
        raw=members[0]
        if not isinstance(raw.get('row_id'),str) or not raw['row_id'] or not isinstance(raw.get('source_refs'),list) or not raw['source_refs']:raise LabError('EXACT_SOURCE_ROW_MEMBERSHIP_REQUIRED')
        if polar:
            speed,angle=_number(raw.get('speed',raw.get('value'))),_number(raw.get('direction'))
            if speed is None or angle is None:counts['missing_or_invalid_value']+=1;continue
            if speed<0 or not 0<=angle<=360:counts['conditional_polar_range_excluded']+=1;continue
            theta=math.radians(angle);value=[speed*math.cos(theta),speed*math.sin(theta)]
        else:
            scalar=_number(raw.get('value',raw.get('speed')))
            if scalar is None:counts['missing_or_invalid_value']+=1;continue
            value=[scalar]
        clean.append(dict(row_id=raw['row_id'],observed_at_native=_clock(at),value=value,source_refs=raw['source_refs'],direction_source_refs=raw.get('direction_source_refs',[]),raw_value=raw.get('value'),raw_speed=raw.get('speed'),raw_direction=raw.get('direction')))
    if len({row['row_id'] for row in clean})!=len(clean):raise LabError('SOURCE_ROW_ID_REUSED')
    if len(clean)<LIMITS['min_train']+LIMITS['min_validation']+LIMITS['min_test']:raise LabError('INSUFFICIENT_FINITE_SOURCE_ROWS',422)
    times=[_native(row['observed_at_native']) for row in clean]
    # Cadence is an input policy fitted only on TRAIN clocks. TEST gaps cannot
    # change training features, eligibility, or the forecast's time semantics.
    train_end=_native(selection['train_end'])
    deltas=Counter((b-a).total_seconds() for a,b in zip(times,times[1:]) if a<b<train_end)
    if not deltas:raise LabError('INSUFFICIENT_TRAIN_CLOCKS_FOR_CADENCE',422)
    cadence=min(deltas,key=lambda delta:(-deltas[delta],delta))
    if cadence<=0 or cadence>86400:raise LabError('SOURCE_CADENCE_UNSUPPORTED',422)
    for horizon in selection.get('horizons_minutes',[selection['horizon_minutes']]):
        steps=horizon*60/cadence
        if not math.isclose(steps,round(steps),abs_tol=1e-9,rel_tol=0):raise LabError('HORIZON_NOT_EXACT_NATIVE_CADENCE_MULTIPLE',422)
    indices={at:index for index,at in enumerate(times)};breaks=[0]
    for a,b in zip(times,times[1:]):breaks.append(breaks[-1]+int((b-a).total_seconds()!=cadence))
    values=np.asarray([row['value'] for row in clean],dtype=float);examples=[];splits={key:[] for key in ('TRAIN','VALIDATION','TEST')}
    lookback=selection['lookback_steps'];horizons=selection.get('horizons_minutes',[selection['horizon_minutes']]);a,b=_native(selection['train_end']),_native(selection['validation_end'])
    seasonal_required='SeasonalNaive' in selection.get('model_ids',[])
    period=timedelta(minutes=selection.get('seasonal_period_minutes',1440))
    for index,origin in enumerate(times):
        if index<lookback-1:counts['lookback_warmup']+=1;continue
        first=index-lookback+1
        if breaks[index]!=breaks[first]:counts['lookback_gap']+=1;continue
        targets=[origin+timedelta(minutes=h) for h in horizons];target_indices=[indices.get(t) for t in targets]
        if any(i is None for i in target_indices):counts['missing_exact_target']+=1;continue
        if any(breaks[i]!=breaks[index] for i in target_indices):counts['forecast_interval_gap']+=1;continue
        target=max(targets)
        split='TRAIN' if origin<a else 'VALIDATION' if origin<b else 'TEST'
        if (split=='TRAIN' and target>=a) or (split=='VALIDATION' and target>=b):counts['split_boundary_purge']+=1;continue
        seasonal_indices=[]
        if seasonal_required:
            for stamp in targets:
                # Remove enough complete declared periods to stay at/before origin.
                steps=math.ceil((stamp-origin)/period)
                seasonal_stamp=stamp-period*max(1,steps)
                seasonal_indices.append(indices.get(seasonal_stamp))
            if any(i is None or i>index for i in seasonal_indices):counts['missing_causal_seasonal_reference']+=1;continue
        refs=[row['row_id'] for row in clean[first:index+1]]
        membership=dict(origin_time=_clock(origin),target_time=_clock(target),target_times=[_clock(t) for t in targets],horizons_minutes=horizons,feature_row_ids=refs,target_row_ids=[clean[i]['row_id'] for i in target_indices],target_row_id=clean[target_indices[-1]]['row_id'],seasonal_row_ids=[clean[i]['row_id'] for i in seasonal_indices],seasonal_times=[clean[i]['observed_at_native'] for i in seasonal_indices],split=split)
        membership['pair_id']=digest(membership);splits[split].append(len(examples))
        examples.append({**membership,'x':values[first:index+1].reshape(-1).tolist(),'y':values[target_indices].reshape(-1).tolist(),'persistence':np.tile(values[index],len(horizons)).tolist(),'seasonal_x':values[seasonal_indices].reshape(-1).tolist()})
    for key,minimum in [('TRAIN',LIMITS['min_train']),('VALIDATION',LIMITS['min_validation']),('TEST',LIMITS['min_test'])]:
        if len(splits[key])<minimum:raise LabError('INSUFFICIENT_'+key+'_EXACT_HORIZON_PAIRS',422)
    counts['usable_rows']=len(clean);counts['examples']=len(examples)
    if len(examples)*lookback*len(components)>LIMITS['max_feature_values']:raise LabError('FEATURE_MATRIX_BOUND_EXCEEDED_REDUCE_WINDOW_OR_LOOKBACK',422)
    metadata=dict(schema_version='prediction-lab-dataset-2',choice=choice,selection=selection,source_files=packet['files'],rows=len(clean),examples=len(examples),split_counts={key:len(value) for key,value in splits.items()},split_boundaries={key:selection[key] for key in ('start','train_end','validation_end','end')},cadence_seconds=cadence,cadence_minutes=cadence/60,cadence_fit='TRAIN_CLOCKS_ONLY',train_clock_interval_histogram=[dict(seconds=k,count=v) for k,v in sorted(deltas.items())],components=components,horizons_minutes=horizons,output_groups=[dict(horizon_minutes=h,offset=i*len(components),dimensions=len(components)) for i,h in enumerate(horizons)],seasonal_reference_policy='EXACT_TARGET_MINUS_DECLARED_PERIOD_MULTIPLES_AT_OR_BEFORE_ORIGIN' if seasonal_required else None,exclusions=dict(counts),clock_basis=choice.get('clock_basis','NATIVE_UNCONFIRMED'),availability_basis='OBSERVED_NATIVE_CLOCK_ONLY; NO_RECEIVE_AVAILABILITY_ASSERTION',conditional_representation=polar,representation='RAW_NUMERIC_POLAR_MATH_NOT_PHYSICAL_UV' if polar else 'RAW_SCALAR',scaling_policy='TRAIN_ONLY',split_policy='ALL_HORIZONS_SAME_ORIGIN_AND_SAME_PARTITION; PAST_LOOKBACK_ALLOWED')
    snapshot=dict(metadata=metadata,source_rows=clean,membership=examples,splits=splits)
    sha=digest(snapshot);metadata={**metadata,'snapshot_id':'dataset-'+sha[:24],'snapshot_sha256':sha}
    return snapshot,metadata


def metrics(actual,predicted,baseline=None,polar=False,times=None):
    actual,predicted=np.asarray(actual,dtype=float),np.asarray(predicted,dtype=float)
    if actual.shape!=predicted.shape or not actual.size or not np.isfinite(actual).all() or not np.isfinite(predicted).all():raise LabError('EVALUATION_PREDICTION_INVALID')
    error=predicted-actual;variance=np.square(actual-actual.mean(axis=0)).sum(axis=0)
    r2=[float(1-np.square(error[:,i]).sum()/variance[i]) if variance[i]>0 else None for i in range(actual.shape[1])]
    result=dict(count=len(actual),mae=float(np.abs(error).mean()),rmse=float(np.sqrt(np.square(error).mean())),bias=float(error.mean()),r2=float(np.mean([v for v in r2 if v is not None])) if any(v is not None for v in r2) else None,r2_reason=None if all(v is not None for v in r2) else 'CONSTANT_TARGET_COMPONENT',component_metrics=[dict(mae=float(np.abs(error[:,i]).mean()),rmse=float(np.sqrt(np.square(error[:,i]).mean())),bias=float(error[:,i].mean()),r2=r2[i]) for i in range(actual.shape[1])])
    # Descriptive TEST-tail metrics do not participate in threshold or selection fitting.
    tail=np.any((actual<=np.quantile(actual,.05,axis=0))|(actual>=np.quantile(actual,.95,axis=0)),axis=1)
    result['extremes']=dict(basis='DESCRIPTIVE_EVALUATION_5_95_PERCENTILE_ONLY',count=int(tail.sum()),mae=float(np.abs(error[tail]).mean()) if tail.any() else None,rmse=float(np.sqrt(np.square(error[tail]).mean())) if tail.any() else None)
    result['threshold_events']=dict(status='NOT_EVALUATED',reason='APPROVED_DOMAIN_EVENT_THRESHOLD_NOT_PROVIDED')
    result['peak_timing']=dict(status='NOT_EVALUATED',reason='TARGET_CLOCKS_NOT_PROVIDED')
    result['local_high_low_event_timing']=dict(status='NOT_EVALUATED',reason='LOCAL_EXTREMA_MATCHING_EVENT_DEFINITION_NOT_PROVIDED')
    if times:
        actual_peaks=np.argmax(actual,axis=0);predicted_peaks=np.argmax(predicted,axis=0)
        result['peak_timing']=dict(status='EVALUATED',basis='GLOBAL_MAXIMUM_WITHIN_FIXED_EVALUATION_WINDOW',component_errors_minutes=[(_native(times[int(p)])-_native(times[int(a)])).total_seconds()/60 for a,p in zip(actual_peaks,predicted_peaks)])
    if polar:
        result['vector_rmse']=float(np.sqrt(np.square(error).sum(axis=1).mean()))
        actual_angle=np.degrees(np.arctan2(actual[:,1],actual[:,0]))%360;predicted_angle=np.degrees(np.arctan2(predicted[:,1],predicted[:,0]))%360
        circular=(predicted_angle-actual_angle+180)%360-180
        meaningful=(np.linalg.norm(actual,axis=1)>1e-12)&(np.linalg.norm(predicted,axis=1)>1e-12)
        result.update(speed_mae=float(np.abs(np.linalg.norm(predicted,axis=1)-np.linalg.norm(actual,axis=1)).mean()),direction_mae_degrees=float(np.abs(circular[meaningful]).mean()) if meaningful.any() else None,direction_count=int(meaningful.sum()),direction_error_convention='((predicted-actual+180)%360)-180; CONDITIONAL_NUMERIC_DEGREES_NOT_PHYSICAL_DIRECTION')
    if baseline is not None:
        denominator=metrics(actual,baseline,polar=polar)['vector_rmse' if polar else 'rmse'];numerator=result['vector_rmse' if polar else 'rmse']
        result['skill_vs_persistence']=1-numerator/denominator if denominator>0 else None
        result['skill_reason']=None if denominator>0 else 'ZERO_BASELINE_ERROR'
    return result


def _evaluation_metrics(actual,predicted,baseline,metadata,examples):
    dimensions=len(metadata['components']);groups=metadata['output_groups'];polar=metadata['conditional_representation']
    parts=[]
    for i,group in enumerate(groups):
        offset=group['offset'];sl=slice(offset,offset+dimensions)
        part=metrics(actual[:,sl],predicted[:,sl],baseline[:,sl],polar,[row['target_times'][i] for row in examples])
        parts.append(dict(horizon_minutes=group['horizon_minutes'],**part))
    result=dict(count=len(actual),mae=float(np.abs(predicted-actual).mean()),rmse=float(np.sqrt(np.square(predicted-actual).mean())),bias=float((predicted-actual).mean()),per_horizon=parts)
    result['r2']=float(np.mean([p['r2'] for p in parts if p['r2'] is not None])) if any(p['r2'] is not None for p in parts) else None
    result['threshold_events']=dict(status='NOT_EVALUATED',reason='APPROVED_DOMAIN_EVENT_THRESHOLD_NOT_PROVIDED')
    denominator=float(np.sqrt(np.square(baseline-actual).mean()))
    result['skill_vs_persistence']=1-result['rmse']/denominator if denominator>0 else None
    if polar:result['vector_rmse']=float(np.mean([p['vector_rmse'] for p in parts]))
    return result


def _family_x(examples,method):
    return np.asarray([row['seasonal_x' if method=='SeasonalNaive' else 'x'] for row in examples],dtype=float)


def _fit(snapshot,selection,folder,progress):
    from app.ml.prediction_adapters import fit_model,predict_model,save_model
    from threadpoolctl import threadpool_limits
    examples=snapshot['membership'];splits=snapshot['splits'];metadata=snapshot['metadata']
    y=np.asarray([row['y'] for row in examples],dtype=float);baseline=np.asarray([row['persistence'] for row in examples],dtype=float)
    train,validation,test=(np.asarray(splits[key],dtype=int) for key in ('TRAIN','VALIDATION','TEST'))
    val_examples=[examples[int(i)] for i in validation];test_examples=[examples[int(i)] for i in test]
    specs=[]
    for method in selection['model_ids']:
        parameters=selection['parameters'].get(method,{})
        if method=='Ridge':specs.extend((method,{**parameters,'alpha':alpha}) for alpha in selection['alphas'])
        else:specs.append((method,parameters))
    candidates=[];blocked=[];test_predictions={};artifacts={};polar=metadata['conditional_representation'];metric='vector_rmse' if polar else 'mae'
    fit_membership_sha=digest([examples[int(i)]['pair_id'] for i in train])
    with threadpool_limits(limits=1):
        for index,(method,parameters) in enumerate(specs):
            model_id=method.lower()+'-'+digest(parameters)[:12]
            x=_family_x(examples,method)
            config=dict(lookback_steps=selection['lookback_steps'],observation_dimensions=len(metadata['components']),target_dimensions=y.shape[1],horizon_minutes=selection['horizon_minutes'],horizons_minutes=selection['horizons_minutes'],cadence_seconds=metadata['cadence_seconds'],train_origin_times=[examples[int(i)]['origin_time'] for i in train],train_end=selection['train_end'],native_base_time=examples[0]['origin_time'],parameters=parameters,device='cuda' if selection['device']=='GPU' else 'cpu',epochs=selection['epochs'],seed=20261209,x_validation=x[validation],y_validation=y[validation],val_origin_times=[row['origin_time'] for row in val_examples],seasonal_auxiliary=method=='SeasonalNaive',seasonal_period_minutes=selection['seasonal_period_minutes'])
            def callback(value=None,**extra):
                info=value if isinstance(value,dict) else dict(value=value)
                safe={k:v for k,v in {**info,**extra}.items() if isinstance(v,(int,float,str,bool,type(None))) and not isinstance(v,float) or isinstance(v,float) and math.isfinite(v)}
                progress(index,len(specs),{**safe,'model_id':model_id,'method':method})
            try:
                started=time.perf_counter();cpu=time.process_time()
                fitted=fit_model(method,x[train],y[train],config,progress_callback=callback)
                fit_seconds=time.perf_counter()-started;cpu_seconds=time.process_time()-cpu
                infer_started=time.perf_counter()
                val_prediction=np.asarray(predict_model(fitted,x[validation]),dtype=float).reshape(len(validation),-1)
                test_prediction=np.asarray(predict_model(fitted,x[test]),dtype=float).reshape(len(test),-1)
                infer_seconds=time.perf_counter()-infer_started
                val_metrics=_evaluation_metrics(y[validation],val_prediction,baseline[validation],metadata,val_examples)
                test_metrics=_evaluation_metrics(y[test],test_prediction,baseline[test],metadata,test_examples)
                path=folder/(model_id+'.artifact');saved=save_model(fitted,path)
                if not path.is_file():raise LabError('ADAPTER_SINGLE_ARTIFACT_REQUIRED')
                descriptor=dict(name=path.name,sha256=_hash(path),bytes=path.stat().st_size,format=saved.get('format') if isinstance(saved,dict) else None)
                if isinstance(saved,dict) and saved.get('sha256')!=descriptor['sha256']:raise LabError('ADAPTER_SAVED_HASH_MISMATCH')
                artifacts[model_id]=descriptor;test_predictions[model_id]=test_prediction.tolist()
                try:
                    import psutil
                    rss=int(psutil.Process().memory_info().rss)
                except ImportError:rss=None
                candidates.append(dict(model_id=model_id,method=method,parameters=parameters,trained_model=method not in ('Persistence','SeasonalNaive','MovingAverage','Harmonic'),fit_count=len(train),fit_membership_sha256=fit_membership_sha,validation=val_metrics,test=test_metrics,artifact_sha256=descriptor['sha256'],benchmark=dict(train_wall_seconds=fit_seconds,train_cpu_seconds=cpu_seconds,inference_wall_seconds=infer_seconds,inference_rows=len(validation)+len(test),process_rss_bytes=rss,memory_basis='PROCESS_RSS_AFTER_MODEL_NOT_ISOLATED_PEAK',requested_device=selection['device'],actual_device=getattr(fitted,'runtime',{}).get('device','UNKNOWN')),training_summary=getattr(fitted,'fit_summary',{})))
            except (ValueError,ImportError,RuntimeError) as error:
                if isinstance(error,LabError):raise
                blocked.append(dict(model_id=model_id,method=method,parameters=parameters,reason=str(error)[:300],error_type=type(error).__name__))
            progress(index+1,len(specs),dict(model_id=model_id,method=method))
    if not candidates or not any(row['method']=='Persistence' for row in candidates):raise LabError('BASELINE_EVALUATION_REQUIRED')
    if any(m not in ('Persistence','SeasonalNaive','MovingAverage','Harmonic') for m in selection['model_ids']) and not any(row['trained_model'] for row in candidates):raise LabError('NO_TRAINED_CANDIDATE_SUCCEEDED')
    # TEST has no influence on candidate ordering or selection.
    selected=min(candidates,key=lambda row:(row['validation'][metric],row['model_id']))
    evaluation=dict(selection_metric=metric,selection_scope='VALIDATION_ONLY',selected_model_id=selected['model_id'],champion_model_id=selected['model_id'],challenger_model_ids=[row['model_id'] for row in candidates if row['model_id']!=selected['model_id']],candidates=candidates,blocked=blocked,trained_candidate_count=sum(row['trained_model'] for row in candidates),test_count=len(test),test_target_count=len(test)*len(selection['horizons_minutes']),horizons_minutes=selection['horizons_minutes'],baseline_model_id=next(row['model_id'] for row in candidates if row['method']=='Persistence'))
    comparison=dict(pair_ids=[examples[int(i)]['pair_id'] for i in test],predictions=test_predictions)
    return evaluation,artifacts,comparison


def _work(lab_id,run_id):
    try:
        _stage(lab_id,run_id,'LOADING_SOURCE',5)
        record=_run(lab_id,run_id);selection=record['selection']
        from app.services import prediction_lab_data as data
        packet=data.load_series(selection['choice_id'],selection['start'],selection['end'],max_rows=LIMITS['max_rows'])
        if not isinstance(packet,dict) or packet.get('choice',{}).get('choice_id')!=selection['choice_id'] or packet['choice']!=selection['choice']:raise LabError('LOADED_CHOICE_STALE')
        if not isinstance(packet.get('rows'),list) or len(packet['rows'])>LIMITS['max_rows']:raise LabError('SOURCE_ROW_LIMIT_EXCEEDED',422)
        _verify_sources(packet['files']);_stage(lab_id,run_id,'BUILDING_DATASET',20)
        snapshot,metadata=build_dataset(packet,selection);folder=_path(lab_id,run_id)
        snapshot_sha=_write(folder/'dataset.json',snapshot,immutable=True)
        if snapshot_sha!=metadata['snapshot_sha256']:raise LabError('DATASET_HASH_MISMATCH')
        _stage(lab_id,run_id,'FITTING',30,dataset=metadata)
        evaluation,artifacts,comparison=_fit(snapshot,selection,folder,lambda done,total,training:_stage(lab_id,run_id,'FITTING',30+int(55*done/total),dataset=metadata,training=training))
        _stage(lab_id,run_id,'SAVING',90)
        evaluation_sha=_write(folder/'evaluation.json',evaluation,immutable=True);comparison_sha=_write(folder/'test-predictions.json',comparison,immutable=True)
        _verify_sources(packet['files'])
        result=dict(schema_version=VERSION,lab_id=lab_id,run_id=run_id,selection=selection,dataset=metadata,evaluation=evaluation,
                    files=dict(dataset=dict(name='dataset.json',sha256=snapshot_sha),evaluation=dict(name='evaluation.json',sha256=evaluation_sha),test_predictions=dict(name='test-predictions.json',sha256=comparison_sha),artifacts=artifacts),
                    artifact_sha256=artifacts[evaluation['selected_model_id']]['sha256'],completed_at=now(),markers=markers())
        result_sha=digest(result);_write(folder/'result.json',result,immutable=True)
        with _LOCK:
            latest=_run(lab_id,run_id);latest.update(status='SUCCEEDED',stage='SUCCEEDED',progress=100,result_sha256=result_sha,run_sha256=result_sha,dataset=metadata,evaluation=evaluation,artifact_sha256=result['artifact_sha256'],completed_at=result['completed_at'])
            _save(folder/'run.json',latest)
    except Exception as error:
        with _LOCK:
            try:
                latest=_run(lab_id,run_id);latest.update(status='FAILED',stage='FAILED',error=dict(code=error.code if isinstance(error,LabError) else 'LAB_TRAINING_FAILED',type=type(error).__name__),completed_at=now());_save(_path(lab_id,run_id,'run.json'),latest)
            except Exception:pass


def _verify_result(lab_id,run_id,record=None,verify_sources=False):
    record=record or _run(lab_id,run_id)
    if record['status']!='SUCCEEDED':raise LabError('LAB_RUN_NOT_SUCCEEDED')
    folder=_path(lab_id,run_id)
    try:
        result=json.loads(_path(lab_id,run_id,'result.json').read_bytes())
        if digest(result)!=record['result_sha256'] or record.get('run_sha256')!=record['result_sha256']:raise LabError('LAB_RUN_INTEGRITY_FAILED')
        for key in ('dataset','evaluation','test_predictions'):
            descriptor=result['files'][key]
            if descriptor['name']!=dict(dataset='dataset.json',evaluation='evaluation.json',test_predictions='test-predictions.json')[key] or _hash(_path(lab_id,run_id,descriptor['name']))!=descriptor['sha256']:raise LabError('LAB_DATASET_OR_METRICS_CHANGED')
        for descriptor in result['files']['artifacts'].values():
            if not re.fullmatch(r'[a-z0-9_-]+\.artifact',descriptor['name']) or _hash(_path(lab_id,run_id,descriptor['name']))!=descriptor['sha256']:raise LabError('LAB_ARTIFACT_CHANGED')
        if result['dataset']['snapshot_sha256']!=result['files']['dataset']['sha256'] or result['artifact_sha256']!=result['files']['artifacts'][result['evaluation']['selected_model_id']]['sha256']:raise LabError('LAB_RESULT_DEPENDENCY_MISMATCH')
        if verify_sources:_verify_sources(result['dataset']['source_files'])
        return result
    except LabError:raise
    except (OSError,ValueError,KeyError,TypeError):raise LabError('LAB_RESULT_UNAVAILABLE') from None


def get_run(lab_id,token,run_id):
    with _LOCK:
        session=_session(lab_id,token);record=_run(lab_id,run_id)
        if run_id not in session['runs']:raise LabError('LAB_RUN_SCOPE_MISMATCH')
        if record['status'] in ('QUEUED','RUNNING') and (lab_id,run_id) not in _JOBS:
            record.update(status='FAILED',stage='FAILED',error=dict(code='WORKER_INTERRUPTED'),completed_at=now());_save(_path(lab_id,run_id,'run.json'),record)
        if record['status']=='SUCCEEDED':_verify_result(lab_id,run_id,record)
        release_path=_path(lab_id,run_id,'deployment.json')
        if release_path.exists():
            result=_verify_result(lab_id,run_id,record)
            release=_read(release_path);_verify_release(release,result)
            history=[]
            for path in sorted(_path(lab_id,run_id).glob('release-*.json')):
                item=_read(path);_verify_release(item,result);history.append(item)
            record={**record,'release':release,'release_history':history}
        return {**_public(record),'session_revision':session['revision']}


def list_runs(lab_id,token):
    with _LOCK:
        session=_session(lab_id,token)
        runs=[get_run(lab_id,token,run_id) for run_id in reversed(session['runs'])]
        return dict(runs=runs,session_revision=session['revision'],markers=markers())


def _history_metrics(value):
    """Explicit scalar whitelist: historical summaries never expose fit inputs."""
    if not isinstance(value,dict):return None
    keys=('count','mae','rmse','bias','r2','vector_rmse','skill_vs_persistence')
    result={key:value[key] for key in keys if key in value and (value[key] is None or type(value[key]) in (int,float))}
    result['per_horizon']=[dict(horizon_minutes=part['horizon_minutes'],**{key:part[key] for key in keys if key in part and (part[key] is None or type(part[key]) in (int,float))}) for part in value.get('per_horizon',[]) if isinstance(part,dict) and type(part.get('horizon_minutes')) is int]
    return result


def history(limit=50):
    """Read-only, credential-free summaries of server-held actual experiments.

    A capability expiry does not erase the evidence that a run happened. These
    summaries cannot be used for writes or artifact loading: the scoped token is
    still required for every session operation. Integrity failures are visible.
    """
    if type(limit) is not int or not 1<=limit<=50:raise LabError('HISTORY_LIMIT_INVALID',422)
    root=_path();entries=[]
    if root.exists():
        for lab_folder in root.glob('plab-*'):
            if not _LAB.fullmatch(lab_folder.name):continue
            for run_folder in lab_folder.glob('run-*'):
                if not _RUN.fullmatch(run_folder.name):continue
                file=run_folder/'run.json'
                try:modified=file.stat().st_mtime
                except OSError:modified=0
                entries.append((modified,lab_folder.name,run_folder.name))
    rows=[]
    for modified,lab_id,run_id in sorted(entries,reverse=True)[:limit]:
        summary=dict(run_id=run_id,status='INVALID',created_at=datetime.fromtimestamp(modified,timezone.utc).isoformat(),kind=None,source=None,station=None,station_name=None,item=None,item_label=None,month=None,model_count=0,trained_model_count=0,integrity='INVALID',read_only=True,development_only=True,production_eligible=False)
        try:
            record=_run(lab_id,run_id);selection=record.get('selection',{});choice=selection.get('choice',{})
            summary.update({key:choice.get(key) for key in ('kind','source','station','station_name','item','item_label','month')})
            summary.update(status=record['status'],created_at=record.get('created_at',summary['created_at']),completed_at=record.get('completed_at'),integrity='NOT_COMPLETED',requested_model_count=len(selection.get('model_ids',[])))
            if record['status']=='SUCCEEDED':
                result=_verify_result(lab_id,run_id,record);evaluation=result['evaluation']
                candidate=next(row for row in evaluation['candidates'] if row['model_id']==evaluation['selected_model_id'])
                summary.update(integrity='VERIFIED',snapshot_sha256=result['dataset']['snapshot_sha256'],selected_model_id=evaluation['selected_model_id'],selected_method=candidate['method'],model_count=len(evaluation['candidates']),trained_model_count=evaluation.get('trained_candidate_count',0),selection_metric=evaluation['selection_metric'],validation=_history_metrics(candidate['validation']),test=_history_metrics(candidate['test']),horizons_minutes=result['dataset'].get('horizons_minutes',[]),split_counts=result['dataset']['split_counts'])
                release_path=_path(lab_id,run_id,'deployment.json')
                if release_path.exists():
                    release=_read(release_path);_verify_release(release,result)
                    summary['release']={key:release.get(key) for key in ('release_id','selected_model_id','selection_basis')}
            elif record['status'] in ('QUEUED','RUNNING') and (lab_id,run_id) not in _JOBS:
                summary.update(status='INTERRUPTED',invalid_reason='WORKER_INTERRUPTED')
            elif record.get('error'):
                summary['failure_code']=record['error'].get('code','LAB_TRAINING_FAILED')
        except LabError as error:
            summary.update(status='INVALID',integrity='INVALID',invalid_reason=error.code)
        except (KeyError,TypeError,ValueError,OSError):
            summary.update(status='INVALID',integrity='INVALID',invalid_reason='LAB_HISTORY_RECORD_INVALID')
        rows.append(summary)
    return dict(schema_version='prediction-lab-history-1',runs=rows,returned_rows=len(rows),limit=limit,total_run_records=len(entries),read_only=True,markers=markers())


def _verify_release(release,result):
    sha=release.get('release_sha256')
    if not isinstance(sha,str) or digest({k:v for k,v in release.items() if k!='release_sha256'})!=sha:raise LabError('LAB_RELEASE_INTEGRITY_FAILED')
    model=release.get('selected_model_id');descriptor=result['files']['artifacts'].get(model)
    if not descriptor or release.get('lab_id')!=result['lab_id'] or release.get('run_id')!=result['run_id'] or release.get('run_sha256')!=digest(result) or release.get('artifact_sha256')!=descriptor['sha256'] or release.get('snapshot_sha256')!=result['dataset']['snapshot_sha256'] or release.get('development_only') is not True or release.get('production_eligible') is not False:raise LabError('LAB_RELEASE_DEPENDENCY_MISMATCH')


def deploy(lab_id,token,run_id,expected_artifact_sha256,expected_run_sha256,model_id=None,expected_release_sha256=None):
    with _LOCK:
        session=_session(lab_id,token);record=_run(lab_id,run_id)
        if run_id not in session['runs']:raise LabError('LAB_RUN_SCOPE_MISMATCH')
        result=_verify_result(lab_id,run_id,record,verify_sources=True)
        selected=model_id or result['evaluation']['selected_model_id']
        descriptor=result['files']['artifacts'].get(selected)
        if not descriptor or expected_artifact_sha256!=descriptor['sha256'] or expected_run_sha256!=record['result_sha256']:raise LabError('LAB_DEPLOY_SELECTION_STALE')
        path=_path(lab_id,run_id,'deployment.json')
        if path.exists():
            previous=_read(path);_verify_release(previous,result)
            if previous['selected_model_id']==selected:return {**previous,'markers':markers()}
            if expected_release_sha256!=previous['release_sha256']:raise LabError('LAB_ACTIVE_RELEASE_STALE')
        release=dict(schema_version='prediction-lab-release-1',lab_id=lab_id,run_id=run_id,run_sha256=record['result_sha256'],artifact_sha256=descriptor['sha256'],snapshot_sha256=result['dataset']['snapshot_sha256'],selected_model_id=selected,validation_champion_model_id=result['evaluation']['selected_model_id'],selection_basis='VALIDATION_CHAMPION' if selected==result['evaluation']['selected_model_id'] else 'EXPLICIT_DEVELOPMENT_CHALLENGER',development_only=True,production_eligible=False)
        release['release_id']='release-'+digest(release)[:24];release['release_sha256']=digest(release)
        archive=_path(lab_id,run_id,release['release_id']+'.json')
        if archive.exists():
            if _read(archive)!=release:raise LabError('LAB_RELEASE_ARCHIVE_CHANGED')
        else:_save(archive,release)
        _save(path,release)
        return {**release,'markers':markers()}


def rollback(lab_id,token,run_id,expected_release_sha256,target_release_id):
    if not isinstance(target_release_id,str) or not re.fullmatch(r'release-[0-9a-f]{24}',target_release_id):raise LabError('LAB_ROLLBACK_TARGET_INVALID',422)
    with _LOCK:
        result,active=_released(lab_id,token,run_id,expected_release_sha256)
        target=_read(_path(lab_id,run_id,target_release_id+'.json'));_verify_release(target,result)
        _save(_path(lab_id,run_id,'deployment.json'),target)
        return {**target,'rolled_back_from':active['release_id'],'markers':markers()}


def _released(lab_id,token,run_id,expected):
    session=_session(lab_id,token)
    if run_id not in session['runs']:raise LabError('LAB_RUN_SCOPE_MISMATCH')
    result=_verify_result(lab_id,run_id,verify_sources=True)
    release=_read(_path(lab_id,run_id,'deployment.json'));_verify_release(release,result)
    if release['release_sha256']!=expected:raise LabError('LAB_RELEASE_SELECTION_STALE')
    return result,release


def compare(lab_id,token,run_id,expected_release_sha256,limit=2000,offset=0,model_id=None):
    from app.ml.prediction_adapters import load_model,predict_model
    from threadpoolctl import threadpool_limits
    if type(limit) is not int or not 1<=limit<=2000 or type(offset) is not int or offset<0:raise LabError('COMPARISON_PAGE_INVALID',422)
    with _LOCK:result,release=_released(lab_id,token,run_id,expected_release_sha256)
    folder=_path(lab_id,run_id);snapshot=json.loads((folder/'dataset.json').read_bytes());saved=json.loads((folder/'test-predictions.json').read_bytes())
    selected_id=model_id or release['selected_model_id']
    if selected_id not in result['files']['artifacts']:raise LabError('CHALLENGER_MODEL_NOT_IN_FROZEN_RUN',422)
    selected=next(item for item in result['evaluation']['candidates'] if item['model_id']==selected_id)
    descriptor=result['files']['artifacts'][selected_id]
    artifact=load_model(folder/descriptor['name'],expected_sha256=descriptor['sha256'])
    indices=snapshot['splits']['TEST'];examples=[snapshot['membership'][index] for index in indices]
    with threadpool_limits(limits=1):predictions=np.asarray(predict_model(artifact,_family_x(examples,selected['method'])),dtype=float).reshape(len(examples),-1)
    reference=np.asarray(saved['predictions'][selected_id],dtype=float)
    if predictions.shape!=reference.shape or not np.allclose(predictions,reference,rtol=1e-6,atol=1e-7):raise LabError('DEPLOYED_PREDICTIONS_DIFFER_FROM_FROZEN_TEST')
    rows=[];polar=result['dataset']['conditional_representation'];dimensions=len(result['dataset']['components']);horizons=result['dataset']['horizons_minutes']
    total=len(examples)*len(horizons)
    if offset>=total:raise LabError('COMPARISON_OFFSET_OUT_OF_RANGE',422)
    for flat_index in range(offset,min(offset+limit,total)):
        example_index,group_index=divmod(flat_index,len(horizons));row=examples[example_index];sl=slice(group_index*dimensions,(group_index+1)*dimensions)
        actual=np.asarray(row['y'])[sl];predicted=predictions[example_index,sl]
        output=dict(pair_id=digest(dict(origin_pair_id=row['pair_id'],horizon_minutes=horizons[group_index])),origin_pair_id=row['pair_id'],origin_time=row['origin_time'],target_time=row['target_times'][group_index],horizon_minutes=horizons[group_index],actual=actual.tolist(),persistence=row['persistence'][sl],prediction=predicted.tolist(),error=(predicted-actual).tolist(),feature_row_ids=row['feature_row_ids'],target_row_id=row['target_row_ids'][group_index])
        if polar:
            def angle(value):return float(math.degrees(math.atan2(value[1],value[0]))%360)
            valid=np.linalg.norm(actual)>1e-12 and np.linalg.norm(predicted)>1e-12
            output['derived_current']=dict(actual_speed=float(np.linalg.norm(actual)),predicted_speed=float(np.linalg.norm(predicted)),actual_direction_degrees=angle(actual) if valid else None,predicted_direction_degrees=angle(predicted) if valid else None,signed_direction_error_degrees=(angle(predicted)-angle(actual)+180)%360-180 if valid else None,convention='CONDITIONAL_NUMERIC_DEGREES_NOT_PHYSICAL_DIRECTION')
        rows.append(output)
    baseline=next(item for item in result['evaluation']['candidates'] if item['method']=='Persistence')
    packet=dict(schema_version='prediction-lab-comparison-1',lab_id=lab_id,run_id=run_id,release_id=release['release_id'],release_sha256=release['release_sha256'],choice_id=result['selection']['choice_id'],choice=result['selection']['choice'],snapshot_sha256=result['dataset']['snapshot_sha256'],components=result['dataset']['components'],horizons_minutes=horizons,clock_basis=result['dataset']['clock_basis'],conditional_representation=polar,rows=rows,metrics=selected['test'],baseline_metrics=baseline['test'],total_rows=total,returned_rows=len(rows),offset=offset,model_id=selected_id,method=selected['method'],artifact_sha256=descriptor['sha256'],run_sha256=digest(result),serving_mode='DEPLOYED_MODEL_EXACT_TEST_REPLAY' if selected_id==release['selected_model_id'] else 'UNDEPLOYED_CHALLENGER_FROZEN_TEST_REPLAY',markers=markers())
    packet['comparison_sha256']=digest(packet)
    return packet


def predict(lab_id,token,run_id,expected_release_sha256,origin_time=None):
    """Forecast beyond a frozen native cutoff; no target observation enters features."""
    from app.ml.prediction_adapters import load_model,predict_model
    from threadpoolctl import threadpool_limits
    with _LOCK:result,release=_released(lab_id,token,run_id,expected_release_sha256)
    snapshot=json.loads(_path(lab_id,run_id,'dataset.json').read_bytes());source=snapshot['source_rows'];selection=result['selection'];metadata=result['dataset']
    by_time={_native(row['observed_at_native']):row for row in source}
    origin=_native(origin_time) if origin_time is not None else max(by_time)
    if origin not in by_time or origin<_native(selection['validation_end']):raise LabError('FORECAST_ORIGIN_NOT_IN_FROZEN_TEST_WINDOW',422)
    cadence=timedelta(seconds=metadata['cadence_seconds']);lookback=selection['lookback_steps']
    feature_times=[origin-cadence*i for i in range(lookback-1,-1,-1)]
    if any(t not in by_time for t in feature_times):raise LabError('FORECAST_CAUSAL_LOOKBACK_INCOMPLETE',422)
    feature_rows=[by_time[t] for t in feature_times];horizons=metadata['horizons_minutes'];targets=[origin+timedelta(minutes=h) for h in horizons]
    selected=next(row for row in result['evaluation']['candidates'] if row['model_id']==release['selected_model_id'])
    x=np.asarray([row['value'] for row in feature_rows],dtype=float).reshape(1,-1)
    seasonal_rows=[]
    if selected['method']=='SeasonalNaive':
        period=timedelta(minutes=selection['seasonal_period_minutes'])
        for target in targets:
            t=target-period*max(1,math.ceil((target-origin)/period))
            if t not in by_time or t>origin:raise LabError('FORECAST_CAUSAL_SEASONAL_REFERENCE_MISSING',422)
            seasonal_rows.append(by_time[t])
        x=np.asarray([row['value'] for row in seasonal_rows],dtype=float).reshape(1,-1)
    descriptor=result['files']['artifacts'][selected['model_id']]
    model=load_model(_path(lab_id,run_id,descriptor['name']),expected_sha256=descriptor['sha256'])
    started=time.perf_counter()
    with threadpool_limits(limits=1):prediction=np.asarray(predict_model(model,x),dtype=float).reshape(-1)
    if len(prediction)!=len(horizons)*len(metadata['components']) or not np.isfinite(prediction).all():raise LabError('FORECAST_PREDICTION_INVALID')
    origin_id=digest(dict(snapshot_sha256=metadata['snapshot_sha256'],origin_time=_clock(origin),feature_row_ids=[row['row_id'] for row in feature_rows],seasonal_row_ids=[row['row_id'] for row in seasonal_rows]))
    rows=[];dimensions=len(metadata['components'])
    for i,(h,target) in enumerate(zip(horizons,targets)):
        predicted=prediction[i*dimensions:(i+1)*dimensions];actual_row=by_time.get(target);actual=actual_row['value'] if actual_row else None
        rows.append(dict(pair_id=digest(dict(origin_pair_id=origin_id,horizon_minutes=h)),origin_pair_id=origin_id,origin_time=_clock(origin),target_time=_clock(target),horizon_minutes=h,actual=actual if actual is not None else [None]*dimensions,actual_available=actual is not None,persistence=by_time[origin]['value'],prediction=predicted.tolist(),error=(predicted-np.asarray(actual)).tolist() if actual is not None else [None]*dimensions,feature_row_ids=[row['row_id'] for row in feature_rows],target_row_id=actual_row['row_id'] if actual_row else None))
    packet=dict(schema_version='prediction-lab-prediction-1',lab_id=lab_id,run_id=run_id,release_id=release['release_id'],release_sha256=release['release_sha256'],choice_id=selection['choice_id'],choice=selection['choice'],snapshot_sha256=metadata['snapshot_sha256'],run_sha256=digest(result),artifact_sha256=descriptor['sha256'],model_id=selected['model_id'],method=selected['method'],components=metadata['components'],horizons_minutes=horizons,clock_basis=metadata['clock_basis'],conditional_representation=metadata['conditional_representation'],native_cutoff=_clock(origin),feature_latest_time=max(row['observed_at_native'] for row in feature_rows),future_actual_input=False,rows=rows,metrics=None,baseline_metrics=None,total_rows=len(rows),returned_rows=len(rows),serving_mode='DEPLOYED_MODEL_NATIVE_CUTOFF_FORECAST',inference_wall_seconds=time.perf_counter()-started,markers=markers())
    packet['comparison_sha256']=digest(packet)
    return packet
