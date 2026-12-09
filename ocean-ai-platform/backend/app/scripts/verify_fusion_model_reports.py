"""Read-only verification of completed typed fusion studies; never fits models.

Metrics and selectors are recomputed separately. Saved-model replay necessarily
uses the same SHA-verified adapter loader; this does not constitute independent
reimplementation of each forecasting architecture. Private receipts contain
hashes/aggregates, never original observation rows or model coefficients.
"""
from __future__ import annotations
import os
for _name in ('OMP_NUM_THREADS','MKL_NUM_THREADS','OPENBLAS_NUM_THREADS','NUMEXPR_NUM_THREADS'):os.environ[_name]='1'

import argparse
from datetime import datetime
import gzip
import hashlib
import importlib.metadata
import json
import math
from pathlib import Path
import re
import secrets

import numpy as np

from app.core.atomic_io import replace_with_retry
from app.ml.fusion import load_model
from app.ml.fusion.metrics import representation

ROOT=Path('D:/AI_Observation/outputs/fusion-benchmarks')
EVIDENCE=Path('D:/AI_Observation/outputs/fusion-study-20261209')
DATA=EVIDENCE
ID=re.compile(r'fusion-[0-9a-f]{24}')
VERSION='independent-fusion-campaign-verification-1'


class VerificationError(ValueError):pass


def canonical(value):return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
def digest(value):return hashlib.sha256(canonical(value)).hexdigest()
def sha(path):
    with Path(path).open('rb')as stream:return hashlib.file_digest(stream,'sha256').hexdigest()
def read(path):
    if Path(path).stat().st_size>128_000_000:raise VerificationError('FUSION_VERIFICATION_JSON_RESOURCE_BOUND')
    return json.loads(Path(path).read_bytes())
def safe(path,root):
    path=Path(path).absolute();root=Path(root).absolute()
    if not path.resolve().is_relative_to(root.resolve()):raise VerificationError('FUSION_VERIFICATION_PATH_ESCAPE')
    if any(p.is_symlink()or getattr(p,'is_junction',lambda:False)()for p in [path,*path.parents]):raise VerificationError('FUSION_VERIFICATION_REPARSE_REJECTED')
    return path
def packet(path):
    with np.load(path,allow_pickle=False)as source:return{k:source[k].copy()for k in source.files}
def publish(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);temporary=path.with_name(path.name+'.'+secrets.token_hex(8)+'.tmp')
    try:
        with temporary.open('xb')as stream:stream.write(canonical(value));stream.flush();os.fsync(stream.fileno())
        replace_with_retry(temporary,path)
    finally:temporary.unlink(missing_ok=True)


class Checks:
    def __init__(self):self.count=0;self.max_metric_difference=0.;self.max_replay_difference=0.;self.max_replay_relative=0.;self.max_scaler_difference=0.
    def require(self,value,code):
        self.count+=1
        if not value:raise VerificationError(code)
    def near(self,a,b,code,*,atol=1e-9,rtol=1e-9,category='metric'):
        if a is None or b is None:
            self.require(a is None and b is None,code);return
        a,b=np.asarray(a,dtype=np.float64),np.asarray(b,dtype=np.float64)
        self.require(a.shape==b.shape and np.isfinite(a).all()and np.isfinite(b).all(),code)
        difference=float(np.max(np.abs(a-b)))if a.size else 0.
        if category=='metric':self.max_metric_difference=max(self.max_metric_difference,difference)
        elif category=='scaler':self.max_scaler_difference=max(self.max_scaler_difference,difference)
        else:
            self.max_replay_difference=max(self.max_replay_difference,difference)
            self.max_replay_relative=max(self.max_replay_relative,float(np.max(np.abs(a-b)/np.maximum(np.abs(b),1e-12))))
        self.count+=int(a.size)
        if not np.allclose(a,b,atol=atol,rtol=rtol):raise VerificationError(code)


def _normalize(y,kind):
    if kind=='CIRCULAR':
        norm=np.linalg.norm(y,axis=-1,keepdims=True)
        if np.any(norm<=1e-12):raise VerificationError('FUSION_VERIFICATION_UNDEFINED_DIRECTION')
        return y/norm
    return y


