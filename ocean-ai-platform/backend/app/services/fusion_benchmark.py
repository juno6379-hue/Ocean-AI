"""Isolated, typed multi-node forecasting; validation selects groups, never TEST.

Local models fit independently at each node. Pooled models share fitting data;
graph variants receive only the same past inputs and the frozen static graph.
Three predeclared seeds remain together in validation selection and reliability.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import importlib.metadata
import json
import math
import os
from pathlib import Path
import platform
import re
import time

import numpy as np
import psutil

from app.core.atomic_io import replace_with_retry
from app.services.prediction_lab import LabError


ROOT = Path('D:/AI_Observation/outputs/fusion-benchmarks')
VERSION = 'fusion-benchmark-1'
SEEDS = [20261209,20261210,20261211]
ID = re.compile(r'fusion-[0-9a-f]{24}')
MODEL_ID = re.compile(r'fm-[0-9a-f]{24}')
MARKERS = dict(source='ACTUAL',is_sample=False,development_only=True,production_eligible=False,
    operational_writes=0,model_registry_writes=0,final_qc_writes=0,training_queue_writes=0)
_GRAPH = {'TemporalGNN','STGCN'}


class FusionBenchmarkError(LabError):
    pass


def now():return datetime.now(timezone.utc).isoformat()
def canonical(value):return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode('utf8')
def digest(value):return hashlib.sha256(canonical(value)).hexdigest()
def read(path):return json.loads(Path(path).read_bytes())
def sha(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def safe(value):
    if isinstance(value,np.ndarray):return safe(value.tolist())
    if isinstance(value,np.generic):return safe(value.item())
    if isinstance(value,dict):return {str(k):safe(v) for k,v in value.items()}
    if isinstance(value,(tuple,list)):return [safe(v) for v in value]
    if isinstance(value,float) and not math.isfinite(value):raise FusionBenchmarkError('NONFINITE_PUBLIC_OR_SAVED_RESULT')
    if value is None or isinstance(value,(str,int,float,bool)):return value
    raise FusionBenchmarkError('UNSERIALIZABLE_FUSION_RESULT')


def save(path,value,*,immutable=False):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);binary=canonical(safe(value))
    if immutable and path.exists():
        if path.read_bytes()!=binary:raise FusionBenchmarkError('IMMUTABLE_FUSION_RECORD_CHANGED',409)
        return sha(path)
    temporary=path.with_name(path.name+f'.{os.getpid()}.{time.time_ns()}.tmp')
    temporary.write_bytes(binary);replace_with_retry(temporary,path)
    return hashlib.sha256(binary).hexdigest()


def save_npz(path,**arrays):
    path=Path(path);temporary=path.with_name(path.stem+f'.{os.getpid()}.tmp.npz')
    np.savez_compressed(temporary,**arrays);replace_with_retry(temporary,path)
    return dict(name=path.name,sha256=sha(path),bytes=path.stat().st_size)


def native(value):
    try:stamp=datetime.fromisoformat(str(value))
    except ValueError:raise FusionBenchmarkError('NATIVE_CLOCK_INVALID') from None
    if stamp.tzinfo is not None or stamp.microsecond:raise FusionBenchmarkError('NATIVE_CLOCK_OFFSET_OR_SUBSECOND')
    return stamp


def folder(campaign_id,root=None):
    if not ID.fullmatch(str(campaign_id)):raise FusionBenchmarkError('FUSION_CAMPAIGN_NOT_FOUND',404)
    return Path(root or ROOT)/campaign_id


def models():
    from app.ml import fusion
    return fusion


def data():
    from app.services import fusion_dataset
    return fusion_dataset


def environment():
    from app.services import fusion_reliability
    ml=Path(__file__).parents[1]/'ml'
    files=[*ml.glob('*.py'),*(ml/'fusion').rglob('*.py'),Path(__file__),Path(data().__file__),Path(fusion_reliability.__file__)]
    libraries={}
    for name in ('numpy','scikit-learn','torch','duckdb'):
        try:libraries[name]=importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:libraries[name]=None
    return dict(python=platform.python_version(),libraries=libraries,cpu_threads=1,
        source_sha256={str(p.relative_to(Path(__file__).parents[2])).replace('\\','/'):sha(p) for p in files},
        models=models().available_models(),training_only_scaling=True)


def descriptor(dataset_id,expected_manifest_sha256,*,data_root=None):
    if not ID.fullmatch(str(dataset_id)):raise FusionBenchmarkError('FUSION_DATASET_INVALID')
    directory=Path(data_root or data().ROOT)/dataset_id;path=directory/'manifest.json'
    if not path.is_file() or sha(path)!=expected_manifest_sha256:raise FusionBenchmarkError('FUSION_DATASET_MANIFEST_CHANGED',409)
    manifest=read(path)
    if manifest.get('dataset_id')!=dataset_id:raise FusionBenchmarkError('FUSION_DATASET_IDENTITY_CHANGED')
    graph=manifest['graph'];gpath=directory/graph['name']
    if Path(graph['name']).name!=graph['name'] or sha(gpath)!=graph['sha256']:raise FusionBenchmarkError('FUSION_GRAPH_CHANGED')
    with np.load(gpath,allow_pickle=False) as arrays:adjacency=arrays['adjacency'].copy()
    kind=manifest['target_type'];representation={'SCALAR':'SCALAR','CIRCULAR':'CIRCULAR','VECTOR':'VECTOR_UV'}[kind]
    nodes=manifest['nodes'];features=manifest['features'];target=manifest['target_components']
    if [f['key'] for f in features[:len(target)]]!=target:raise FusionBenchmarkError('TARGET_FEATURES_NOT_FIRST')
    metadata=dict(representation=representation,target_type=kind,node_ids=[n['station'] for n in nodes],
        source_ids=[n['source']+':'+n['station']+':'+digest(n['grain']) for n in nodes],
        feature_ids=[f['key'] for f in features],target_components=target,
        coordinates=[[n['coordinates']['latitude'],n['coordinates']['longitude']] for n in nodes],
        coordinate_evidence=[n['coordinate_evidence'] for n in nodes],adjacency=adjacency.tolist(),
        horizons_minutes=manifest['spec']['horizons_minutes'],cadence_seconds=3600,
        lookback_steps=manifest['spec']['lookback_steps'],clock_basis=manifest['clock_basis'],
        dataset_id=dataset_id,dataset_manifest_sha256=expected_manifest_sha256,
        numeric_direction_convention=manifest['spec'].get('numeric_direction_convention'),
        direction_convention=manifest['spec'].get('numeric_direction_convention'),
        source_units_approved=False,historical_coordinates_approved=False,production_approved=False)
    return manifest,metadata


def subset_metadata(metadata,*,node_indices=None,feature_count=None,horizon_index=None):
    result=dict(metadata)
    if node_indices is not None:
        for key in ('node_ids','source_ids','coordinates','coordinate_evidence'):
            result[key]=[metadata[key][i] for i in node_indices]
        result['adjacency']=np.asarray(metadata['adjacency'])[np.ix_(node_indices,node_indices)].tolist()
    if feature_count is not None:result['feature_ids']=metadata['feature_ids'][:feature_count]
    if horizon_index is not None:result['horizons_minutes']=[metadata['horizons_minutes'][horizon_index]]
    return result


def validate_packet(packet,manifest,split):
    x,y=packet['x'],packet['y'];O=len(x);N=manifest['node_count'];F=len(manifest['features']);D=manifest['component_count']
    H=len(manifest['spec']['horizons_minutes']);L=manifest['spec']['lookback_steps']
    if x.shape!=(O,N,L,F) or y.shape!=(O,N,H,D) or not O or not np.isfinite(x).all() or not np.isfinite(y).all():
        raise FusionBenchmarkError('FUSION_PACKET_SHAPE_OR_FINITE_INVALID')
    if packet['origin_times'].shape!=(O,) or packet['target_times'].shape!=(O,H) or packet['pair_ids'].shape!=(O,) or len(set(packet['pair_ids'].tolist()))!=O:
        raise FusionBenchmarkError('FUSION_COMMON_AXES_INVALID')
    w=manifest['spec']['window'];low,high={'TRAIN':('start','train_end'),'VALIDATION':('train_end','validation_end'),'TEST':('validation_end','end')}[split]
    origins=list(map(native,packet['origin_times']));targets=[[native(t) for t in row] for row in packet['target_times']]
    if origins!=sorted(set(origins)):raise FusionBenchmarkError('FUSION_ORIGINS_NOT_UNIQUE_ORDERED')
    for origin,ts in zip(origins,targets):
        if not native(w[low])<=origin<native(w[high]) or origin-timedelta(hours=L-1)<native(w['start']):
            raise FusionBenchmarkError('FUSION_INPUT_ORIGIN_SPLIT_LEAKAGE')
        if any(t!=origin+timedelta(minutes=h) or t>=native(w[high]) for t,h in zip(ts,manifest['spec']['horizons_minutes'])):
            raise FusionBenchmarkError('FUSION_TARGET_SPLIT_LEAKAGE')
    return packet


def candidates(model_ids,parameters=None):
    catalogue={m.get('model_id',m.get('id')):m for m in models().available_models()}
    selected=model_ids or [key for key,value in catalogue.items() if value.get('status')=='AVAILABLE']
    if not isinstance(selected,list) or not selected or len(set(selected))!=len(selected) or set(selected)-set(catalogue):
        raise FusionBenchmarkError('FUSION_MODEL_SELECTION_INVALID')
    if 'Persistence' not in selected:selected=['Persistence',*selected]
    parameters=parameters or {};result=[];not_applicable=[]
    for name in selected:
        for scope in ('LOCAL','POOLED'):
            if scope=='LOCAL' and name in _GRAPH:
                not_applicable.append(dict(family=name,scope=scope,reason='SPATIAL_MODELS_REQUIRE_JOINT_NODES'));continue
            for feature_set in ('UNIVARIATE','MULTIVARIATE'):
                params=[dict(parameters.get(name,{}),alpha=a) for a in (.1,1.,10.)] if name=='Ridge' else [parameters.get(name,{})]
                for parameter in params:
                    group=dict(family=name,scope=scope,feature_set=feature_set,parameters=parameter)
                    group_id='fg-'+digest(group)[:24]
                    for seed in SEEDS:
                        item=dict(group,group_id=group_id,seed=seed,catalogue=catalogue[name])
                        item['model_id']='fm-'+digest(item)[:24];result.append(item)
    return result,not_applicable


def create_campaign(dataset_id,expected_manifest_sha256,*,model_ids=None,parameters=None,root=None,data_root=None):
    manifest,metadata=descriptor(dataset_id,expected_manifest_sha256,data_root=data_root)
    specs,not_applicable=candidates(model_ids,parameters)
    env=environment()
    protocol=dict(seeds=SEEDS,max_epochs=300,min_epochs=30,patience=20,learning_rate=.001,
        batch_size=128,hidden_size=16,cadence_seconds=3600,horizons_minutes=metadata['horizons_minutes'],
        selection='MEAN_VALIDATION_LOSS_ACROSS_ALL_THREE_PREDECLARED_SEEDS',test_used_for_selection=False,
        source_scaling='TRAIN_ONLY',station_generalization='KNOWN_NODES_ONLY_HOLDOUT_NOT_EXECUTED',
        no_future_neighbor_observations=True,unseen_test_claimed=False)
    plan=dict(schema_version=VERSION,dataset_id=dataset_id,dataset_manifest_sha256=expected_manifest_sha256,
        data_root=str(Path(data_root or data().ROOT).resolve()),metadata=metadata,protocol=protocol,
        candidates=specs,not_applicable=not_applicable,environment_sha256=digest(env),markers=MARKERS)
    cid='fusion-'+digest(plan)[:24];directory=folder(cid,root)
    save(directory/'environment.json',env,immutable=True);p=save(directory/'plan.json',plan,immutable=True)
    if not (directory/'status.json').exists():save(directory/'status.json',dict(schema_version=VERSION,campaign_id=cid,
        status='QUEUED',phase='TRAIN_VALIDATION',plan_sha256=p,created_at=now(),models={},selection_frozen=False,test_evaluated=False))
    return get_campaign(cid,root=root)


def _prediction(artifacts,x,metadata,scope,feature_count):
    x=x[...,:feature_count];meta=subset_metadata(metadata,feature_count=feature_count);values=[]
    for index,artifact in enumerate(artifacts):
        node_indices=[index] if scope=='LOCAL' else None
        selected=x[:,index:index+1] if scope=='LOCAL' else x
        m=subset_metadata(meta,node_indices=node_indices)
        model=models().load_model(artifact,metadata=m)
        values.append(np.asarray(model.predict(selected,metadata=m),dtype=float))
    prediction=np.concatenate(values,axis=1) if scope=='LOCAL' else values[0]
    expected=(len(x),len(metadata['node_ids']),len(metadata['horizons_minutes']),len(metadata['target_components']))
    if prediction.shape!=expected or not np.isfinite(prediction).all():raise FusionBenchmarkError('FUSION_MODEL_PREDICTION_INVALID')
    return prediction


def _baseline(packet,D,H):return np.repeat(packet['x'][:,:,-1:,:D],H,axis=2)


def _fit(directory,spec,train,validation,plan,progress):
    path=directory/'models'/spec['model_id'];path.mkdir(parents=True,exist_ok=True);meta=plan['metadata']
    fc=len(meta['target_components']) if spec['feature_set']=='UNIVARIATE' else len(meta['feature_ids'])
    result_path=path/'result.json';expected=dict(dataset_id=plan['dataset_id'],dataset_manifest_sha256=plan['dataset_manifest_sha256'],
        spec_sha256=digest(spec),validation_pair_ids_sha256=digest(validation['pair_ids'].tolist()))
    if result_path.exists():
        result=read(result_path)
        if any(result.get(k)!=v for k,v in expected.items()):raise FusionBenchmarkError('FUSION_RESUME_BINDING_CHANGED')
        if result['status']!='SUCCEEDED':return result
        prediction=_prediction(result['artifacts'],validation['x'],meta,spec['scope'],fc)
        d=result['validation_predictions'];file=path/d['name']
        if sha(file)!=d['sha256']:raise FusionBenchmarkError('FUSION_RESUMED_PREDICTIONS_CHANGED')
        with np.load(file,allow_pickle=False) as saved:
            if not np.allclose(prediction,saved['prediction'],rtol=1e-6,atol=1e-6):raise FusionBenchmarkError('FUSION_RESUMED_RELOAD_DIFFERS')
        return result
    if spec['catalogue'].get('status')!='AVAILABLE':
        result=dict(expected,model_id=spec['model_id'],status='BLOCKED',reason=spec['catalogue'].get('reason','MODEL_UNAVAILABLE'))
        save(result_path,result,immutable=True);return result
    attempts=len(list(path.glob('attempt-*.json')));attempt=path/f'attempt-{attempts+1:04}.json'
    save(attempt,dict(status='RUNNING',started_at=now(),test_opened=False))
    artifacts=[];summaries=[];predictions=[];begin=time.perf_counter()
    try:
        for node in range(len(meta['node_ids'])) if spec['scope']=='LOCAL' else [None]:
            nodes=[node] if node is not None else None;m=subset_metadata(meta,node_indices=nodes,feature_count=fc)
            tx=train['x'][:,node:node+1,...,:fc] if node is not None else train['x'][...,:fc]
            ty=train['y'][:,node:node+1] if node is not None else train['y']
            vx=validation['x'][:,node:node+1,...,:fc] if node is not None else validation['x'][...,:fc]
            vy=validation['y'][:,node:node+1] if node is not None else validation['y']
            config={key:plan['protocol'][key] for key in ('max_epochs','min_epochs','patience','learning_rate','batch_size',
                    'hidden_size','cadence_seconds','horizons_minutes')}
            config.update(seed=spec['seed'],target_dimensions=len(meta['target_components']))
            call_spec=dict(model_id=spec['family'],parameters=spec['parameters'],seed=spec['seed'],scope=spec['scope'],config=config)
            def callback(event):
                info={k:v for k,v in event.items() if isinstance(v,(str,int,float,bool,type(None)))}
                if node is not None:info['node_id']=meta['node_ids'][node]
                save(attempt,dict(status='RUNNING',training=info,test_opened=False));progress(info)
            fitted=models().fit_model(call_spec,tx,ty,vx,vy,m,path/(str(node) if node is not None else 'pooled'),callback)
            artifact=fitted['artifact']
            if sha(artifact['path'])!=artifact['sha256']:raise FusionBenchmarkError('FUSION_SAVED_MODEL_HASH_MISMATCH')
            loaded=models().load_model(artifact,metadata=m)
            replay=np.asarray(loaded.predict(vx,metadata=m),dtype=float)
            predicted=np.asarray(fitted['validation_predictions'],dtype=float)
            if replay.shape!=vy.shape or not np.isfinite(replay).all() or not np.allclose(replay,predicted,rtol=1e-6,atol=1e-6):
                raise FusionBenchmarkError('FUSION_FRESH_RELOAD_DIFFERS')
            artifacts.append(artifact);summaries.append(dict(node_id=meta['node_ids'][node] if node is not None else None,
                training_summary=fitted['training_summary'],runtime=fitted['runtime']))
            predictions.append(predicted)
        prediction=np.concatenate(predictions,axis=1) if spec['scope']=='LOCAL' else predictions[0]
        baseline=_baseline(validation,len(meta['target_components']),len(meta['horizons_minutes']))
        validation_metrics=models().evaluate(validation['y'],prediction,baseline,meta)
        result=dict(expected,model_id=spec['model_id'],status='SUCCEEDED',artifacts=artifacts,
            validation_predictions=save_npz(path/'validation-predictions.npz',prediction=prediction),validation=validation_metrics,
            training_summary=dict(node_summaries=summaries,independent_node_fits=spec['scope']=='LOCAL'),
            elapsed_seconds=time.perf_counter()-begin,fresh_checkpoint_reload_verified=True,
            train_rows=len(train['x']),validation_rows=len(validation['x']),completed_at=now(),test_used_for_fit=False)
        save(result_path,result,immutable=True);save(attempt,dict(status='SUCCEEDED',completed_at=now(),test_opened=False))
        return result
    except Exception as error:
        result=dict(expected,model_id=spec['model_id'],status='FAILED',error_type=type(error).__name__,
                    reason=getattr(error,'code','MODEL_FIT_OR_RELOAD_FAILED'),completed_at=now())
        save(result_path,result,immutable=True);save(attempt,result);return result


def _loss(actual,pred,baseline,metadata):
    value=float(models().evaluate(actual,pred,baseline,metadata)['selection_loss'])
    if not math.isfinite(value):raise FusionBenchmarkError('NONFINITE_VALIDATION_SELECTION_LOSS')
    return value


def _select(directory,plan,results,validation):
    meta=plan['metadata'];D=len(meta['target_components']);H=len(meta['horizons_minutes']);N=len(meta['node_ids'])
    baseline=_baseline(validation,D,H);groups=[];predictions={}
    for spec in plan['candidates']:
        result=results[spec['model_id']]
        if result['status']=='SUCCEEDED':
            d=result['validation_predictions'];file=directory/'models'/spec['model_id']/d['name']
            if sha(file)!=d['sha256']:raise FusionBenchmarkError('VALIDATION_PREDICTION_HASH_CHANGED')
            with np.load(file,allow_pickle=False) as stored:predictions[spec['model_id']]=stored['prediction'].copy()
    for gid in dict.fromkeys(spec['group_id'] for spec in plan['candidates']):
        specs=[s for s in plan['candidates'] if s['group_id']==gid];first=specs[0]
        complete=all(s['model_id'] in predictions for s in specs) and sorted(s['seed'] for s in specs)==SEEDS
        group={k:first[k] for k in ('group_id','family','scope','feature_set','parameters')}
        group.update(model_ids=[s['model_id'] for s in specs],status='SUCCEEDED' if complete else 'INCOMPLETE',validation={})
        if complete:
            losses=[results[s['model_id']]['validation']['selection_loss'] for s in specs]
            scores=[]
            for node in range(N):
                for h in range(H):
                    m=subset_metadata(meta,node_indices=[node],horizon_index=h)
                    values=[_loss(validation['y'][:,node:node+1,h:h+1],predictions[s['model_id']][:,node:node+1,h:h+1],baseline[:,node:node+1,h:h+1],m) for s in specs]
                    scores.append(dict(node_id=meta['node_ids'][node],horizon_minutes=meta['horizons_minutes'][h],
                        selection_loss_mean=float(np.mean(values)),selection_loss_std=float(np.std(values,ddof=1))))
            group['validation']=dict(selection_loss_mean=float(np.mean(losses)),selection_loss_std=float(np.std(losses,ddof=1)),per_node_horizon=scores)
        groups.append(group)
    eligible=[g for g in groups if g['status']=='SUCCEEDED']
    if not any(g['family']=='Persistence' for g in eligible):raise FusionBenchmarkError('FROZEN_THREE_SEED_PERSISTENCE_REQUIRED')
    node_winners={};global_winners={}
    for h in meta['horizons_minutes']:
        def score(group,node=None):
            return float(np.mean([r['selection_loss_mean'] for r in group['validation']['per_node_horizon'] if r['horizon_minutes']==h and (node is None or r['node_id']==node)]))
        global_winners[str(h)]=min(eligible,key=lambda g:(score(g),g['group_id']))['group_id']
        for node in meta['node_ids']:
            node_winners.setdefault(node,{})[str(h)]=min(eligible,key=lambda g:(score(g,node),g['group_id']))['group_id']
    return groups,global_winners,node_winners


def _reliability(directory,plan,test,predictions,ids,groups,selected,by_node,comparison,selector_sha):
    from app.services import fusion_reliability as reliability
    grouped={}
    for group in groups:
        if group['status']!='SUCCEEDED':continue
        specs=sorted((s for s in plan['candidates'] if s['group_id']==group['group_id']),key=lambda s:s['seed'])
        if [s['seed'] for s in specs]!=SEEDS:raise FusionBenchmarkError('RELIABILITY_FIXED_SEED_GROUP_CHANGED')
        grouped[group['group_id']]=np.stack([predictions[ids.index(s['model_id'])] for s in specs])
    baseline=next(g['group_id'] for g in groups if g['status']=='SUCCEEDED' and g['family']=='Persistence' and g['scope']=='LOCAL' and g['feature_set']=='UNIVARIATE')
    value=reliability.build_report(test['y'],grouped,baseline,test['origin_times'],test['target_times'],
        plan['metadata']['node_ids'],plan['metadata']['horizons_minutes'],test['pair_ids'],
        kind=plan['metadata']['target_type'],selected_by_horizon=selected,selected_by_station_horizon=by_node,n_resamples=2000)
    payload=dict(schema_version='fusion-reliability-1',dataset_id=plan['dataset_id'],dataset_manifest_sha256=plan['dataset_manifest_sha256'],
        selector_sha256=selector_sha,comparison_sha256=comparison['sha256'],analysis_source_sha256=sha(reliability.__file__),
        report=value,markers=MARKERS)
    return save(directory/'reliability.json',payload,immutable=True)


@contextmanager
def lease(directory):
    from app.scripts.observe_observation_campaign import observer_lock
    with observer_lock(directory/'control'):yield


def run_campaign(campaign_id,*,root=None,max_candidates=None):
    try:return _execute_campaign(campaign_id,root=root,max_candidates=max_candidates)
    except Exception as error:
        if getattr(error,'code',None)=='OBSERVER_ALREADY_RUNNING':
            raise FusionBenchmarkError('FUSION_WORKER_ALREADY_RUNNING',409) from None
        directory=folder(campaign_id,root);path=directory/'status.json'
        if path.exists():
            state=read(path);state.update(status='FAILED',phase='FAILED',updated_at=now(),
                error=dict(code=getattr(error,'code','FUSION_EXECUTION_FAILED'),type=type(error).__name__))
            save(path,state)
        raise


def _execute_campaign(campaign_id,*,root=None,max_candidates=None):
    directory=folder(campaign_id,root);plan=read(directory/'plan.json');state=read(directory/'status.json')
    if sha(directory/'plan.json')!=state['plan_sha256'] or digest(environment())!=plan['environment_sha256']:
        raise FusionBenchmarkError('FUSION_PLAN_OR_EXECUTION_ENVIRONMENT_CHANGED')
    if max_candidates is not None and (type(max_candidates)is not int or max_candidates<1):raise FusionBenchmarkError('MAX_CANDIDATES_INVALID')
    with lease(directory):
        state.update(status='RUNNING',phase='TRAIN_VALIDATION',worker_pid=os.getpid(),worker_create_time=psutil.Process().create_time())
        def update(**values):state.update(values,updated_at=now());save(directory/'status.json',state)
        manifest,meta=descriptor(plan['dataset_id'],plan['dataset_manifest_sha256'],data_root=plan['data_root'])
        packets={split:validate_packet(data().load_split(plan['dataset_id'],split,expected_manifest_sha256=plan['dataset_manifest_sha256'],output_root=plan['data_root']),manifest,split) for split in ('TRAIN','VALIDATION')}
        val_sha=digest(dict(dataset_manifest_sha256=plan['dataset_manifest_sha256'],split=manifest['splits']['VALIDATION']))
        update(validation_snapshot_sha256=val_sha)
        results={};new=0
        for spec in plan['candidates']:
            existing=(directory/'models'/spec['model_id']/'result.json').exists()
            if not existing and max_candidates is not None and new>=max_candidates:
                update(status='PAUSED',phase='TRAIN_VALIDATION');return get_campaign(campaign_id,root=root)
            update(current_model_id=spec['model_id'])
            result=_fit(directory,spec,packets['TRAIN'],packets['VALIDATION'],plan,lambda event:update(training=event))
            results[spec['model_id']]=result
            state['models'][spec['model_id']]={k:result[k] for k in ('status','reason','error_type') if k in result}
            update(completed_candidates=sum(v['status']=='SUCCEEDED' for v in results.values()),failed_candidates=sum(v['status']=='FAILED' for v in results.values()))
            if not existing:new+=1
        groups,selected,by_node=_select(directory,plan,results,packets['VALIDATION'])
        selector=dict(schema_version=VERSION,campaign_id=campaign_id,dataset_id=plan['dataset_id'],dataset_manifest_sha256=plan['dataset_manifest_sha256'],
            plan_sha256=state['plan_sha256'],environment_sha256=plan['environment_sha256'],selection_basis='VALIDATION_ONLY',test_used=False,
            all_candidates_closed=True,validation_pair_ids_sha256=digest(packets['VALIDATION']['pair_ids'].tolist()),
            candidate_manifests={mid:dict(path=str(directory/'models'/mid/'result.json'),sha256=sha(directory/'models'/mid/'result.json'),status=r['status']) for mid,r in results.items()},
            artifacts={mid:r['artifacts'] for mid,r in results.items() if r['status']=='SUCCEEDED'},groups=groups,
            selected_by_horizon=selected,selected_by_node_horizon=by_node,group_method=plan['protocol']['selection'])
        selector_sha=save(directory/'selector.json',selector,immutable=True)
        update(selection_frozen=True,selector_sha256=selector_sha,selected_by_horizon=selected,selected_by_node_horizon=by_node,phase='MATERIALIZING_TEST')
        release=data().materialize_test(plan['dataset_id'],expected_manifest_sha256=plan['dataset_manifest_sha256'],
            selector_path=directory/'selector.json',selector_sha256=selector_sha,output_root=plan['data_root'])
        test=validate_packet(data().load_split(plan['dataset_id'],'TEST',expected_manifest_sha256=plan['dataset_manifest_sha256'],output_root=plan['data_root'],allow_test=True),manifest,'TEST')
        update(phase='EVALUATING_TEST')
        predictions=[];evaluated=[];ids=[];baseline=_baseline(test,len(meta['target_components']),len(meta['horizons_minutes']))
        for spec in plan['candidates']:
            r=results[spec['model_id']]
            if r['status']!='SUCCEEDED':continue
            fc=len(meta['target_components']) if spec['feature_set']=='UNIVARIATE' else len(meta['feature_ids'])
            prediction=_prediction(r['artifacts'],test['x'],meta,spec['scope'],fc)
            evaluated.append(dict(r,test=models().evaluate(test['y'],prediction,baseline,meta)))
            predictions.append(prediction);ids.append(spec['model_id'])
        comparison=save_npz(directory/'test-predictions.npz',actual=test['y'],predictions=np.stack(predictions),
            model_ids=np.asarray(ids),origin_times=test['origin_times'],target_times=test['target_times'],pair_ids=test['pair_ids'])
        update(phase='ESTIMATING_RELIABILITY')
        reliability_sha=_reliability(directory,plan,test,predictions,ids,groups,selected,by_node,comparison,selector_sha)
        report=dict(schema_version=VERSION,campaign_id=campaign_id,dataset_id=plan['dataset_id'],dataset_manifest_sha256=plan['dataset_manifest_sha256'],
            plan_sha256=state['plan_sha256'],environment_sha256=plan['environment_sha256'],selector_sha256=selector_sha,
            test_release_sha256=sha(Path(plan['data_root'])/plan['dataset_id']/'test-release.json'),comparison=comparison,
            models=evaluated,groups=groups,selected_by_horizon=selected,selected_by_node_horizon=by_node,
            split_counts={s:len(p['x']) for s,p in dict(packets,TEST=test).items()},metadata=meta,
            protocol=plan['protocol'],not_applicable=plan['not_applicable'],test_used_for_selection=False,
            reliability_sha256=reliability_sha,
            source_units_approved=False,station_holdout=dict(status='NOT_EXECUTED',scope='KNOWN_NODE_FORECASTING_ONLY'),
            optimality_claim=False,markers=MARKERS)
        report_sha=save(directory/'report.json',report,immutable=True)
        update(report_sha256=report_sha,comparison_sha256=comparison['sha256'],reliability_sha256=reliability_sha,test_evaluated=True,
            status='PARTIAL' if any(r['status']!='SUCCEEDED' for r in results.values()) else 'SUCCEEDED',phase='COMPLETE',completed_at=now())
    return get_campaign(campaign_id,root=root)


def _summary(value):
    result={k:v for k,v in value.items() if k!='node_summaries'}
    summaries=[]
    for node in value.get('node_summaries',[]):
        raw=node['training_summary'];history=raw.get('history',raw.get('epoch_curve',[]))
        summaries.append(dict(node_id=node['node_id'],training_summary={k:v for k,v in raw.items() if k not in {'history','epoch_curve'}},
                              history_preview=history[-12:],history_rows=len(history),runtime=node['runtime']))
    result['node_summaries']=summaries;return result


def get_campaign(campaign_id,*,root=None):
    directory=folder(campaign_id,root)
    try:state=read(directory/'status.json');plan=read(directory/'plan.json')
    except FileNotFoundError:raise FusionBenchmarkError('FUSION_CAMPAIGN_NOT_FOUND',404) from None
    if sha(directory/'plan.json')!=state['plan_sha256']:raise FusionBenchmarkError('FUSION_PLAN_CHANGED')
    manifest,meta=descriptor(plan['dataset_id'],plan['dataset_manifest_sha256'],data_root=plan['data_root'])
    report=None
    if state.get('test_evaluated'):
        if sha(directory/'report.json')!=state['report_sha256']:raise FusionBenchmarkError('FUSION_REPORT_CHANGED')
        report=read(directory/'report.json')
    result_map={r['model_id']:r for r in report['models']} if report else {}
    result=[]
    for spec in plan['candidates']:
        file=directory/'models'/spec['model_id']/'result.json'
        raw=result_map.get(spec['model_id']) or (read(file) if file.exists() else {})
        item={k:spec[k] for k in ('model_id','group_id','family','scope','feature_set','seed','parameters')}
        item.update(status=raw.get('status','QUEUED'))
        item.update({k:raw[k] for k in ('validation','test','elapsed_seconds','train_rows','validation_rows','reason','error_type') if k in raw})
        if raw.get('artifacts'):item['artifact_sha256']=digest([a['sha256'] for a in raw['artifacts']])
        if raw.get('training_summary'):item['training_summary']=_summary(raw['training_summary'])
        result.append(item)
    counts={k:v['rows'] for k,v in manifest['splits'].items()}
    if report:counts=report['split_counts']
    dataset=dict(dataset_id=plan['dataset_id'],manifest_sha256=plan['dataset_manifest_sha256'],target_type=manifest['target_type'],
        representation=meta['representation'],target_components=meta['target_components'],features=manifest['features'],node_ids=meta['node_ids'],
        nodes=[{k:n[k] for k in ('station','source','grain','coordinates','coordinate_evidence')} for n in manifest['nodes']],
        lookback_steps=meta['lookback_steps'],horizons_minutes=meta['horizons_minutes'],clock_basis=meta['clock_basis'],
        window=manifest['spec']['window'],
        split_counts=counts,split_coverage={k:v['coverage'] for k,v in manifest['splits'].items()},source_units_approved=False)
    return dict(schema_version=VERSION,campaign_id=campaign_id,**{k:state.get(k) for k in ('status','phase','plan_sha256','created_at','updated_at',
        'completed_at','current_model_id','training','selection_frozen','test_evaluated','selected_by_horizon','selected_by_node_horizon','validation_snapshot_sha256','report_sha256','comparison_sha256','reliability_sha256')},
        environment_sha256=plan['environment_sha256'],dataset=dataset,protocol=plan['protocol'],models=result,
        groups=report['groups'] if report else (read(directory/'selector.json')['groups'] if (directory/'selector.json').exists() else []),
        total_candidates=len(result),completed_candidates=sum(r['status']=='SUCCEEDED' for r in result),failed_candidates=sum(r['status']=='FAILED' for r in result),
        not_applicable=plan['not_applicable'],optimality_claim=False,markers=MARKERS)


def list_campaigns(*,root=None):
    result=[]
    for p in sorted(Path(root or ROOT).glob('fusion-*')):
        if not ID.fullmatch(p.name) or not (p/'status.json').exists():continue
        value=get_campaign(p.name,root=root)
        result.append({k:value[k] for k in ('campaign_id','status','phase','dataset','created_at','updated_at','total_candidates','completed_candidates','failed_candidates','selection_frozen','test_evaluated','report_sha256')})
    return dict(schema_version=VERSION,campaigns=result,markers=MARKERS)


def get_reliability(campaign_id,*,root=None):
    campaign=get_campaign(campaign_id,root=root);directory=folder(campaign_id,root)
    if not campaign['test_evaluated']:raise FusionBenchmarkError('FUSION_TEST_NOT_READY')
    if sha(directory/'reliability.json')!=campaign['reliability_sha256']:raise FusionBenchmarkError('FUSION_RELIABILITY_CHANGED')
    payload=read(directory/'reliability.json')
    if (payload['dataset_manifest_sha256']!=campaign['dataset']['manifest_sha256']
        or payload['comparison_sha256']!=campaign['comparison_sha256']):raise FusionBenchmarkError('FUSION_RELIABILITY_CONTEXT_CHANGED')
    return dict(payload,campaign_id=campaign_id,report_sha256=campaign['report_sha256'])


def compare(campaign_id,expected_report_sha256,model_ids=None,node_index=0,horizon_hours=1,split='TEST',limit=2000,offset=0,*,root=None):
    public=get_campaign(campaign_id,root=root);directory=folder(campaign_id,root);plan=read(directory/'plan.json');meta=plan['metadata']
    if (type(node_index)is not int or not 0<=node_index<len(meta['node_ids']) or type(limit)is not int or not 1<=limit<=2000
        or type(offset)is not int or not 0<=offset<=100000 or isinstance(horizon_hours,bool) or not isinstance(horizon_hours,(int,float)) or not math.isfinite(horizon_hours)
        or horizon_hours*60 not in meta['horizons_minutes']):raise FusionBenchmarkError('FUSION_COMPARE_SCOPE_INVALID')
    h=meta['horizons_minutes'].index(horizon_hours*60)
    if split=='TEST':
        if not public['test_evaluated'] or not public['selection_frozen']:raise FusionBenchmarkError('FUSION_TEST_NOT_READY')
        if expected_report_sha256!=public['report_sha256']:raise FusionBenchmarkError('FUSION_REPORT_STALE')
        report=read(directory/'report.json');d=report['comparison'];file=directory/d['name']
        if sha(file)!=d['sha256'] or sha(directory/'selector.json')!=report['selector_sha256']:raise FusionBenchmarkError('FUSION_COMPARISON_OR_SELECTOR_CHANGED')
        with np.load(file,allow_pickle=False) as f:arrays={k:f[k] for k in f.files}
        all_ids=arrays['model_ids'].tolist();all_prediction=arrays['predictions'];actual=arrays['actual']
        origins=arrays['origin_times'];targets=arrays['target_times'];pairs=arrays['pair_ids'];comparison_sha=d['sha256'];snapshot_sha=report['test_release_sha256']
        scored={r['model_id']:r['test'] for r in report['models']}
    elif split=='VALIDATION':
        if expected_report_sha256!=public['validation_snapshot_sha256']:raise FusionBenchmarkError('FUSION_VALIDATION_STALE')
        manifest,_=descriptor(plan['dataset_id'],plan['dataset_manifest_sha256'],data_root=plan['data_root'])
        packet=data().load_split(plan['dataset_id'],'VALIDATION',expected_manifest_sha256=plan['dataset_manifest_sha256'],output_root=plan['data_root'])
        validate_packet(packet,manifest,'VALIDATION');actual=packet['y'];origins=packet['origin_times'];targets=packet['target_times'];pairs=packet['pair_ids']
        all_ids=[];pred=[];scored={};hashes={}
        for model in public['models']:
            if model['status']!='SUCCEEDED':continue
            mid=model['model_id'];r=read(directory/'models'/mid/'result.json');d=r['validation_predictions'];file=directory/'models'/mid/d['name']
            if sha(file)!=d['sha256']:raise FusionBenchmarkError('FUSION_VALIDATION_PREDICTIONS_CHANGED')
            with np.load(file,allow_pickle=False) as f:pred.append(f['prediction'].copy())
            all_ids.append(mid);scored[mid]=r['validation'];hashes[mid]=d['sha256']
        if not all_ids:raise FusionBenchmarkError('FUSION_VALIDATION_NOT_READY')
        all_prediction=np.stack(pred);comparison_sha=digest(hashes);snapshot_sha=public['validation_snapshot_sha256']
    else:raise FusionBenchmarkError('FUSION_COMPARE_SPLIT_INVALID')
    selected=model_ids or all_ids[:30]
    if not isinstance(selected,list) or not selected or len(selected)>30 or len(set(selected))!=len(selected) or set(selected)-set(all_ids):
        raise FusionBenchmarkError('FUSION_COMPARE_MODELS_INVALID')
    rows=[]
    for i in range(offset,min(len(actual),offset+limit)):
        a=actual[i,node_index,h];p={mid:all_prediction[all_ids.index(mid),i,node_index,h] for mid in selected}
        display_a=models().decode_prediction(a,meta);display_p={mid:models().decode_prediction(v,meta) for mid,v in p.items()}
        error={mid:(float((float(v)-float(display_a)+180)%360-180) if meta['representation']=='CIRCULAR' else safe(np.asarray(v)-np.asarray(display_a))) for mid,v in display_p.items()}
        rows.append(dict(pair_id=str(pairs[i]),origin_time=str(origins[i]),target_time=str(targets[i,h]),actual=a.tolist(),
            predictions={mid:value.tolist() for mid,value in p.items()},display_actual=safe(display_a),display_predictions=safe(display_p),display_errors=error))
    metrics=[]
    baseline_id=next(s['model_id'] for s in plan['candidates'] if s['family']=='Persistence' and s['model_id'] in all_ids)
    for mid in selected:
        # Compute through the one typed metric implementation on the entire
        # exact node/horizon population, irrespective of visible pagination.
        m=subset_metadata(meta,node_indices=[node_index],horizon_index=h)
        a=actual[:,node_index:node_index+1,h:h+1]
        p=all_prediction[all_ids.index(mid),:,node_index:node_index+1,h:h+1]
        base=all_prediction[all_ids.index(baseline_id),:,node_index:node_index+1,h:h+1]
        part=models().evaluate(a,p,base,m)['global']
        metrics.append(dict(model_id=mid,**part))
    return safe(dict(schema_version='fusion-comparison-1',campaign_id=campaign_id,dataset_id=plan['dataset_id'],dataset_manifest_sha256=plan['dataset_manifest_sha256'],
        report_sha256=expected_report_sha256,snapshot_sha256=snapshot_sha,split=split,node_index=node_index,node_id=meta['node_ids'][node_index],horizon_hours=horizon_hours,
        target_type=meta['target_type'],target_components=meta['target_components'],rows=rows,metrics=metrics,
        metrics_scope='ENTIRE_FIXED_SPLIT_POPULATION_NOT_DISPLAY_PAGE',selected_group_id=(public['selected_by_node_horizon'] or {}).get(meta['node_ids'][node_index],{}).get(str(int(horizon_hours*60))),
        selection_basis='VALIDATION_ONLY' if public['selection_frozen'] else 'VALIDATION_NOT_FROZEN',
        comparison_sha256=comparison_sha,total_rows=len(actual),returned_rows=len(rows),offset=offset,markers=MARKERS))
