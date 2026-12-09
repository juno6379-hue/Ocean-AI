"""One-worker, resumable execution of a frozen all-station development matrix.

Only TRAIN/VALIDATION packets enter fitting. TEST prediction publication occurs
after every declared candidate succeeded and the immutable validation selector
was written. Missing sources and failed/resource-blocked jobs stay explicit.
"""
from __future__ import annotations

from datetime import datetime,timedelta
from pathlib import Path
from collections import Counter
import hashlib,json,os,time
import importlib.metadata
import platform

import numpy as np

from app.services import long_term_forecast_data as data
from app.services import long_term_forecast_evaluation as evaluation
from app.services import long_term_forecast_study as campaign
from app.services.long_term_forecast_training import run_candidate_job
from app.ml.long_term_forecasters import candidate_specs,predict_candidate,PROFILE,NEURAL


VERSION='long-term-runner-1'
FEATURES=['TIDE_HOUR_MEAN','AIR_PRES_HOUR_MEAN','WIND_SPEED_HOUR_MEAN',
          'WIND_DIRECT_CONDITIONAL_MEAN_SIN','WIND_DIRECT_CONDITIONAL_MEAN_COS']


def _hash(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def _pid_alive(pid):
    if type(pid) is not int or pid<1:return False
    if os.name=='nt':
        import ctypes
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.OpenProcess.argtypes=[ctypes.c_ulong,ctypes.c_int,ctypes.c_ulong]
        kernel.OpenProcess.restype=ctypes.c_void_p
        kernel.WaitForSingleObject.argtypes=[ctypes.c_void_p,ctypes.c_ulong]
        kernel.WaitForSingleObject.restype=ctypes.c_ulong
        kernel.CloseHandle.argtypes=[ctypes.c_void_p]
        handle=kernel.OpenProcess(0x00100000,False,pid)
        if not handle:return ctypes.get_last_error()==5
        try:return kernel.WaitForSingleObject(handle,0)==258
        finally:kernel.CloseHandle(handle)
    try:os.kill(pid,0);return True
    except ProcessLookupError:return False
    except PermissionError:return True


def _acquire_lock(folder):
    lock=folder/'runner.lock'
    if lock.is_symlink():raise ValueError('RUNNER_LOCK_REPARSE_REJECTED')
    if lock.exists():
        try:pid=int(lock.read_text())
        except (ValueError,OSError):raise ValueError('RUNNER_LOCK_UNVERIFIABLE') from None
        if _pid_alive(pid):raise ValueError('ANOTHER_CAMPAIGN_WORKER_IS_RUNNING')
        # Keep the stale owner evidence; restart never means optimizer state resume.
        os.replace(lock,folder/('runner-stale-'+str(time.time_ns())+'.lock'))
    descriptor=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    os.write(descriptor,str(os.getpid()).encode());os.close(descriptor)
    return lock


def _verify_execution_environment(folder):
    """Later resumes require an explicit new version after training-kernel drift.

    An environment receipt created after initial fits does not retroactively
    attest those fits; its own timing/limitations remain in the immutable file.
    """
    path=folder/'execution-environment.json'
    if not path.exists():return
    record=json.loads(path.read_bytes())
    if record.get('schema_version')!='long-term-execution-environment-1':raise ValueError('EXECUTION_ENVIRONMENT_SCHEMA_INVALID')
    if record.get('python_version')!=platform.python_version():raise ValueError('EXECUTION_ENVIRONMENT_PYTHON_VERSION_DRIFT')
    base=Path(__file__).resolve().parents[2]
    for source in record.get('kernel_sources',[]):
        file=(base/source['relative']).resolve()
        if not file.is_relative_to(base) or _hash(file)!=source['sha256']:
            raise ValueError('EXECUTION_ENVIRONMENT_KERNEL_VERSION_DRIFT:'+source['relative'])
    for library in record.get('libraries',[]):
        if importlib.metadata.version(library['package'])!=library['version']:
            raise ValueError('EXECUTION_ENVIRONMENT_LIBRARY_VERSION_DRIFT:'+library['package'])


def _control_stop(folder):
    file=folder/'runner-control.json'
    if not file.exists():return False
    command=json.loads(file.read_bytes())
    return command.get('command')=='STOP_AFTER_CURRENT_JOB' and command.get('expected_worker_pid') in {None,os.getpid()}


def _acknowledge_stop(study_id):
    folder=campaign._folder(study_id)
    command=json.loads((folder/'runner-control.json').read_bytes())
    command.update(acknowledged_at=data.now(),acknowledged_worker_pid=os.getpid(),
        checkpoint_policy='CURRENT_JOB_FINISHED_NO_OPTIMIZER_INTERRUPTION')
    _save(folder/('runner-control-ack-'+str(time.time_ns())+'.json'),command)
    (folder/'runner-control.json').unlink()
    campaign.update(study_id,status='RUNNING',phase='CONTROLLED_STOP_PENDING_RESUME',
        training=dict(control_stop_acknowledged=True,worker_pid=os.getpid(),checkpoint_committed=True))
    return campaign.get(study_id)


def request_stop(study_id):
    folder=campaign._folder(study_id);lock=folder/'runner.lock'
    if not lock.exists():raise ValueError('NO_ACTIVE_CAMPAIGN_WORKER')
    pid=int(lock.read_text())
    if not _pid_alive(pid):raise ValueError('NO_ACTIVE_CAMPAIGN_WORKER')
    command=dict(schema_version='long-term-runner-control-1',command='STOP_AFTER_CURRENT_JOB',
        expected_worker_pid=pid,requested_at=data.now())
    _save(folder/'runner-control.json',command)
    return command


def _save(path,value,immutable=False):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    binary=data.canonical(value)
    if immutable and path.exists():
        if path.read_bytes()!=binary:raise ValueError('IMMUTABLE_RUNNER_RECORD_CHANGED')
        return
    temporary=path.with_name(path.name+'.tmp');temporary.write_bytes(binary);os.replace(temporary,path)


def _envelope(path,value):
    _save(path,dict(payload=value,sha256=data.digest(value)))


def experiment_grid():
    specs=[]
    for candidate in candidate_specs():
        base=candidate['role']=='BASELINE'
        for mode in (['LOCAL'] if base else ['LOCAL','POOLED']):
            for features in (['UNIVARIATE'] if base else ['UNIVARIATE','MULTIVARIATE']):
                for lookback in ([6] if base else [6,12,24,48,72,168]):
                    for target in candidate['supported_modes']:
                        key=':'.join([mode,features,'L'+str(lookback),target,candidate['candidate_id']])
                        specs.append(dict(experiment_key=key,family=candidate['family'],mode=mode,
                            features=features,lookback_hours=lookback,target_mode=target,
                            parameters=candidate['parameters'],candidate=candidate,status='AVAILABLE'))
    return specs


def _scheduled_local_jobs(plan,strict,grid):
    """Coverage-first display latency, fixed by family/config, never error scores."""
    codes=sorted(strict);local=[s for s in grid if s['mode']=='LOCAL'];jobs=[];seen=set()
    def add(spec,code):
        job=_job(plan,spec,[code],{code:strict[code]})
        if job['job_id'] not in seen:jobs.append((spec,job));seen.add(job['job_id'])
    if codes:
        for family in campaign.FAMILIES:
            representative=next(s for s in local if s['family']==family and s['features']=='UNIVARIATE'
                and s['lookback_hours']==6 and s['target_mode']=='DIRECT'
                and (family!='Ridge' or s['parameters'].get('alpha')==1.))
            add(representative,codes[0])
    for code in codes:
        for spec in local:
            if spec['candidate']['role']=='BASELINE':add(spec,code)
    for spec in local:
        if spec['candidate']['role']!='BASELINE':
            for code in codes:add(spec,code)
    return jobs


def _record_schedule(folder,codes):
    path=folder/'scheduling-policy-family-coverage-v1.json'
    if path.exists():return
    previous=campaign._read(folder/'status.json')
    _save(path,dict(schema_version='long-term-scheduling-policy-1',policy='FAMILY_COVERAGE_FIRST_V1',
        adopted_at=data.now(),previous_completed_jobs=previous.get('completed_jobs'),
        representative_station=min(codes) if codes else None,representative_scope='LOCAL',
        representative_features='UNIVARIATE',representative_lookback_hours=6,representative_target_mode='DIRECT',
        representative_families=campaign.FAMILIES,representative_ridge_alpha=1.,
        representative_seed=20261209,depends_on_validation_metrics=False,depends_on_test_metrics=False,
        model_parameters_changed=False,full_experiment_grid_changed=False),True)


def _protocol(plan,stations,grid):
    policy=plan['policy']
    scientific=[{k:v for k,v in spec.items() if k!='candidate'} for spec in grid]
    refs={family:next(s['experiment_key'] for s in scientific if s['family']==name)
          for family,name in [('persistence','Persistence'),('seasonal','SeasonalNaive'),('harmonic','Harmonic')]}
    optional={}
    if policy.get('source_hourly_sampling_policies'):
        optional['source_hourly_sampling_policies']={s:policy['source_hourly_sampling_policies'][s]
            for s in stations if s in policy['source_hourly_sampling_policies']}
    return evaluation.build_protocol(train_start=policy['train_start'],train_end=policy['train_end'],
        validation_start=policy['train_end'],validation_end=policy['validation_end'],
        test_start=policy['validation_end'],test_end=policy['test_origin_end'],
        target_support_end=policy['target_tail_end'],station_codes=list(stations),
        experiment_specs=scientific,horizon_hours=[168,336,720],feature_items=FEATURES,
        reference_experiment_keys=refs,test_eligibility_mode='ALL_HORIZONS_INTERSECTION',
        minimum_month_hour_coverage=policy['min_month_coverage'],
        minimum_qualified_train_months=policy['min_train_months'],
        minimum_unique_observations_per_hour=policy['min_hour_samples'],**optional)


def _build(plan,stations,root,spec,split):
    return data.build_design_matrix(plan,stations,root,lookback_hours=spec['lookback_hours'],
        feature_variant=spec['features'],common_multivariate=True,include_splits=split)


def _subset(design,split):
    indices=np.asarray(design['splits'][split],dtype=int)
    return dict(x=design['x'][indices],y=design['y'][indices],
        origin_times=np.asarray(design['origin_times'])[indices],
        target_times=np.asarray(design['target_times'])[indices],
        station_ids=np.asarray(design['station_ids'])[indices],
        pair_ids=np.asarray([m['pair_id'] for m in design['membership']])[indices],
        seasonal_baseline=design['seasonal_x'][indices])


def _strict_readiness(plan,code,root,design):
    """Bridge actual cached hourly counts and actual fit target coverage to C's gate."""
    saved=json.loads((Path(root)/('station-'+code+'-private.json')).read_bytes())
    serial,means=data._load_station(saved['receipts'])
    target=saved['summary'].get('target_array_index')
    if target is None:target=data.TIDES.index(saved['summary']['item_code'])
    counts=[]
    for receipt in sorted(saved['receipts'],key=lambda row:row['year']):
        with np.load(receipt['arrays']['path'],allow_pickle=False) as arrays:
            counts.append(arrays['unique_finite_counts'][:,target].copy())
    counts=np.concatenate(counts);valid=np.isfinite(means[:,target]);p=plan['policy']
    a,b=data._serial(p['train_start']),data._serial(p['train_end'])
    monthly=[];sampling_policy=p.get('source_hourly_sampling_policies',p.get('ie_hourly_sample_policies',{})).get(code)
    bin_start=serial-1
    for month,start,end in evaluation._months(datetime.fromisoformat(p['train_start']),datetime.fromisoformat(p['train_end'])):
        mask=(bin_start>=data._serial(start.isoformat()))&(bin_start<data._serial(end.isoformat()))
        row=dict(month=month,qualified_hour_bins=int(valid[mask].sum()),finite_unique_observations=int(counts[mask].sum()))
        if sampling_policy:
            row['sampling_policy_counts']=[]
            required=0
            for period in sampling_policy['periods']:
                bucket=mask&(bin_start>=data._serial(period['start']))&(bin_start<data._serial(period['end']))
                if not np.any(bucket):continue
                hours=int(valid[bucket].sum());required+=hours*period['minimum_unique_finite_clocks']
                row['sampling_policy_counts'].append(dict(policy_id=period['policy_id'],
                    qualified_hour_bins=hours,finite_unique_observations=int(counts[bucket].sum())))
            row['required_minimum_observations']=required
        monthly.append(row)
    train=_subset(design,'TRAIN');times=np.asarray(train['target_times'])
    finite_positions=serial[valid&(serial>=a)&(serial<b)]-a
    expected=b-a
    longest=int(np.max(np.diff(np.r_[-1,finite_positions,expected])-1))
    mapping=dict(schema_version=data.VERSION,tides=data.TIDES,columns=data.COLUMNS,
        native_clock_policy=p['clock_policy'],hour_aggregation=p['hour_aggregation'],source_grain=p['source_grain'])
    schema_hashes=sorted({r['schema_sha256'] for r in saved['receipts'] if r.get('schema_sha256')})
    result=dict(station_code=code,source_type='OBSERVATION_EXPORT_SQL_MIN',actual_observations=True,
        source_sha256s=[r['source']['sha256'] for r in saved['receipts']],
        schema_mapping_sha256=schema_hashes[0] if len(schema_hashes)==1 else data.digest(schema_hashes) if schema_hashes else data.digest(mapping),
        train_start=p['train_start'],train_end=p['train_end'],monthly_coverage=monthly,
        effective_fit_months=sorted({str(t)[:7] for t in times.reshape(-1)}),
        fit_target_first_time=min(map(str,times.reshape(-1))),fit_target_last_time=max(map(str,times.reshape(-1))),longest_gap_hours=longest)
    result.update(private_state_sha256=_hash(Path(root)/('station-'+code+'-private.json')),
        hourly_array_sha256s=[r['arrays']['sha256'] for r in saved['receipts']],
        receipt_sha256s=[r['receipt_sha256'] for r in saved['receipts']])
    if sampling_policy:result['hourly_sampling_policy_sha256']=data.digest(sampling_policy)
    return result


def _verify_source_context(root,context):
    for code,receipt in context.items():
        if 'private_state_sha256' not in receipt:continue
        path=Path(root)/('station-'+code+'-private.json')
        if _hash(path)!=receipt['private_state_sha256']:raise ValueError('FROZEN_STATION_PRIVATE_STATE_CHANGED')
        saved=json.loads(path.read_bytes())
        if ([r['arrays']['sha256'] for r in saved['receipts']]!=receipt['hourly_array_sha256s']
            or [r['source']['sha256'] for r in saved['receipts']]!=receipt['source_sha256s']):
            raise ValueError('FROZEN_STATION_SOURCE_RECEIPTS_CHANGED')


def _display_experiment(experiment,status):
    summary=status.get('training_summary',{})
    details=dict(parameters=experiment['candidate']['parameters'],elapsed_seconds=status.get('elapsed_seconds',0.),
        train_rows=summary.get('train_rows',summary.get('train_observations',0)),
        validation_rows=status.get('validation_axes',{}).get('rows',summary.get('validation_rows',0)),
        actual_epochs=summary.get('actual_epochs',0),best_epoch=summary.get('best_epoch',0),
        stop_reason=summary.get('stop_reason',summary.get('stopping_reason','TRAIN_FIT_NO_EPOCH_SELECTION')))
    details.update({k:summary[k] for k in ['effective_features','multivariate_covariates_used',
        'cross_variable_mixing','comparison_role'] if k in summary})
    return dict(experiment,training_details=details)


def _refresh_source_at_boundary(study_id,plan,data_root,initial_ready_codes,last_checked,*,force=False):
    """Refresh only between jobs; never change a source population inside a fit."""
    current=time.monotonic()
    if not force and current-last_checked<30:return False,last_checked
    latest=json.loads((Path(data_root)/'all-station-readiness.json').read_bytes())
    if latest.get('plan_sha256')!=plan['plan_sha256']:raise ValueError('SOURCE_PREPARATION_PLAN_CHANGED')
    campaign.publish_preparation(study_id,latest)
    ready={r['station_code'] for r in latest['stations'] if r.get('readiness_status')=='READY'}
    changed=latest.get('complete') is True or ready!=set(initial_ready_codes)
    if changed:
        campaign.update(study_id,phase='SOURCE_PREPARATION_COMPLETE_READY_FOR_GLOBAL_FREEZE'
            if latest.get('complete') is True else 'SOURCE_POPULATION_EXPANDED_RETURN_TO_CONTROL_LOOP')
    return changed,current


def _population_identity(folder,data_root,stations):
    """Freeze TRAIN-only code alias evidence without changing membership/weights."""
    path=Path(data_root)/'potential-duplicate-series-diagnostic.json'
    result=dict(source_code_entities=len(stations),physical_independence='UNVERIFIED',
        macro_weight_basis='EQUAL_SOURCE_CODE_WEIGHT_NOT_INDEPENDENT_PHYSICAL_SITE',
        code_merge_performed=False,production_approval=False)
    if path.exists():
        diagnostic=json.loads(path.read_bytes())
        if diagnostic.get('scope')!='TRAIN_CLOCKS_ONLY_NO_FORECAST_OR_TEST_METRICS':
            raise ValueError('SOURCE_IDENTITY_DIAGNOSTIC_MUST_BE_TRAIN_ONLY')
        result['potential_duplicate_series_diagnostic']=dict(name=path.name,sha256=_hash(path),
            source_codes=diagnostic['source_codes'],automatic_merge_performed=False)
        _save(folder/'frozen-source-identity-diagnostic.json',dict(source_document_sha256=_hash(path),document=diagnostic),True)
    elif {'DT_0009','DT_0091'}.issubset(stations):
        raise ValueError('POTENTIAL_DUPLICATE_SOURCE_IDENTITY_DIAGNOSTIC_REQUIRED')
    return result


def _verify_population_identity(frozen,data_root):
    descriptor=frozen.get('population_identity',{}).get('potential_duplicate_series_diagnostic')
    if descriptor and _hash(Path(data_root)/descriptor['name'])!=descriptor['sha256']:
        raise ValueError('FROZEN_SOURCE_IDENTITY_DIAGNOSTIC_CHANGED')


def _job(plan,experiment,stations,source_context=None):
    snapshot=data.digest(source_context or dict(plan_sha256=plan['plan_sha256'],stations=stations))
    identity=dict(plan_sha256=plan['plan_sha256'],experiment_key=experiment['experiment_key'],stations=stations,source_snapshot_sha256=snapshot)
    p=plan['policy']
    return dict(schema_version='long-term-model-job-1',job_id='fit-'+data.digest(identity)[:24],
        experiment_key=experiment['experiment_key'],stations=stations,spec=experiment['candidate'],
        config=dict(training_profile=PROFILE,source='ACTUAL',forecast_mode=experiment['target_mode'],
            observation_dimensions=1 if experiment['features']=='UNIVARIATE' else 5,
            source_snapshot_sha256=snapshot,
            target_variable_indices=[0],lookback_steps=experiment['lookback_hours'],horizons_minutes=[10080,20160,43200],
            cadence_seconds=3600,input_spacing_seconds=3600,epochs=300,
            split_boundaries=dict(start=p['train_start'],train_end=p['train_end'],validation_end=p['validation_end'])))


def _write_predictions(path,packet,prediction):
    if prediction.shape!=packet['y'].shape or not np.isfinite(prediction).all():
        raise ValueError('FORECAST_MATRIX_INVALID_NO_PAIR_DROP')
    temporary=path.with_name(path.name+'.tmp')
    with temporary.open('wb') as stream:
        np.savez_compressed(stream,origin_times=packet['origin_times'],target_times=packet['target_times'],
            pair_ids=packet['pair_ids'],station_ids=packet['station_ids'],actual=packet['y'],prediction=prediction)
    os.replace(temporary,path)
    return dict(name=path.name,sha256=_hash(path),rows=len(prediction))


def _load_predictions(path,expected):
    if _hash(path)!=expected['sha256']:raise ValueError('FROZEN_PREDICTIONS_HASH_CHANGED')
    with np.load(path,allow_pickle=False) as values:return {key:values[key].copy() for key in values.files}


def _verify_committed_fit(directory,job):
    """Adopt only the exact frozen job and complete immutable checkpoint/VAL set."""
    directory=Path(directory);status=json.loads((directory/'status.json').read_bytes())
    if json.loads((directory/'job.json').read_bytes())!=job or status.get('job_sha256')!=data.digest(job):
        raise ValueError('COMMITTED_JOB_DIFFERS_FROM_FROZEN_SPECIFICATION')
    if status.get('status')!='SUCCEEDED' or not status.get('fresh_checkpoint_reload_verified') or 'validation_axes' not in status:
        raise ValueError('COMMITTED_FIT_NOT_FULLY_VERIFIED')
    artifact=status['artifact'];path=Path(artifact['path'])
    if path.resolve().parent!=directory.resolve() or _hash(path)!=artifact['sha256']:
        raise ValueError('COMMITTED_MODEL_MANIFEST_CHANGED_OR_RELOCATED_INCORRECTLY')
    manifest=json.loads(path.read_bytes())
    if manifest.get('spec')!=job['spec'] or manifest.get('forecast_mode')!=job['config']['forecast_mode']:
        raise ValueError('COMMITTED_MODEL_CANDIDATE_SETTINGS_CHANGED')
    for key in ['training_profile','observation_dimensions','lookback_steps','target_variable_indices','split_boundaries','source_snapshot_sha256']:
        if manifest['config'].get(key)!=job['config'].get(key):raise ValueError('COMMITTED_MODEL_SOURCE_OR_INPUT_CONFIG_CHANGED:'+key)
    if manifest.get('training_summary')!=status.get('training_summary') or manifest.get('test_used_for_training') is not False:
        raise ValueError('COMMITTED_TRAINING_EVIDENCE_CHANGED')
    descriptor=manifest.get('adapter')
    if descriptor:
        if Path(descriptor['file']).name!=descriptor['file'] or _hash(directory/descriptor['file'])!=descriptor['sha256']:
            raise ValueError('COMMITTED_MODEL_WEIGHTS_CHANGED')
    values=_load_predictions(directory/status['validation_axes']['name'],status['validation_axes'])
    raw_predictions=directory/'validation-predictions.npz'
    if _hash(raw_predictions)!=status['validation_predictions_sha256']:
        raise ValueError('COMMITTED_VALIDATION_PREDICTIONS_CHANGED')
    with np.load(raw_predictions,allow_pickle=False) as stored:
        if not np.array_equal(values['prediction'],stored['prediction']):raise ValueError('COMMITTED_VALIDATION_ARRAYS_DISAGREE')
    return status,values


def _committed_state_map(folder,jobs):
    result={}
    for job in jobs:
        file=folder/'jobs'/job['job_id']/'status.json'
        if not file.exists():continue
        status=json.loads(file.read_bytes())
        if status.get('status')=='SUCCEEDED' and 'validation_axes' not in status:continue
        result[job['job_id']]=status['status']
    return result


def _adopt_staged_prefits(folder,frozen,plan,data_root):
    """Only the coordinator validates and publishes child-produced VAL curves."""
    jobs={j['job_id']:j for j in frozen['jobs']};adopted=[]
    for publication in (folder/'jobs').glob('*/prefit-publication.json'):
        job_id=publication.parent.name
        if job_id not in jobs:raise ValueError('PREFIT_JOB_NOT_IN_FROZEN_MATRIX')
        job=jobs[job_id];proof=json.loads(publication.read_bytes());binding=proof.get('binding',{})
        expected=dict(job_id=job_id,job_sha256=data.digest(job),matrix_sha256=frozen['matrix_sha256'],
            preparation_plan_sha256=plan['plan_sha256'],source_snapshot_sha256=job['config']['source_snapshot_sha256'])
        if any(binding.get(k)!=v for k,v in expected.items()):raise ValueError('PREFIT_PUBLICATION_BINDING_CHANGED')
        if (proof.get('numerical_settings_changed') is not False or proof.get('artifact_bytes_changed') is not False
            or proof.get('test_opened') is not False or proof.get('index_or_selector_written') is not False
            or proof.get('private_relocation_fresh_replay_verified') is not True):
            raise ValueError('PREFIT_PUBLICATION_SAFETY_EVIDENCE_REQUIRED')
        receipt=folder/'prefit-adoptions'/(job_id+'.json')
        if receipt.exists():
            saved=json.loads(receipt.read_bytes())
            if saved['publication_sha256']!=_hash(publication):raise ValueError('ADOPTED_PREFIT_PUBLICATION_CHANGED')
            continue
        _verify_population_identity(frozen,data_root)
        _verify_source_context(data_root,{s:frozen['training_readiness'][s] for s in job['stations']})
        status,values=_verify_committed_fit(publication.parent,job)
        if (proof.get('original_artifact_sha256')!=status['artifact']['sha256']
            or proof.get('validation_axes_sha256')!=status['validation_axes']['sha256']):
            raise ValueError('PREFIT_PUBLICATION_CHECKPOINT_OR_CURVE_CHANGED')
        experiment=next(e for e in frozen['experiments'] if e['experiment_key']==job['experiment_key'])
        design=_build(plan,job['stations'],data_root,experiment,('VALIDATION',));packet=_subset(design,'VALIDATION')
        for key,actual in [('actual',packet['y']),('origin_times',packet['origin_times']),
            ('target_times',packet['target_times']),('pair_ids',packet['pair_ids']),('station_ids',packet['station_ids'])]:
            if not np.array_equal(values[key],actual):raise ValueError('PREFIT_VALIDATION_SOURCE_POPULATION_CHANGED')
        replay=predict_candidate(status['artifact'],packet['x'],packet['origin_times'],packet['target_times'],
            station_ids=packet['station_ids'],seasonal_baseline=packet['seasonal_baseline'])
        if not np.allclose(replay,values['prediction'],atol=1e-9,rtol=1e-9):
            raise ValueError('PREFIT_PARENT_FRESH_REPLAY_CHANGED')
        _publish_views(folder,_display_experiment(experiment,status),values,status['artifact']['sha256'],'VALIDATION')
        _save(receipt,dict(schema_version='long-term-parent-prefit-adoption-1',job_id=job_id,
            publication_sha256=_hash(publication),artifact_sha256=status['artifact']['sha256'],
            validation_axes_sha256=status['validation_axes']['sha256'],source_snapshot_sha256=job['config']['source_snapshot_sha256'],
            parent_pid=os.getpid(),adopted_at=data.now(),actual_validation_source_axes_exact=True,
            parent_fresh_replay_verified=True,index_published_by_coordinator_only=True,test_opened=False),True)
        adopted.append(job_id)
    return adopted


def _publish_views(folder,experiment,arrays,artifact_sha,split):
    if split=='TEST':
        selector_path=folder/'selector.json'
        if not selector_path.exists():raise ValueError('TEST_COMPARISON_REQUIRES_FROZEN_SELECTOR')
        selector=json.loads(selector_path.read_bytes())
        if selector.get('selector_sha256')!=evaluation.digest({k:v for k,v in selector.items() if k!='selector_sha256'}):
            raise ValueError('TEST_COMPARISON_SELECTOR_HASH_CHANGED')
    directory=folder/'comparisons';directory.mkdir(exist_ok=True)
    index_path=directory/'index.json'
    if index_path.exists():
        old=json.loads(index_path.read_bytes())
        if old['sha256']!=data.digest(old['payload']):raise ValueError('COMPARISON_INDEX_HASH_CHANGED')
        views={v['view_id']:v for v in old['payload']['views']}
    else:views={}
    for station in sorted(set(arrays['station_ids'])):
        mask=arrays['station_ids']==station
        for h,days in enumerate([7,14,30]):
            context=dict(split=split,station_code=str(station),scope=experiment['mode'],features=experiment['features'],
                lookback_hours=experiment['lookback_hours'],target_mode=experiment['target_mode'],horizon_days=days)
            view_id=data.digest(context)[:20]
            axes=dict(origin_times=arrays['origin_times'][mask],target_times=arrays['target_times'][mask,h],
                pair_ids=arrays['pair_ids'][mask],actual=arrays['actual'][mask,h])
            models=[];predictions=[]
            if view_id in views:
                previous=views[view_id]
                file=directory/previous['file']['name']
                if _hash(file)!=previous['file']['sha256']:raise ValueError('COMPARISON_VIEW_HASH_CHANGED')
                with np.load(file,allow_pickle=False) as old:
                    if any(not np.array_equal(axes[k],old[k]) for k in axes):raise ValueError('COMPARISON_VIEW_POPULATION_CHANGED')
                    models=list(previous['models']);predictions=[old['predictions'][:,i].copy() for i in range(len(models))]
            # References are published first. Reuse their exact same target axis
            # without claiming another trained baseline per feature/window/scope.
            if not models:
                for reference in views.values():
                    if (reference['split']!=split or reference['station_code']!=station or reference['horizon_days']!=days
                        or reference['scope']!='LOCAL' or reference['features']!='UNIVARIATE'
                        or reference['lookback_hours']!=6 or reference['target_mode']!='DIRECT'):continue
                    with np.load(directory/reference['file']['name'],allow_pickle=False) as stored:
                        if _hash(directory/reference['file']['name'])!=reference['file']['sha256']:raise ValueError('BASELINE_VIEW_HASH_CHANGED')
                        if any(not np.array_equal(axes[k],stored[k]) for k in axes):raise ValueError('BASELINE_VIEW_POPULATION_CHANGED')
                        for i,model in enumerate(reference['models']):
                            if model['family'] in {'Persistence','SeasonalNaive','Harmonic'}:
                                models.append(dict(model,reused_reference=True));predictions.append(stored['predictions'][:,i].copy())
            key=experiment['experiment_key']
            model=dict(experiment_key=key,family=experiment['family'],config_id=experiment['candidate']['candidate_id'],
                status='SUCCEEDED',checkpoint_sha256=artifact_sha)
            details=experiment.get('training_details',{})
            model.update({k:details[k] for k in ['parameters','elapsed_seconds','train_rows','validation_rows',
                'actual_epochs','best_epoch','stop_reason','effective_features','multivariate_covariates_used',
                'cross_variable_mixing','comparison_role'] if k in details})
            if key in [m['experiment_key'] for m in models]:
                at=[m['experiment_key'] for m in models].index(key)
                if not np.array_equal(predictions[at],arrays['prediction'][mask,h]):raise ValueError('COMPLETED_VIEW_MODEL_CHANGED')
                if models[at]==model:
                    continue
                models[at]=model
            else:models.append(model);predictions.append(arrays['prediction'][mask,h])
            matrix=np.column_stack(predictions)
            if not np.isfinite(matrix).all() or not np.isfinite(axes['actual']).all():raise ValueError('COMPARISON_VIEW_NONFINITE')
            temporary=directory/(view_id+'.tmp')
            with temporary.open('wb') as stream:np.savez_compressed(stream,**axes,predictions=matrix)
            fingerprint=_hash(temporary);file=directory/(view_id+'-'+fingerprint[:20]+'.npz')
            os.replace(temporary,file)
            views[view_id]=dict(view_id=view_id,**context,rows=len(matrix),models=models,file=dict(name=file.name,sha256=fingerprint))
    payload=dict(schema_version='long-term-comparison-index-1',views=sorted(views.values(),key=lambda v:v['view_id']))
    _envelope(index_path,payload)


def _model_info(job,status,protocol,station,train_target_max):
    spec=next(s for s in protocol['experiment_specs'] if s['experiment_key']==job['experiment_key'])
    summary=status['training_summary'];neural=spec['family'] in NEURAL
    result=dict(family=spec['family'],seed=job['spec']['seed'],spec_sha256=evaluation.experiment_spec_sha256(spec),
        checkpoint_sha256=status['artifact']['sha256'],preprocessing_fit='TRAIN_ONLY',prediction_basis='ORIGINAL_TARGET',
        train_target_max_time=train_target_max,training_station_codes=job['stations'],
        checkpoint_selection='VALIDATION_ONLY' if neural else 'TRAIN_FIT_NO_EPOCH_SELECTION',
        actual_epochs=summary.get('actual_epochs',0),best_epoch=summary.get('best_epoch',0))
    if spec['target_mode']=='HARMONIC_RESIDUAL':
        state=json.loads(Path(status['artifact']['path']).read_bytes())
        result['harmonic_dependency_sha256']=data.digest(state['harmonic'])
    return result


def _preflight(plan,code,root,design,protocol):
    readiness=_strict_readiness(plan,code,root,design)
    checked=evaluation.validate_training_readiness(readiness,protocol)
    reasons=list(checked['reasons'])
    if len(design['splits']['VALIDATION'])<protocol['min_validation_origins']:
        reasons.append('INSUFFICIENT_VALIDATION_ORIGINS_BEFORE_FITTING')
    test_count=design['metadata']['common_split_counts']['TEST']
    if test_count<protocol['min_test_origins']:
        reasons.append('INSUFFICIENT_TEST_SOURCE_AVAILABILITY_BEFORE_FITTING')
    return readiness,sorted(set(reasons))


def _local_pipeline(study_id,plan,data_root,readiness,max_jobs):
    """Fit fully verified LOCAL source snapshots while other sources prepare.

    No pooled source universe, global selector or TEST packet can be created in
    this branch. Identical source-bound job IDs are reused by the final matrix.
    """
    folder=campaign._folder(study_id);campaign.publish_preparation(study_id,readiness)
    grid=experiment_grid();strict={};blockers={};last_source_check=0.
    initial_ready_codes={r['station_code'] for r in readiness['stations'] if r.get('readiness_status')=='READY'}
    for row in readiness['stations']:
        if row.get('readiness_status')!='READY':continue
        code=row['station_code'];p=_protocol(plan,[code],grid)
        design=_build(plan,[code],data_root,grid[0],('TRAIN','VALIDATION'))
        r,reasons=_preflight(plan,code,data_root,design,p)
        if reasons:blockers[code]=reasons
        else:strict[code]=r
        del design
    proof_path=folder/'local-pipeline-source-snapshots.json'
    prior=json.loads(proof_path.read_bytes()) if proof_path.exists() else {}
    for code,r in strict.items():
        if code in prior and prior[code]!=r:raise ValueError('PRELIMINARY_LOCAL_SOURCE_SNAPSHOT_CHANGED')
    prior.update(strict);_save(proof_path,prior)
    _save(folder/'local-pipeline-blockers.json',blockers)
    jobs=_scheduled_local_jobs(plan,strict,grid);_record_schedule(folder,strict)
    previous_states={}
    for _,job in jobs:
        path=folder/'jobs'/job['job_id']/'status.json'
        if path.exists():
            previous=json.loads(path.read_bytes())
            if previous.get('status')!='SUCCEEDED' or 'validation_axes' in previous:
                previous_states[job['job_id']]=previous['status']
    states=Counter(previous_states.values());new_count=0;started=time.monotonic()
    for experiment,job in jobs:
        if _control_stop(folder):return _acknowledge_stop(study_id)
        source_changed,last_source_check=_refresh_source_at_boundary(study_id,plan,data_root,initial_ready_codes,last_source_check)
        if source_changed:return campaign.get(study_id)
        directory=folder/'jobs'/job['job_id'];status_path=directory/'status.json'
        if status_path.exists():
            status=json.loads(status_path.read_bytes())
            if status.get('status')=='SUCCEEDED' and 'validation_axes' in status:
                if _hash(status['artifact']['path'])!=status['artifact']['sha256']:raise ValueError('COMPLETED_LOCAL_ARTIFACT_CHANGED')
                _verify_source_context(data_root,{s:strict[s] for s in job['stations']})
                values=_load_predictions(directory/status['validation_axes']['name'],status['validation_axes'])
                _publish_views(folder,_display_experiment(experiment,status),values,status['artifact']['sha256'],'VALIDATION')
                continue
            if status.get('status')!='SUCCEEDED':continue
        if max_jobs is not None and new_count>=max_jobs:break
        def progress(event):
            campaign.update(study_id,status='PREPARING_DATA',phase='VERIFIED_LOCAL_FITS_DURING_SOURCE_PREPARATION',
                current_job=dict(job_id=job['job_id'],family=job['spec']['family'],scope='LOCAL',
                    features=experiment['features'],lookback_hours=experiment['lookback_hours'],
                    target_mode=experiment['target_mode'],station_count=1,station_code=job['stations'][0]),
                training=event,selection_frozen=False,test_evaluated=False,full_requested_scope_completed=False)
        progress(dict(stage='LOADING_FROZEN_LOCAL_TRAIN_VALIDATION'))
        try:
            _verify_source_context(data_root,{s:strict[s] for s in job['stations']})
            design=_build(plan,job['stations'],data_root,experiment,('TRAIN','VALIDATION'))
            train=_subset(design,'TRAIN');val=_subset(design,'VALIDATION')
            for key in ('harmonic_times','harmonic_values','harmonic_station_ids'):train[key]=design[key]
            status=run_candidate_job(job,train,val,folder/'jobs',progress)
            with np.load(directory/'validation-predictions.npz',allow_pickle=False) as arrays:prediction=arrays['prediction'].copy()
            status.update(validation_axes=_write_predictions(directory/'validation-axes.npz',val,prediction),
                train_target_max_time=max(map(str,train['target_times'].reshape(-1))),
                preliminary_local_fit=True,source_preparation_complete_at_fit=False)
            _save(status_path,status)
            values=_load_predictions(directory/'validation-axes.npz',status['validation_axes'])
            _publish_views(folder,_display_experiment(experiment,status),values,status['artifact']['sha256'],'VALIDATION')
            states['SUCCEEDED']+=1;del design,train,val,prediction,values
        except Exception as error:
            kind='RESOURCE_BLOCKED' if 'RESOURCE' in str(error).upper() else 'FAILED'
            failure=dict(status=kind,error_type=type(error).__name__,error_reason=str(error)[:400],test_opened=False)
            directory.mkdir(parents=True,exist_ok=True);_save(directory/'failure.json',failure)
            if not status_path.exists():_save(status_path,failure)
            states[kind]+=1
        new_count+=1
        campaign.update(study_id,status='PREPARING_DATA',phase='VERIFIED_LOCAL_FITS_DURING_SOURCE_PREPARATION',
            completed_jobs=states['SUCCEEDED'],failed_jobs=sum(v for k,v in states.items() if k!='SUCCEEDED'),
            total_jobs=None,job_counts=dict(states,LOCAL_READY_SOURCE_PENDING=len(jobs)-sum(states.values()),FULL_GRID_NOT_FROZEN=1),
            training=dict(new_local_jobs=new_count,elapsed_seconds=time.monotonic()-started,test_opened=False,
                global_source_preparation_complete=False,global_model_selection_frozen=False))
        if _control_stop(folder):return _acknowledge_stop(study_id)
        source_changed,last_source_check=_refresh_source_at_boundary(study_id,plan,data_root,initial_ready_codes,last_source_check)
        if source_changed:return campaign.get(study_id)
    campaign.update(study_id,status='PREPARING_DATA',phase='SOURCE_PREPARATION_WITH_VERIFIED_LOCAL_RESULTS',
        completed_jobs=states['SUCCEEDED'],failed_jobs=sum(v for k,v in states.items() if k!='SUCCEEDED'),total_jobs=None,
        job_counts=dict(states,LOCAL_READY_SOURCE_PENDING=len(jobs)-sum(states.values()),FULL_GRID_NOT_FROZEN=1),
        selection_frozen=False,test_evaluated=False,full_requested_scope_completed=False)
    current=json.loads((Path(data_root)/'all-station-readiness.json').read_bytes())
    campaign.publish_preparation(study_id,current)
    return campaign.get(study_id)


def _evaluation_packets(folder,frozen,jobs,split):
    p=frozen['protocol'];packets={};horizons=p['horizon_hours']
    for job in jobs:
        directory=folder/'jobs'/job['job_id'];status=json.loads((directory/'status.json').read_bytes())
        descriptor=status['validation_axes'] if split=='VALIDATION' else status['test_axes']
        values=_load_predictions(directory/descriptor['name'],descriptor)
        for station in sorted(set(values['station_ids'])):
            at=np.flatnonzero(values['station_ids']==station)
            for h,hours in enumerate(horizons):
                packet_key=(str(station),job['spec']['seed'],hours)
                if packet_key not in packets:
                    rows=[dict(pair_id=str(values['pair_ids'][i])+'-h'+str(hours),
                        origin_time=str(values['origin_times'][i]),target_time=str(values['target_times'][i,h]),
                        actual=float(values['actual'][i,h]),feature_latest_time=str(values['origin_times'][i]),predictions={}) for i in at]
                    packets[packet_key]=dict(station_code=str(station),seed=job['spec']['seed'],horizon_hours=hours,split=split,
                        source_identity=frozen['source_identities'][str(station)],training_readiness=frozen['training_readiness'][str(station)],
                        common_mask=dict(maximum_lookback_hours=168,feature_items=FEATURES,model_independent=True,no_imputation=True,declared_before_test=True),
                        rows=rows,models={})
                packet=packets[packet_key]
                if len(packet['rows'])!=len(at):raise ValueError('CANDIDATE_VALIDATION_POPULATION_CHANGED')
                for row,i in zip(packet['rows'],at):
                    if (row['origin_time']!=str(values['origin_times'][i]) or row['actual']!=float(values['actual'][i,h])
                        or row['target_time']!=str(values['target_times'][i,h])):raise ValueError('CANDIDATE_POPULATION_CHANGED')
                    row['predictions'][job['experiment_key']]=float(values['prediction'][i,h])
                packet['models'][job['experiment_key']]=_model_info(job,status,p,str(station),status['train_target_max_time'])
    result=list(packets.values())
    for packet in result:packet['common_membership_sha256']=evaluation.common_membership_sha256(packet['rows'])
    return result


def freeze_matrix(study_id,plan,data_root):
    folder=campaign._folder(study_id);readiness=json.loads((Path(data_root)/'all-station-readiness.json').read_bytes())
    if readiness.get('plan_sha256')!=plan['plan_sha256'] or readiness.get('complete') is not True:
        raise ValueError('COMPLETE_HASH_BOUND_SOURCE_PREPARATION_REQUIRED')
    campaign.publish_preparation(study_id,readiness)
    grid=experiment_grid();stations=[s['station_code'] for s in readiness['stations'] if s['readiness_status']=='READY']
    if not stations:
        campaign.update(study_id,status='DATA_BLOCKED',phase='NO_TEN_YEAR_COMMON_POPULATION',total_jobs=0)
        return None
    p=_protocol(plan,stations,grid);strict={};identities={};blocked={}
    for code in stations:
        design=_build(plan,[code],data_root,grid[0],('TRAIN','VALIDATION'))
        r,reasons=_preflight(plan,code,data_root,design,p)
        if reasons:blocked[code]=reasons;continue
        strict[code]=r
        summary=json.loads((Path(data_root)/('station-'+code+'-private.json')).read_bytes())['summary']
        identities[code]=dict(station_code=code,item_code=summary['item_code'],source_type='OBSERVATION_EXPORT_SQL_MIN')
    stations=sorted(strict)
    if not stations:
        campaign.update(study_id,status='DATA_BLOCKED',phase='ACTUAL_FIT_TEN_YEAR_GATE_FAILED',total_jobs=0,error_code='STRICT_TEN_YEAR_FIT_GATE_FAILED')
        _save(folder/'strict-readiness-blockers.json',blocked,True);return None
    p=_protocol(plan,stations,grid)
    jobs=[]
    # Baselines first, making graph references reusable by every later slice.
    for spec in grid:
        for sites in ([[s] for s in stations] if spec['mode']=='LOCAL' else [stations]):
            jobs.append(_job(plan,spec,sites,{s:strict[s] for s in sites}))
    frozen=dict(schema_version=VERSION,study_id=study_id,preparation_plan_sha256=plan['plan_sha256'],
        source_readiness_sha256=data.digest(readiness),stations=stations,protocol=p,experiments=grid,jobs=jobs,
        training_readiness=strict,source_identities=identities,strict_blockers=blocked,
        requested_station_count=len(readiness['stations']),source_blocked_station_count=len(readiness['stations'])-len(stations),
        population_identity=_population_identity(folder,data_root,stations),
        performance_evaluated_at_freeze=False,baseline_deduplication='THREE_LOCAL_REFERENCES_PER_STATION_REUSED_ACROSS_ALL_WINDOW_FEATURE_SCOPE_SLICES')
    frozen['matrix_sha256']=data.digest(frozen)
    _save(folder/'execution-matrix.json',frozen,True)
    campaign.update(study_id,status='READY',phase='FROZEN_EXECUTION_MATRIX',total_jobs=len(jobs),completed_jobs=0,failed_jobs=0)
    return frozen


def run_campaign(study_id,preparation_plan,data_root,*,max_jobs=None,local_pipeline=False):
    """Run or continue real work. A batch bound leaves remaining jobs visibly pending."""
    folder=campaign._folder(study_id);plan=json.loads(Path(preparation_plan).read_bytes())
    data._verified_plan(plan)
    lock=_acquire_lock(folder)
    try:
        _verify_execution_environment(folder)
        readiness=json.loads((Path(data_root)/'all-station-readiness.json').read_bytes()) if (Path(data_root)/'all-station-readiness.json').exists() else None
        if readiness is not None and readiness.get('complete') is not True:
            if readiness.get('plan_sha256')!=plan['plan_sha256']:raise ValueError('SOURCE_PREPARATION_PLAN_CHANGED')
            if local_pipeline:return _local_pipeline(study_id,plan,data_root,readiness,max_jobs)
            campaign.publish_preparation(study_id,readiness)
            return campaign.get(study_id)
        path=folder/'execution-matrix.json'
        if path.exists():
            frozen=json.loads(path.read_bytes())
            if frozen.get('matrix_sha256')!=data.digest({k:v for k,v in frozen.items() if k!='matrix_sha256'}):raise ValueError('EXECUTION_MATRIX_HASH_CHANGED')
            if frozen['preparation_plan_sha256']!=plan['plan_sha256']:raise ValueError('EXECUTION_SOURCE_PLAN_CHANGED')
        else:frozen=freeze_matrix(study_id,plan,data_root)
        if frozen is None:return campaign.get(study_id)
        _verify_population_identity(frozen,data_root)
        _adopt_staged_prefits(folder,frozen,plan,data_root)
        jobs=frozen['jobs'];states=_committed_state_map(folder,jobs);new_count=0;started=time.monotonic();last_state_refresh=started
        counts=Counter(states.values())
        campaign.update(study_id,status='RUNNING',phase='VERIFYING_COMMITTED_TRAIN_VALIDATION',
            completed_jobs=counts['SUCCEEDED'],failed_jobs=sum(n for k,n in counts.items() if k!='SUCCEEDED'),
            job_counts=dict(counts,PENDING=len(jobs)-len(states)))
        for job in jobs:
            if _control_stop(folder):return _acknowledge_stop(study_id)
            directory=folder/'jobs'/job['job_id'];status_path=directory/'status.json'
            if status_path.exists():
                previous=json.loads(status_path.read_bytes())
                if previous['status']=='SUCCEEDED' and 'validation_axes' in previous:
                    previous,values=_verify_committed_fit(directory,job)
                    experiment=next(e for e in frozen['experiments'] if e['experiment_key']==job['experiment_key'])
                    _publish_views(folder,_display_experiment(experiment,previous),values,previous['artifact']['sha256'],'VALIDATION')
                    states[job['job_id']]='SUCCEEDED';continue
                if previous['status']!='SUCCEEDED':
                    if previous['status']=='RUNNING':
                        previous.update(status='INTERRUPTED',error_reason='PREVIOUS_WORKER_EXITED_WITHOUT_COMPLETED_CHECKPOINT')
                        _save(status_path,previous)
                    states[job['job_id']]=previous['status'];continue
            if max_jobs is not None and new_count>=max_jobs:break
            experiment=next(e for e in frozen['experiments'] if e['experiment_key']==job['experiment_key'])
            def progress(event):
                campaign.update(study_id,status='RUNNING',phase='TRAIN_VALIDATION',current_job=dict(job_id=job['job_id'],
                    family=job['spec']['family'],scope=experiment['mode'],features=experiment['features'],
                    lookback_hours=experiment['lookback_hours'],target_mode=experiment['target_mode'],station_count=len(job['stations'])),training=event)
            progress(dict(stage='LOADING_FROZEN_TRAIN_VALIDATION'))
            try:
                if experiment['mode']=='POOLED':_verify_population_identity(frozen,data_root)
                _verify_source_context(data_root,{s:frozen['training_readiness'][s] for s in job['stations']})
                design=_build(plan,job['stations'],data_root,experiment,('TRAIN','VALIDATION'))
                train=_subset(design,'TRAIN');val=_subset(design,'VALIDATION')
                for key in ('harmonic_times','harmonic_values','harmonic_station_ids'):train[key]=design[key]
                result=run_candidate_job(job,train,val,folder/'jobs',progress)
                with np.load(directory/'validation-predictions.npz',allow_pickle=False) as saved:predictions=saved['prediction'].copy()
                if result.get('validation_axes'):
                    committed=_load_predictions(directory/result['validation_axes']['name'],result['validation_axes'])
                    for key,expected in [('prediction',predictions),('actual',val['y']),('origin_times',val['origin_times']),('target_times',val['target_times']),('pair_ids',val['pair_ids']),('station_ids',val['station_ids'])]:
                        if not np.array_equal(committed[key],expected):raise ValueError('CONCURRENT_PREFIT_COMMIT_POPULATION_OR_PREDICTION_CHANGED')
                else:result['validation_axes']=_write_predictions(directory/'validation-axes.npz',val,predictions)
                result['train_target_max_time']=max(map(str,train['target_times'].reshape(-1)))
                _save(status_path,result);states[job['job_id']]='SUCCEEDED'
                arrays=_load_predictions(directory/'validation-axes.npz',result['validation_axes'])
                _publish_views(folder,_display_experiment(experiment,result),arrays,result['artifact']['sha256'],'VALIDATION')
                del design,train,val,arrays,predictions
            except Exception as error:
                directory.mkdir(parents=True,exist_ok=True)
                state='RESOURCE_BLOCKED' if 'RESOURCE' in str(error).upper() else 'FAILED'
                failure=dict(status=state,job_id=job['job_id'],error_type=type(error).__name__,error_reason=str(error)[:400],test_opened=False)
                _save(directory/'failure.json',failure)
                if not status_path.exists():_save(status_path,failure)
                states[job['job_id']]=state
            new_count+=1
            if time.monotonic()-last_state_refresh>=30:
                _adopt_staged_prefits(folder,frozen,plan,data_root)
                for key,value in _committed_state_map(folder,jobs).items():
                    if key not in states:states[key]=value
                last_state_refresh=time.monotonic()
            counts=Counter(states.values());complete=counts['SUCCEEDED'];fail=sum(v for k,v in counts.items() if k!='SUCCEEDED')
            campaign.update(study_id,status='RUNNING',phase='TRAIN_VALIDATION',completed_jobs=complete,failed_jobs=fail,
                job_counts=dict(counts,PENDING=len(jobs)-len(states)),training=dict(actual_new_jobs=new_count,
                    elapsed_seconds=time.monotonic()-started,test_opened=False))
            if _control_stop(folder):return _acknowledge_stop(study_id)
        counts=Counter(states.values());pending=len(jobs)-len(states)
        if pending or counts.get('SUCCEEDED',0)!=len(jobs):
            campaign.update(study_id,status='RUNNING' if pending else 'PARTIAL',phase='PENDING_TRAIN_VALIDATION' if pending else 'FIT_FAILURES_TEST_CLOSED',
                completed_jobs=counts['SUCCEEDED'],failed_jobs=len(states)-counts['SUCCEEDED'],
                job_counts=dict(counts,PENDING=pending),selection_frozen=False,test_evaluated=False,full_requested_scope_completed=False)
            return campaign.get(study_id)
        selector_path=folder/'selector.json'
        if selector_path.exists():selector=json.loads(selector_path.read_bytes())
        else:
            packets=_evaluation_packets(folder,frozen,jobs,'VALIDATION')
            selector=evaluation.freeze_validation_selection(packets,frozen['protocol']);_save(selector_path,selector,True);del packets
        if selector.get('selector_sha256')!=evaluation.digest({k:v for k,v in selector.items() if k!='selector_sha256'}):raise ValueError('SELECTOR_HASH_CHANGED')
        campaign.update(study_id,status='SELECTOR_FROZEN',phase='TEST_PREDICTION',selection_frozen=True,
            selector_sha256=_hash(selector_path),completed_jobs=len(jobs),failed_jobs=0,
            job_counts={'SUCCEEDED':len(jobs),'PENDING':0})
        for job in jobs:
            if _control_stop(folder):return _acknowledge_stop(study_id)
            directory=folder/'jobs'/job['job_id'];status=json.loads((directory/'status.json').read_bytes())
            if 'test_axes' in status:
                _load_predictions(directory/status['test_axes']['name'],status['test_axes']);continue
            experiment=next(e for e in frozen['experiments'] if e['experiment_key']==job['experiment_key'])
            _verify_population_identity(frozen,data_root)
            _verify_source_context(data_root,{s:frozen['training_readiness'][s] for s in job['stations']})
            design=_build(plan,job['stations'],data_root,experiment,('TEST',));packet=_subset(design,'TEST')
            predictions=predict_candidate(status['artifact'],packet['x'],packet['origin_times'],packet['target_times'],
                station_ids=packet['station_ids'],seasonal_baseline=packet['seasonal_baseline'])
            status['test_axes']=_write_predictions(directory/'test-axes.npz',packet,predictions);status['test_opened_after_selector_sha256']=_hash(selector_path)
            _save(directory/'status.json',status);arrays=_load_predictions(directory/'test-axes.npz',status['test_axes'])
            _publish_views(folder,_display_experiment(experiment,status),arrays,status['artifact']['sha256'],'TEST');del design,packet,predictions,arrays
        campaign.update(study_id,status='EVALUATING',phase='INDEPENDENT_TEST_REPORT')
        report=evaluation.evaluate_test(_evaluation_packets(folder,frozen,jobs,'TEST'),selector,frozen['protocol'])
        _save(folder/'report.json',report,True)
        # Reporting is published only after real TEST evaluation and the frozen
        # selector. Import late so a running campaign can finish with the versioned
        # report exporter without changing any forecasting/training kernel.
        from app.services.long_term_forecast_metrics import publish_evaluation
        metrics=publish_evaluation(study_id,report,frozen['protocol'])
        if metrics['report_sha256']!=_hash(folder/'report.json') or metrics['selector_sha256']!=_hash(selector_path):
            raise ValueError('EVALUATION_METRICS_PUBLICATION_BINDING_MISMATCH')
        full=frozen['source_blocked_station_count']==0
        campaign.update(study_id,status='SUCCEEDED' if full else 'PARTIAL',phase='ELIGIBLE_GRID_EVALUATED_WITH_SOURCE_BLOCKERS' if not full else 'COMPLETE',
            completed_jobs=len(jobs),failed_jobs=0,job_counts={'SUCCEEDED':len(jobs),'PENDING':0},
            test_evaluated=True,full_requested_scope_completed=full,report_sha256=_hash(folder/'report.json'),
            metrics_manifest_sha256=metrics['manifest_sha256'],
            selector_sha256=_hash(selector_path),finished_at=data.now())
        return campaign.get(study_id)
    finally:
        lock.unlink(missing_ok=True)