def independent_metrics(actual,prediction,baseline,kind):
    error=prediction-actual;result=dict(samples=int(np.prod(actual.shape[:-1])),r2=None)
    if kind=='CIRCULAR':
        def errors(value):return(np.rad2deg(np.arctan2(value[...,0],value[...,1])-np.arctan2(actual[...,0],actual[...,1]))+180)%360-180
        error=errors(prediction);base=errors(baseline)
        sine,cosine=np.sin(np.deg2rad(error)).mean(),np.cos(np.deg2rad(error)).mean()
        result.update(mae=float(np.abs(error).mean()),rmse=float(np.sqrt(np.mean(error**2))),
            bias=float(np.rad2deg(np.arctan2(sine,cosine)))if math.hypot(sine,cosine)>1e-12 else None,
            wrapped_signed_mean_bias=float(error.mean()),error_resultant_length=float(math.hypot(sine,cosine)))
        reference=float(np.sqrt(np.mean(base**2)))
    elif kind=='VECTOR':
        norms=np.linalg.norm(error,axis=-1);bias=error.reshape(-1,2).mean(axis=0)
        result.update(mae=float(norms.mean()),rmse=float(np.sqrt(np.mean(norms**2))),bias=None,
            u_bias=float(bias[0]),v_bias=float(bias[1]),vector_bias_norm=float(np.linalg.norm(bias)),
            mean_vector_error_norm=float(norms.mean()),component_bias=bias.tolist(),
            u_rmse=float(np.sqrt(np.mean(error[...,0]**2))),v_rmse=float(np.sqrt(np.mean(error[...,1]**2))))
        speed=np.linalg.norm(prediction,axis=-1)-np.linalg.norm(actual,axis=-1)
        result.update(speed_mae=float(np.abs(speed).mean()),speed_rmse=float(np.sqrt(np.mean(speed**2))),speed_bias=float(speed.mean()))
        moving=np.linalg.norm(actual,axis=-1)>1e-12;undefined=moving&(np.linalg.norm(prediction,axis=-1)<=1e-12)
        result['direction_defined_actual_samples']=int(moving.sum())
        if moving.any()and not undefined.any():
            angular=(np.rad2deg(np.arctan2(prediction[moving,0],prediction[moving,1])-np.arctan2(actual[moving,0],actual[moving,1]))+180)%360-180
            sine,cosine=np.sin(np.deg2rad(angular)).mean(),np.cos(np.deg2rad(angular)).mean()
            result.update(direction_mae=float(np.abs(angular).mean()),direction_rmse=float(np.sqrt(np.mean(angular**2))),
                          direction_bias=float(np.rad2deg(np.arctan2(sine,cosine)))if math.hypot(sine,cosine)>1e-12 else None)
        else:result.update(direction_mae=None,direction_rmse=None,direction_bias=None)
        reference=float(np.sqrt(np.mean(np.sum((baseline-actual)**2,axis=-1))))
    else:
        variance=float(np.sum((actual-actual.mean())**2))
        result.update(mae=float(np.abs(error).mean()),rmse=float(np.sqrt(np.mean(error**2))),bias=float(error.mean()),
            r2=float(1-np.sum(error**2)/variance)if variance else None)
        reference=float(np.sqrt(np.mean((baseline-actual)**2)))
    result.update(selection_loss=result['mae'],baseline_rmse=reference,skill_vs_persistence=1-result['rmse']/reference if reference else None)
    return result


def verify_metrics(actual,prediction,baseline,metadata,stored,checks):
    kind=representation(metadata);expected=independent_metrics(actual,prediction,baseline,kind)
    def compare(saved,wanted):
        for key,value in wanted.items():checks.near(saved.get(key),value,'FUSION_VERIFICATION_METRIC_'+key)
    compare(stored['global'],expected);checks.near(stored['selection_loss'],expected['selection_loss'],'FUSION_VERIFICATION_SELECTION_LOSS')
    cells={}
    for n,node in enumerate(metadata['node_ids']):
        row=stored['per_node'][n];checks.require(row['node_id']==node,'FUSION_VERIFICATION_METRIC_NODE')
        compare(row,independent_metrics(actual[:,n],prediction[:,n],baseline[:,n],kind))
        for h,minutes in enumerate(metadata['horizons_minutes']):
            wanted=independent_metrics(actual[:,n,h],prediction[:,n,h],baseline[:,n,h],kind)
            entry=row['per_horizon'][h];checks.require(entry['horizon_minutes']==minutes,'FUSION_VERIFICATION_METRIC_NODE_HORIZON')
            compare(entry,wanted);cells[(node,minutes)]=wanted['mae']
    for h,minutes in enumerate(metadata['horizons_minutes']):
        row=stored['per_horizon'][h];checks.require(row['horizon_minutes']==minutes,'FUSION_VERIFICATION_METRIC_HORIZON')
        compare(row,independent_metrics(actual[:,:,h],prediction[:,:,h],baseline[:,:,h],kind))
    return cells


def _subset(metadata,nodes,features):
    result=dict(metadata)
    if nodes is not None:
        for key in ('node_ids','source_ids','coordinates','coordinate_evidence'):
            if key in result:result[key]=[metadata[key][i]for i in nodes]
        if'adjacency'in result:result['adjacency']=np.asarray(metadata['adjacency'])[np.ix_(nodes,nodes)].tolist()
    result['feature_ids']=metadata['feature_ids'][:features]
    return result


def verify_scalers(model,x,y,kind,checks):
    y=_normalize(y,kind)
    if model.base is not None:
        xx=x.reshape(len(x)*x.shape[1],-1);yy=y.reshape(len(y)*y.shape[1],-1)
        xm,xs=xx.mean(axis=0),xx.std(axis=0);ym,ys=yy.mean(axis=0),yy.std(axis=0)
        actual=(model.base.x_mean,model.base.x_scale,model.base.y_mean,model.base.y_scale)
    else:
        xm,xs=x.mean(axis=(0,1,2)),x.std(axis=(0,1,2));ym,ys=y.mean(axis=(0,1)),y.std(axis=(0,1))
        if kind=='CIRCULAR':ym,ys=np.zeros_like(ym),np.ones_like(ys)
        actual=model.scales
    expected=(xm,np.where(xs<1e-12,1.,xs),ym,np.where(ys<1e-12,1.,ys))
    for a,b in zip(actual,expected):checks.near(a,b,'FUSION_VERIFICATION_TRAIN_ONLY_SCALER',atol=1e-11,rtol=1e-11,category='scaler')


def _split(folder,descriptor,checks):
    arrays=safe(folder/descriptor['arrays']['name'],folder);membership=safe(folder/descriptor['membership']['name'],folder)
    checks.require(sha(arrays)==descriptor['arrays']['sha256']and sha(membership)==descriptor['membership']['sha256'],'FUSION_VERIFICATION_SPLIT_SHA')
    result=packet(arrays);rows=read(membership)
    checks.require(rows['membership_sha256']==digest(rows['rows']),'FUSION_VERIFICATION_MEMBERSHIP_DIGEST')
    checks.require(len(rows['rows'])==len(result['x'])==descriptor['rows'],'FUSION_VERIFICATION_SPLIT_ROWS')
    for i,row in enumerate(rows['rows']):
        checks.require(row['pair_id']==str(result['pair_ids'][i])and row['origin_time']==str(result['origin_times'][i])and row['target_times']==result['target_times'][i].tolist(),'FUSION_VERIFICATION_SPLIT_AXES')
        checks.require(bool(re.fullmatch('[0-9a-f]{64}',row['pair_id'])),'FUSION_VERIFICATION_PAIR_FORMAT')
    return result,rows['rows']


def _chronology(packet,rows,manifest,split,checks):
    w=manifest['spec']['window'];low,high={'TRAIN':('start','train_end'),'VALIDATION':('train_end','validation_end'),'TEST':('validation_end','end')}[split]
    first,last=datetime.fromisoformat(w[low]),datetime.fromisoformat(w[high]);horizons=manifest['spec']['horizons_minutes']
    N=manifest['node_count'];F=len(manifest['features']);D=manifest['component_count'];L=manifest['spec']['lookback_steps'];O=len(rows)
    checks.require(packet['x'].shape==(O,N,L,F)and packet['y'].shape==(O,N,len(horizons),D)and packet['seasonal'].shape==packet['y'].shape,'FUSION_VERIFICATION_PACKET_SHAPE')
    checks.require(all(np.isfinite(packet[k]).all()for k in ('x','y','seasonal'))and len(set(packet['pair_ids'].tolist()))==O,'FUSION_VERIFICATION_FINITE_COMMON_POPULATION')
    previous=None
    for row in rows:
        origin=datetime.fromisoformat(row['origin_time']);targets=[datetime.fromisoformat(t)for t in row['target_times']];past=[datetime.fromisoformat(t)for t in row['feature_times']]
        checks.require(row['split']==split and len(past)==L and len(targets)==len(horizons),'FUSION_VERIFICATION_MEMBERSHIP_SPLIT')
        identity=dict(nodes=[{key:node[key]for key in ('source','station','grain')}for node in manifest['spec']['nodes']],row={key:value for key,value in row.items()if key!='pair_id'})
        checks.require(digest(identity)==row['pair_id'],'FUSION_VERIFICATION_SOURCE_PAIR_DIGEST')
        checks.require(first<=origin<last and all(t<last for t in targets)and(previous is None or previous<origin),'FUSION_VERIFICATION_SPLIT_CLOCK_LEAKAGE')
        checks.require(past[-1]==origin and past[0]>=datetime.fromisoformat(w['start'])and all((b-a).total_seconds()==3600 for a,b in zip(past,past[1:])),'FUSION_VERIFICATION_PAST_CLOCKS')
        checks.require(all((t-origin).total_seconds()==h*60 for t,h in zip(targets,horizons)),'FUSION_VERIFICATION_HORIZON_CLOCKS');previous=origin
        periods=manifest['spec']['seasonal_period_minutes']*60
        for target,stamp in zip(targets,row['seasonal_times']):
            seasonal=datetime.fromisoformat(stamp)
            checks.require(seasonal<=origin and(origin-seasonal).total_seconds()<periods and(target-seasonal).total_seconds()%periods==0,'FUSION_VERIFICATION_LATEST_CAUSAL_SEASONAL')


def verify_source_inputs(manifest,release,splits,members,data_root,checks):
    """Bind every model input/label to hashed exact native-hour source caches.

    Original Parquet fresh full hashes are not repeated here: source stat/hash
    receipt chains and sampled raw-row evidence are separate from this complete
    derived-array check. No source QC/units/conventions are inferred.
    """
    source_hashes=set();cache_hashes={};maps={};receipts={}
    for phase,items in (('PRETEST',manifest['node_receipts']),('TEST',release['node_receipts'])):
        checks.require(len(items)==manifest['node_count'],'FUSION_VERIFICATION_SOURCE_NODE_COUNT')
        for n,receipt in enumerate(items):
            directory=safe(receipt['cache_directory'],data_root)
            ap=safe(directory/receipt['arrays']['name'],directory);lp=safe(directory/receipt['lineage']['name'],directory)
            checks.require(sha(ap)==receipt['arrays']['sha256']and sha(lp)==receipt['lineage']['sha256'],'FUSION_VERIFICATION_SOURCE_CACHE_SHA')
            cache_hashes[phase+':'+str(n)]=dict(arrays_sha256=receipt['arrays']['sha256'],lineage_sha256=receipt['lineage']['sha256'])
            with gzip.open(lp,'rt',encoding='utf-8')as stream:lineage=json.load(stream)
            checks.require(lineage['policies']==receipt['policies']and all(p['cadence_fit']=='TRAIN_CLOCKS_ONLY'for p in receipt['policies'].values()),'FUSION_VERIFICATION_SOURCE_POLICY')
            checks.require(receipt['node']['station']==manifest['nodes'][n]['station']and receipt['node']['source']==manifest['nodes'][n]['source'],'FUSION_VERIFICATION_SOURCE_EXACT_NODE')
            for source in lineage['source_files']:
                st=Path(source['path']).stat();checks.require(st.st_size==source['bytes']and st.st_mtime_ns==source['mtime_ns'],'FUSION_VERIFICATION_ORIGINAL_SOURCE_STAT')
                source_hashes.add(source['sha256'])
            hours=packet(ap);checks.require(len(hours['times'])==len(hours['values'])and np.isfinite(hours['values']).all(),'FUSION_VERIFICATION_SOURCE_HOUR_ARRAY')
            maps[(phase,n)]={str(t):row for t,row in zip(hours['times'],hours['values'])};receipts[(phase,n)]=receipt
    for n in range(manifest['node_count']):checks.require(receipts[('PRETEST',n)]['policies']==receipts[('TEST',n)]['policies'],'FUSION_VERIFICATION_TEST_CHANGED_TRAIN_CADENCE')
    for split,values in splits.items():
        phase='TEST'if split=='TEST'else'PRETEST'
        for n in range(manifest['node_count']):
            keys=receipts[(phase,n)]['feature_keys'];target=[keys.index(k)for k in manifest['target_components']]
            order=target+[i for i in range(len(keys))if i not in target];lookup=maps[(phase,n)]
            try:
                x=np.asarray([[lookup[t]for t in row['feature_times']]for row in members[split]])[:,:,order]
                y=np.asarray([[lookup[t]for t in row['target_times']]for row in members[split]])[:,:,target]
                seasonal=np.asarray([[lookup[t]for t in row['seasonal_times']]for row in members[split]])[:,:,target]
            except KeyError:raise VerificationError('FUSION_VERIFICATION_SOURCE_NATIVE_HOUR_MISSING')from None
            checks.near(values['x'][:,n],x,'FUSION_VERIFICATION_SOURCE_FEATURE_VALUES',atol=0,rtol=0,category='source')
            checks.near(values['y'][:,n],y,'FUSION_VERIFICATION_SOURCE_TARGET_VALUES',atol=0,rtol=0,category='source')
            checks.near(values['seasonal'][:,n],seasonal,'FUSION_VERIFICATION_SOURCE_SEASONAL_VALUES',atol=0,rtol=0,category='source')
    return dict(source_file_sha256s=sorted(source_hashes),source_hour_cache_sha256=cache_hashes)


def verify_checkpoint_loss(model,vx,vy,kind,checks):
    import torch
    torch.set_num_threads(1)
    target=_normalize(vy,kind)
    if model.base is not None:
        base=model.base;features=vx.reshape(len(vx)*vx.shape[1],-1)
        features=(features-base.x_mean)/base.x_scale
        target=(target.reshape(len(features),-1)-base.y_mean)/base.y_scale
        xx=torch.as_tensor(features.reshape(-1,vx.shape[2],vx.shape[3]),dtype=torch.float32)
        yy=torch.as_tensor(target,dtype=torch.float32);network=base.model
    else:
        xm,xs,ym,ys=model.scales
        xx=torch.as_tensor((vx-xm)/xs,dtype=torch.float32);yy=torch.as_tensor((target-ym)/ys,dtype=torch.float32);network=model.network
    total=0.;network.eval()
    with torch.no_grad():
        for at in range(0,len(xx),128):
            prediction=network(xx[at:at+128])
            if model.base is None and kind=='CIRCULAR':prediction=torch.nn.functional.normalize(prediction,p=2,dim=-1,eps=1e-12)
            total+=float(torch.mean((prediction-yy[at:at+128])**2))*len(xx[at:at+128])
    checks.near(model.manifest['training_summary']['best_validation_loss'],total/len(xx),'FUSION_VERIFICATION_BEST_CHECKPOINT_OBJECTIVE',atol=1e-7,rtol=1e-6)


def actual_hyperparameters(model,artifact_sha256,spec):
    """Extract fitted constructor/training settings, never weights or paths."""
    manifest=model.manifest;summary=manifest['training_summary'];config=manifest['config']
    actual=dict(lookback_steps=manifest['shape'][1],input_features=manifest['shape'][2],
                target_components=manifest['dimensions'],horizons_minutes=manifest['metadata']['horizons_minutes'],
                seed=int(model.base.seed)if model.base is not None else config['seed'])
    training={key:config.get(key)for key in ('max_epochs','min_epochs','patience','learning_rate','batch_size','hidden_size')}
    for key in ('actual_epochs','best_epoch','stop_reason','best_validation_loss'):
        if key in summary:training[key]=summary[key]
    training['sufficiently_trained']=summary.get('sufficiently_trained',summary.get('sufficient_training'))
    if model.base is not None:
        base=model.base;actual['parameters_in_saved_adapter']=base.parameters
        estimator=base.model
        if estimator is not None and hasattr(estimator,'get_params'):
            fitted=estimator.estimators_[0]if hasattr(estimator,'estimators_')else estimator
            actual['estimator_constructor']={key:value for key,value in fitted.get_params(deep=False).items()
                if value is None or isinstance(value,(str,int,float,bool))}
            if hasattr(estimator,'estimators_'):actual['target_fitted_iterations']=[int(e.n_iter_)for e in estimator.estimators_ if hasattr(e,'n_iter_')]
        network=estimator
        if hasattr(base,'hidden_size')and base.hidden_size is not None:actual['hidden_size']=base.hidden_size
        if summary.get('training_protocol'):training.update(summary['training_protocol'])
    else:network=model.network
    if network is not None and hasattr(network,'named_modules'):
        import torch
        modules=[]
        for name,module in network.named_modules():
            if isinstance(module,(torch.nn.LSTM,torch.nn.GRU)):
                modules.append(dict(name=name,type=type(module).__name__,hidden_size=module.hidden_size,
                    num_layers=module.num_layers,dropout=module.dropout,bidirectional=module.bidirectional))
            elif isinstance(module,torch.nn.Conv2d):
                modules.append(dict(name=name,type='Conv2d',input_channels=module.in_channels,output_channels=module.out_channels,
                    kernel_size=list(module.kernel_size),dilation=list(module.dilation),stride=list(module.stride)))
        if modules:actual['neural_module_configuration']=modules
        architecture=getattr(network,'model_metadata',{})
        if architecture.get('configuration'):actual['architecture_configuration']=architecture['configuration']
        if architecture.get('single_variate_limitation'):actual['single_variate_limitation']=architecture['single_variate_limitation']
    graph=summary.get('graph')
    if graph:
        actual['graph_configuration']=dict(k=graph['k'],method=graph['method'],
            directed_edges=int(np.count_nonzero(np.asarray(graph['adjacency']))),node_ids=graph['node_ids'],
            physical_connectivity_approved=False,learned_edge_gate='SIGMOID_MULTIPLIED_BY_FROZEN_DISTANCE_ADJACENCY')
    return dict(artifact_sha256=artifact_sha256,node_ids=manifest['metadata']['node_ids'],
                feature_ids=manifest['metadata']['feature_ids'],requested_parameters=spec['parameters'],
                actual_parameters=actual,training_configuration=training)


def verify_candidate(spec,result,train,validation,test,metadata,stored_test,model_root,checks,hyperparameters=None):
    D=len(metadata['target_components']);F=D if spec['feature_set']=='UNIVARIATE'else len(metadata['feature_ids']);kind=representation(metadata)
    checks.require(result['test_used_for_fit']is False and result['fresh_checkpoint_reload_verified']is True,'FUSION_VERIFICATION_FIT_USED_TEST')
    checks.require(result['validation_pair_ids_sha256']==digest(validation['pair_ids'].tolist()),'FUSION_VERIFICATION_CANDIDATE_VAL_PAIRING')
    val_descriptor=result['validation_predictions'];path=safe(model_root/'models'/spec['model_id']/val_descriptor['name'],model_root)
    checks.require(sha(path)==val_descriptor['sha256'],'FUSION_VERIFICATION_VAL_PREDICTION_SHA');saved_val=packet(path)['prediction']
    vv=[];tt=[];artifact_count=0
    for i,artifact in enumerate(result['artifacts']):
        nodes=[i]if spec['scope']=='LOCAL'else None;m=_subset(metadata,nodes,F)
        tx=train['x'][:,i:i+1,...,:F]if nodes is not None else train['x'][...,:F]
        ty=train['y'][:,i:i+1]if nodes is not None else train['y']
        vx=validation['x'][:,i:i+1,...,:F]if nodes is not None else validation['x'][...,:F]
        xx=(test['x'][:,i:i+1,...,:F]if nodes is not None else test['x'][...,:F])if test is not None else None
        safe(artifact['path'],model_root);checks.require(sha(artifact['path'])==artifact['sha256'],'FUSION_VERIFICATION_MODEL_SHA')
        model=load_model(artifact,metadata=m);verify_scalers(model,tx,ty,kind,checks)
        if hyperparameters is not None:hyperparameters.append(actual_hyperparameters(model,artifact['sha256'],spec))
        summary=model.manifest['training_summary'];checks.require(summary.get('test_used_for_training')is False,'FUSION_VERIFICATION_MODEL_USED_TEST')
        if spec['family']in{'LSTM','GRU','iTransformer','TemporalGRU','TemporalCNN_NoGraph','TemporalGNN','STGCN'}:
            curve=summary.get('epoch_curve',summary.get('history',[]));checks.require(bool(curve),'FUSION_VERIFICATION_NEURAL_CURVE_MISSING')
            checks.require(30<=summary['actual_epochs']<=300 and len(curve)==summary['actual_epochs'],'FUSION_VERIFICATION_NEURAL_EPOCHS')
            checks.require(summary['best_epoch']==min(curve,key=lambda event:event['validation_loss'])['epoch'],'FUSION_VERIFICATION_BEST_VAL_CHECKPOINT')
            if summary.get('stop_reason')=='MAX_EPOCHS':checks.require(summary.get('sufficiently_trained',summary.get('sufficient_training'))is False,'FUSION_VERIFICATION_CAP_IS_NOT_CONVERGENCE')
            vy=validation['y'][:,i:i+1]if nodes is not None else validation['y']
            verify_checkpoint_loss(model,vx,vy,kind,checks)
        vv.append(model.predict(vx,metadata=m))
        if xx is not None:tt.append(model.predict(xx,metadata=m))
        artifact_count+=1
    expected_count=len(metadata['node_ids'])if spec['scope']=='LOCAL'else 1
    checks.require(artifact_count==expected_count,'FUSION_VERIFICATION_ARTIFACT_NODE_POPULATION')
    val_pred=np.concatenate(vv,axis=1)if spec['scope']=='LOCAL'else vv[0]
    checks.near(val_pred,saved_val,'FUSION_VERIFICATION_VAL_FRESH_REPLAY',atol=1e-6,rtol=1e-6,category='replay')
    baseline=np.repeat(validation['x'][:,:,-1:,:D],validation['y'].shape[2],axis=2)
    cells=verify_metrics(validation['y'],saved_val,baseline,metadata,result['validation'],checks)
    if test is not None:
        test_pred=np.concatenate(tt,axis=1)if spec['scope']=='LOCAL'else tt[0]
        checks.near(test_pred,stored_test,'FUSION_VERIFICATION_TEST_FRESH_REPLAY',atol=1e-6,rtol=1e-6,category='replay')
        baseline=np.repeat(test['x'][:,:,-1:,:D],test['y'].shape[2],axis=2)
        verify_metrics(test['y'],stored_test,baseline,metadata,result['test'],checks)
    return cells,artifact_count


def verify_selector(plan,selector,results,cell_scores,checks):
    groups={g['group_id']:g for g in selector['groups']};eligible=[]
    for group_id,group in groups.items():
        specs=[s for s in plan['candidates']if s['group_id']==group_id]
        success=all(s['model_id']in cell_scores for s in specs)and sorted(s['seed']for s in specs)==plan['protocol']['seeds']
        checks.require((group['status']=='SUCCEEDED')==success,'FUSION_VERIFICATION_SEED_GROUP_POPULATION')
        if not success:continue
        values=[results[s['model_id']]['validation']['selection_loss']for s in specs]
        checks.near(group['validation']['selection_loss_mean'],float(np.mean(values)),'FUSION_VERIFICATION_GROUP_GLOBAL_VAL_MEAN')
        checks.near(group['validation']['selection_loss_std'],float(np.std(values,ddof=1)),'FUSION_VERIFICATION_GROUP_GLOBAL_VAL_STD')
        scores={}
        for row in group['validation']['per_node_horizon']:
            key=(row['node_id'],row['horizon_minutes']);values=[cell_scores[s['model_id']][key]for s in specs]
            scores[key]=float(np.mean(values));checks.near(row['selection_loss_mean'],scores[key],'FUSION_VERIFICATION_GROUP_VAL_MEAN')
            checks.near(row['selection_loss_std'],float(np.std(values,ddof=1)),'FUSION_VERIFICATION_GROUP_VAL_SEED_STD')
        eligible.append((group_id,scores))
    checks.require(bool(eligible),'FUSION_VERIFICATION_NO_COMPLETE_SEED_GROUP')
    for minutes in plan['metadata']['horizons_minutes']:
        winner=min(eligible,key=lambda pair:(np.mean([v for(node,h),v in pair[1].items()if h==minutes]),pair[0]))[0]
        checks.require(selector['selected_by_horizon'][str(minutes)]==winner,'FUSION_VERIFICATION_GLOBAL_VAL_SELECTOR')
        for node in plan['metadata']['node_ids']:
            winner=min(eligible,key=lambda pair:(pair[1][(node,minutes)],pair[0]))[0]
            checks.require(selector['selected_by_node_horizon'][node][str(minutes)]==winner,'FUSION_VERIFICATION_NODE_VAL_SELECTOR')


def verify_campaign(campaign_id,*,root=None,data_root=None,evidence_root=None):
    root=Path(root or ROOT);data_root=Path(data_root or DATA);evidence_root=Path(evidence_root or EVIDENCE)
    if not ID.fullmatch(str(campaign_id)):raise VerificationError('FUSION_VERIFICATION_ID_INVALID')
    folder=safe(root/campaign_id,root);state=read(folder/'status.json');c=Checks()
    c.require(state.get('selection_frozen')is True and state.get('test_evaluated')is True,'FUSION_TEST_NOT_READY')
    report=read(folder/'report.json');plan=read(folder/'plan.json');selector=read(folder/'selector.json')
    c.require(sha(folder/'report.json')==state['report_sha256'],'FUSION_VERIFICATION_REPORT_SHA')
    c.require(sha(folder/'plan.json')==state['plan_sha256']==report['plan_sha256']==selector['plan_sha256'],'FUSION_VERIFICATION_PLAN_SHA')
    c.require(sha(folder/'selector.json')==report['selector_sha256']==state['selector_sha256'],'FUSION_VERIFICATION_SELECTOR_SHA')
    c.require(selector['test_used']is False and selector['all_candidates_closed']is True and report['test_used_for_selection']is False,'FUSION_VERIFICATION_SELECTOR_USED_TEST')
    env=read(folder/'environment.json');c.require(digest(env)==plan['environment_sha256']==report['environment_sha256'],'FUSION_VERIFICATION_ENVIRONMENT_SHA')
    backend=Path(__file__).parents[2]
    for name,value in env['source_sha256'].items():c.require(sha(safe(backend/name,backend))==value,'FUSION_VERIFICATION_SOURCE_CHANGED')
    for name,version in env['libraries'].items():c.require(importlib.metadata.version(name)==version,'FUSION_VERIFICATION_LIBRARY_CHANGED')
    dataset=safe(data_root/plan['dataset_id'],data_root);manifest=read(dataset/'manifest.json')
    c.require(sha(dataset/'manifest.json')==plan['dataset_manifest_sha256']==report['dataset_manifest_sha256'],'FUSION_VERIFICATION_DATASET_SHA')
    release=read(dataset/'test-release.json');c.require(sha(dataset/'test-release.json')==report['test_release_sha256'],'FUSION_VERIFICATION_TEST_RELEASE_SHA')
    c.require(release['dataset_id']==plan['dataset_id']and release['dataset_manifest_sha256']==plan['dataset_manifest_sha256']and release['selector_sha256']==report['selector_sha256'],'FUSION_VERIFICATION_TEST_RELEASE_BINDING')
    c.require((folder/'selector.json').stat().st_mtime_ns<=(dataset/'test-release.json').stat().st_mtime_ns<=(folder/'report.json').stat().st_mtime_ns,'FUSION_VERIFICATION_SELECTOR_TEST_CHRONOLOGY')
    splits={};members={}
    for split in ('TRAIN','VALIDATION','TEST'):
        descriptor=release['split']if split=='TEST'else manifest['splits'][split]
        splits[split],members[split]=_split(dataset/split,descriptor,c);_chronology(splits[split],members[split],manifest,split,c)
    source_proofs=verify_source_inputs(manifest,release,splits,members,data_root,c)
    comparison=safe(folder/report['comparison']['name'],folder);c.require(sha(comparison)==report['comparison']['sha256'],'FUSION_VERIFICATION_COMPARISON_SHA')
    saved=packet(comparison);c.near(saved['actual'],splits['TEST']['y'],'FUSION_VERIFICATION_ACTUAL_TEST_POPULATION',atol=0,rtol=0,category='replay')
    for key in ('pair_ids','origin_times','target_times'):c.require(np.array_equal(saved[key],splits['TEST'][key]),'FUSION_VERIFICATION_TEST_AXES')
    results={r['model_id']:r for r in report['models']};scores={};artifact_count=0;hashes={};hyperparameters={}
    c.require(set(results)==set(saved['model_ids'].tolist()),'FUSION_VERIFICATION_COMPARISON_MODEL_POPULATION')
    c.require(report['groups']==selector['groups']and report['selected_by_horizon']==selector['selected_by_horizon']and report['selected_by_node_horizon']==selector['selected_by_node_horizon'],'FUSION_VERIFICATION_REPORT_SELECTOR_BINDING')
    c.require(set(selector['candidate_manifests'])=={s['model_id']for s in plan['candidates']},'FUSION_VERIFICATION_ALL_CANDIDATES_CLOSED')
    for spec in plan['candidates']:
        mid=spec['model_id'];proof=selector['candidate_manifests'][mid];path=safe(proof['path'],folder)
        c.require(sha(path)==proof['sha256'],'FUSION_VERIFICATION_CANDIDATE_RESULT_SHA');raw=read(path)
        c.require(raw['status']==proof['status'],'FUSION_VERIFICATION_CANDIDATE_CLOSED_STATUS')
        if raw['status']!='SUCCEEDED':continue
        r=results[mid];c.require(raw['spec_sha256']==digest(spec)and raw['dataset_manifest_sha256']==plan['dataset_manifest_sha256'],'FUSION_VERIFICATION_CANDIDATE_SOURCE_SPEC')
        c.require(all(r[k]==v for k,v in raw.items()),'FUSION_VERIFICATION_REPORT_CANDIDATE_RECORD')
        c.require(selector['artifacts'][mid]==r['artifacts'],'FUSION_VERIFICATION_SELECTOR_ARTIFACT_BINDING')
        at=saved['model_ids'].tolist().index(mid)
        hyperparameters[mid]=[]
        scores[mid],count=verify_candidate(spec,r,splits['TRAIN'],splits['VALIDATION'],splits['TEST'],plan['metadata'],saved['predictions'][at],folder,c,hyperparameters[mid])
        artifact_count+=count;hashes[mid]=[a['sha256']for a in r['artifacts']]
    verify_selector(plan,selector,results,scores,c)
    receipt=dict(schema_version=VERSION,status='PASS',campaign_id=campaign_id,report_sha256=state['report_sha256'],
        verifier_source_sha256=sha(__file__),
        selector_verified=True,metrics_verified=True,test_not_used_in_fit=True,model_count=len(results),planned_candidate_count=len(plan['candidates']),artifact_count=artifact_count,
        actual_fresh_reloads=artifact_count,actual_fresh_prediction_replays=artifact_count*2,checks=c.count,
        max_replay_abs_difference=c.max_replay_difference,max_replay_relative_difference=c.max_replay_relative,
        max_typed_metric_abs_difference=c.max_metric_difference,max_scaler_abs_difference=c.max_scaler_difference,
        selector_sha256=sha(folder/'selector.json'),comparison_sha256=sha(comparison),plan_sha256=sha(folder/'plan.json'),
        dataset_id=plan['dataset_id'],dataset_manifest_sha256=sha(dataset/'manifest.json'),test_release_sha256=sha(dataset/'test-release.json'),
        split_npz_sha256={s:(release['split']if s=='TEST'else manifest['splits'][s])['arrays']['sha256']for s in splits},
        shared_pair_ids_sha256={s:digest(p['pair_ids'].tolist())for s,p in splits.items()},source_sha256=env['source_sha256'],
        artifact_sha256=hashes,artifact_sha256s=sorted(value for values in hashes.values()for value in values),
        hyperparameter_summary=hyperparameters,**source_proofs,
        operational_writes=0,fits_performed=0,selector_reselected_using_test=False,
        limitations=['Fresh replay uses the same SHA-verified saved-model loader, not independently reimplemented model architectures.',
                    'Metric formulas and3seed validation selectors are independently recalculated from immutable arrays.',
                    'All derived arrays are exactly rejoined to hashed native-hour caches; originalParquet full hashes are not repeated, only originalstat/hashreceipt binding.',
                    'Native receipt clocks do not establish actual source receive-time availability, physical units or sensor validity.',
                    'This verifies known-node temporal primary experiments, not unseen-node transfer; holdout Ridge is a separate study.'])
    destination=evidence_root/f'independent-fusion-campaign-{campaign_id}.json';publish(destination,receipt)
    return dict(receipt,receipt_path=str(destination),receipt_sha256=sha(destination))


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--campaign',required=True);parser.add_argument('--root',type=Path)
    parser.add_argument('--data-root',type=Path);parser.add_argument('--evidence-root',type=Path);args=parser.parse_args(argv)
    try:
        result=verify_campaign(args.campaign,root=args.root,data_root=args.data_root,evidence_root=args.evidence_root)
        print(json.dumps({k:result[k]for k in ('status','campaign_id','model_count','artifact_count','checks','receipt_path','receipt_sha256')}));return 0
    except Exception as error:
        print(json.dumps(dict(status='FAILED',error_type=type(error).__name__,reason=str(error)),ensure_ascii=True));return 1


if __name__=='__main__':raise SystemExit(main())
