"""Bounded batch-stream global pooling on immutable ragged observation rows.

The physical station axis is retained in row_node_ids by the caller.  A single
model slot is an engineering training domain, never a fabricated station.
Ridge solves the centred sklearn objective, without dividing alpha by n.
Neural architectures are imported from the frozen model modules; the streaming
trainer and node-macro validation checkpoint policy are versioned separately.
"""
from __future__ import annotations

import copy
import hashlib
import importlib.metadata
import io
import json
import math
from pathlib import Path
import platform
import time
import zipfile

import numpy as np

from app.core.atomic_io import replace_with_retry
from app.ml.fusion.metrics import project_prediction


FORMAT = 'fusion-expansion-stream-model-1'
NEURAL = {'LSTM', 'GRU', 'iTransformer', 'TemporalGRU', 'TemporalCNN_NoGraph'}
METHODS = {'Persistence', 'SeasonalNaive', 'Ridge', 'HistGradientBoosting'} | NEURAL


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf8')


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def source_identity():
    app = Path(__file__).parents[1]
    files = [Path(__file__), app/'ml'/'prediction_adapters.py', app/'ml'/'itransformer_forecaster.py']
    files += list((app/'ml'/'fusion').glob('*.py')) + [app/'ml'/'fusion'/'sources.json']
    return {str(p.relative_to(app)).replace('\\', '/'): sha(p) for p in files}


def runtime():
    return dict(python=platform.python_version(),**{name: importlib.metadata.version(name) for name in ('numpy', 'scikit-learn', 'torch','joblib')})


def batches(length, size):
    if type(size) is not int or not 1 <= size <= 4096:
        raise ValueError('STREAM_BATCH_SIZE_INVALID')
    for start in range(0, length, size):
        yield slice(start, min(start + size, length))


def _shape(x, y=None):
    if getattr(x, 'ndim', None) != 4 or x.shape[1] != 1 or min(x.shape) < 1 or x.shape[-1] > 64:
        raise ValueError('RAGGED_GLOBAL_SINGLE_MODEL_SLOT_REQUIRED')
    if y is not None and (y.ndim != 4 or y.shape[:2] != x.shape[:2] or min(y.shape) < 1):
        raise ValueError('RAGGED_GLOBAL_TARGET_SHAPE_INVALID')


def moments(array, *, batch_size=512):
    """Merge population moments; only caller-supplied TRAIN rows are inspected."""
    count = 0; mean = m2 = None
    for index in batches(len(array), batch_size):
        raw = np.asarray(array[index], dtype=np.float64)
        block = raw.reshape(len(raw), -1)
        if not np.isfinite(block).all():
            raise ValueError('STREAM_NONFINITE_TRAIN_VALUE')
        number = len(block); local_mean = block.mean(axis=0)
        local_m2 = np.sum((block-local_mean)**2, axis=0)
        if count == 0:
            mean, m2, count = local_mean, local_m2, number
        else:
            delta = local_mean-mean; total = count+number
            m2 = m2+local_m2+delta**2*(count*number/total)
            mean = mean+delta*(number/total); count = total
    if not count:
        raise ValueError('STREAM_EMPTY_TRAIN_POPULATION')
    scale = np.sqrt(np.maximum(m2/count, 0.))
    return count, mean, np.where(scale < 1e-12, 1., scale)


def node_macro_loss(errors, row_node_ids):
    """An equal exact-node mean, independent of different node row counts."""
    values = np.asarray(errors, dtype=np.float64)
    nodes = np.asarray(row_node_ids).astype(str)
    if len(values) != len(nodes) or not len(values) or not np.isfinite(values).all():
        raise ValueError('NODE_MACRO_VALIDATION_POPULATION_REQUIRED')
    per_row = values.reshape(len(values), -1).mean(axis=1)
    return float(np.mean([per_row[nodes == node].mean() for node in sorted(set(nodes.tolist()))]))


def _config(config):
    value = dict(seed=20261209, max_epochs=300, min_epochs=30, patience=20,
                 learning_rate=.001, batch_size=128, hidden_size=16, min_delta=1e-7,
                 lr_patience=4, lr_factor=.5, min_learning_rate=1e-6, synthetic_only=False,
                 parameters={})
    value.update(config)
    allowed = {'seed','max_epochs','min_epochs','patience','learning_rate','batch_size','hidden_size',
               'min_delta','lr_patience','lr_factor','min_learning_rate','synthetic_only','parameters'}
    if set(value)-allowed:
        raise ValueError('UNKNOWN_STREAM_TRAINING_CONFIGURATION')
    if type(value['synthetic_only']) is not bool:raise ValueError('STREAM_SYNTHETIC_FLAG_MUST_BE_BOOLEAN')
    minimum = 1 if value['synthetic_only'] is True else 30
    for key, low, high in [('max_epochs',minimum,300),('min_epochs',minimum,300),('patience',1,50),
                           ('batch_size',1,1024),('hidden_size',4,128),('seed',0,2**32-1),('lr_patience',1,30)]:
        if type(value[key]) is not int or not low <= value[key] <= high:
            raise ValueError('STREAM_INTEGER_CONFIGURATION_INVALID:'+key)
    if value['min_epochs'] > value['max_epochs'] or not isinstance(value['parameters'], dict):
        raise ValueError('STREAM_EPOCH_OR_PARAMETER_CONFIGURATION_INVALID')
    for key, low, high in [('learning_rate',1e-6,.1),('min_learning_rate',1e-8,.1),('min_delta',0.,1.),('lr_factor',.01,.99)]:
        item=value[key]
        if isinstance(item,bool) or not isinstance(item,(int,float)) or not math.isfinite(item) or not low <= item <= high:
            raise ValueError('STREAM_FLOAT_CONFIGURATION_INVALID:'+key)
    return value


def _network(method, shape, metadata, config):
    import torch
    lookback, features, horizons, dimensions = shape
    if method in {'TemporalGRU','TemporalCNN_NoGraph'}:
        from app.ml.fusion.graphs import TemporalNetwork
        return TemporalNetwork(method,features,config['hidden_size'],horizons,dimensions), True
    from app.ml.prediction_adapters import _neural_model
    kwargs = dict(training_profile='LONG_TERM_STUDY_V1',lookback_steps=lookback,
                  target_variable_indices=list(range(dimensions)),
                  horizons_minutes=metadata['horizons_minutes'],cadence_seconds=metadata['cadence_seconds'])
    return _neural_model(method,features,horizons*dimensions,config['hidden_size'],lookback,
                         config['parameters'],kwargs), False


class StreamModel:
    def __init__(self, manifest, arrays, *, estimator=None, network=None, input4d=False):
        self.manifest, self.arrays = manifest, arrays
        self.estimator, self.network, self.input4d = estimator, network, input4d

    def predict(self, x, *, batch_size=256):
        _shape(x); shape=self.manifest['shape']; L,F,H,D=shape
        if list(x.shape[2:]) != [L,F]:
            raise ValueError('STREAM_PREDICTION_FEATURE_ORDER_OR_SHAPE_CHANGED')
        output=np.empty((len(x),1,H,D),dtype=np.float64)
        for index in batches(len(x),batch_size):
            block=np.asarray(x[index],dtype=np.float64)
            if not np.isfinite(block).all():raise ValueError('STREAM_NONFINITE_PREDICTION_INPUT')
            if self.manifest['method']=='Persistence':
                raw=np.repeat(block[:,:,-1:,:D],H,axis=2)
            elif self.manifest['method']=='SeasonalNaive':
                period=self.manifest['parameters'].get('seasonal_period_minutes',1440)
                cadence=self.manifest['metadata']['cadence_seconds']
                positions=[]
                for horizon in self.manifest['metadata']['horizons_minutes']:
                    offset=(horizon-math.ceil(horizon/period)*period)*60/cadence
                    if not float(offset).is_integer()or not 0<=L-1+int(offset)<L:
                        raise ValueError('SEASONAL_REFERENCE_NOT_IN_EXACT_PAST_WINDOW')
                    positions.append(L-1+int(offset))
                raw=block[:,:,positions,:D]
            else:
                scaled=(block.reshape(len(block),-1)-self.arrays['x_mean'])/self.arrays['x_scale']
                if self.manifest['method']=='Ridge':
                    predicted=scaled@self.arrays['coefficient']+self.arrays['intercept']
                elif self.estimator is not None:
                    predicted=self.estimator.predict(scaled)
                else:
                    import torch
                    torch.set_num_threads(1);self.network.eval()
                    data=scaled.reshape(len(block),1,L,F) if self.input4d else scaled.reshape(len(block),L,F)
                    with torch.no_grad():
                        predicted=self.network(torch.as_tensor(data,dtype=torch.float32)).reshape(len(block),-1).cpu().numpy().astype(np.float64)
                raw=(predicted*self.arrays['y_scale']+self.arrays['y_mean']).reshape(len(block),1,H,D)
            output[index]=project_prediction(raw,self.manifest['metadata'])
        return output


def fit(method,x_train,y_train,x_validation,y_validation,row_node_ids,metadata,outdir,*,
        parameters=None,config=None,callback=None,resource_guard=None,train_row_node_ids=None):
    """No TEST arguments are accepted, and all normalization is TRAIN-only."""
    if method not in METHODS:raise ValueError('GLOBAL_STREAM_METHOD_UNAVAILABLE')
    _shape(x_train,y_train);_shape(x_validation,y_validation)
    if x_train.shape[2:]!=x_validation.shape[2:]or y_train.shape[2:]!=y_validation.shape[2:]:
        raise ValueError('GLOBAL_STREAM_TRAIN_VALIDATION_AXES_CHANGED')
    if len(row_node_ids)!=len(x_validation):raise ValueError('GLOBAL_VALIDATION_NODE_MEMBERSHIP_REQUIRED')
    cfg=_config(config or {});parameters=dict(parameters or {})
    allowed={'alpha'}if method=='Ridge'else{'max_iter'}if method=='HistGradientBoosting'else{'seasonal_period_minutes'}if method=='SeasonalNaive'else set()
    if set(parameters)-allowed:raise ValueError('GLOBAL_STREAM_UNKNOWN_MODEL_PARAMETERS')
    if method=='SeasonalNaive':
        period=parameters.get('seasonal_period_minutes',1440)
        if type(period)is not int or not 1<=period<=43200:raise ValueError('SEASONAL_PERIOD_INVALID')
    begin=time.perf_counter();L,F=x_train.shape[2:];H,D=y_train.shape[2:]
    from app.ml.fusion.adapters import _metadata
    metadata=_metadata(metadata,1,F,D,H)
    for x,y in [(x_train,y_train),(x_validation,y_validation)]:
        for section in batches(len(x),512):
            if not np.isfinite(x[section]).all()or not np.isfinite(y[section]).all():raise ValueError('STREAM_NONFINITE_DATASET_VALUE')
    if train_row_node_ids is not None and len(train_row_node_ids)!=len(x_train):raise ValueError('TRAIN_NODE_MEMBERSHIP_LENGTH_MISMATCH')
    manifest=dict(format=FORMAT,method=method,shape=[L,F,H,D],parameters=parameters,config=cfg,
                  metadata=metadata,metadata_sha256=hashlib.sha256(canonical(metadata)).hexdigest(),
                  source_sha256=source_identity(),runtime=runtime(),preprocessing_fit='TRAIN_ONLY',
                  training_rows=len(x_train),validation_rows=len(x_validation),test_used_for_fit=False,
                  optimizer_weighting='UNIFORM_TRAIN_ROWS',checkpoint_weighting='EQUAL_EXACT_NODE_VALIDATION_MEAN',
                  group_selection_metric='NODE_MACRO_NATIVE_TYPED_MAE',
                  implementation='BATCH_STREAM_FROZEN_ARCHITECTURE'if method in NEURAL else'BATCH_STREAM_CENTRED_RIDGE'if method=='Ridge'else method,
                  physical_station_slot=metadata.get('physical_station_slot',metadata['node_ids']!=['RAGGED_ROW']),
                  training_scope='ALL_ENROLLED_EXACT_NODE_TRAIN_ROWS'if metadata['node_ids']==['RAGGED_ROW']else'ONE_EXACT_NODE_TRAIN_ROWS')
    if train_row_node_ids is not None:
        names,counts=np.unique(np.asarray(train_row_node_ids).astype(str),return_counts=True)
        manifest['training_rows_by_node']={name:int(number)for name,number in zip(names,counts)}
    arrays={};estimator=network=None;input4d=False
    if method not in {'Persistence','SeasonalNaive'}:
        count,xmean,xscale=moments(x_train)
        _,ymean,yscale=moments(y_train)
        if method in NEURAL and metadata['representation']in{'CIRCULAR','CIRCULAR_DEGREES'}:
            ymean=np.zeros(H*D);yscale=np.ones(H*D)
        arrays.update(x_mean=xmean,x_scale=xscale,y_mean=ymean,y_scale=yscale)
        manifest['normalization_fit_rows']=count
    if method=='Ridge':
        alpha=parameters.get('alpha',1.)
        if isinstance(alpha,bool)or not isinstance(alpha,(int,float))or not math.isfinite(alpha)or alpha<=0:
            raise ValueError('GLOBAL_RIDGE_ALPHA_INVALID')
        width=L*F;gram=np.zeros((width,width));cross=np.zeros((width,H*D));sx=np.zeros(width);sy=np.zeros(H*D)
        for index in batches(len(x_train),512):
            if resource_guard:resource_guard()
            bx=(np.asarray(x_train[index],dtype=float).reshape(-1,width)-arrays['x_mean'])/arrays['x_scale']
            by=(np.asarray(y_train[index],dtype=float).reshape(-1,H*D)-arrays['y_mean'])/arrays['y_scale']
            gram+=bx.T@bx;cross+=bx.T@by;sx+=bx.sum(0);sy+=by.sum(0)
        gram-=np.outer(sx,sx)/len(x_train);cross-=np.outer(sx,sy)/len(x_train)
        coefficient=np.linalg.solve(gram+float(alpha)*np.eye(width),cross)
        arrays.update(coefficient=coefficient,intercept=sy/len(x_train)-(sx/len(x_train))@coefficient)
    elif method=='HistGradientBoosting':
        from sklearn.ensemble import HistGradientBoostingRegressor
        from sklearn.multioutput import MultiOutputRegressor
        import psutil
        required=(len(x_train)*L*F+len(y_train)*H*D)*8
        if required>1536*1024**2 or psutil.virtual_memory().available<required*3+512*1024**2:
            raise ValueError('RESOURCE_WAIT_HGB_FULL_MATRIX_REQUIRED_NO_PARTIAL_FIT')
        sx=np.empty((len(x_train),L*F),dtype=np.float64)
        sy=np.empty((len(y_train),H*D),dtype=np.float64)
        for index in batches(len(x_train),512):
            if resource_guard:resource_guard()
            sx[index]=(np.asarray(x_train[index]).reshape(-1,L*F)-arrays['x_mean'])/arrays['x_scale']
            sy[index]=(np.asarray(y_train[index]).reshape(-1,H*D)-arrays['y_mean'])/arrays['y_scale']
        iterations=parameters.get('max_iter',80)
        if type(iterations)is not int or not 1<=iterations<=300:raise ValueError('GLOBAL_HGB_ITERATIONS_INVALID')
        estimator=MultiOutputRegressor(HistGradientBoostingRegressor(max_iter=iterations,max_leaf_nodes=15,learning_rate=.06,
                                      random_state=cfg['seed'],early_stopping=False),n_jobs=1)
        estimator.fit(sx,sy)
    summary=dict(actual_epochs=0,best_epoch=None,stop_reason='TRAIN_FIT_NO_EPOCH_SELECTION',
                 checkpoint_selection='TRAIN_FIT_NO_EPOCH_SELECTION',train_rows=len(x_train),
                 validation_rows=len(x_validation),preprocessing_fit='TRAIN_ONLY',parameters=parameters)
    if method in NEURAL:
        import torch
        torch.set_num_threads(1);torch.manual_seed(cfg['seed']);torch.use_deterministic_algorithms(True)
        network,input4d=_network(method,[L,F,H,D],metadata,cfg)
        optimizer=torch.optim.Adam(network.parameters(),lr=cfg['learning_rate'])
        schedule=torch.optim.lr_scheduler.ReduceLROnPlateau(optimizer,patience=cfg['lr_patience'],factor=cfg['lr_factor'],min_lr=cfg['min_learning_rate'])
        rng=np.random.default_rng(cfg['seed']);curve=[];best=math.inf;best_epoch=0;state=None;stale=0;grad=0.
        initial={k:v.detach().clone()for k,v in network.state_dict().items()if torch.is_tensor(v)}
        inverse=np.unique(np.asarray(row_node_ids).astype(str),return_inverse=True)[1];node_count=int(inverse.max())+1
        circular=metadata['representation']in{'CIRCULAR','CIRCULAR_DEGREES'}
        def tensors(indices,x,y):
            bx=(np.asarray(x[indices],dtype=float).reshape(-1,L*F)-arrays['x_mean'])/arrays['x_scale']
            by=(np.asarray(y[indices],dtype=float).reshape(-1,H*D)-arrays['y_mean'])/arrays['y_scale']
            return torch.as_tensor(bx.reshape(-1,1,L,F)if input4d else bx.reshape(-1,L,F),dtype=torch.float32),torch.as_tensor(by,dtype=torch.float32)
        def losses(predicted,truth):
            if circular:
                predicted=predicted.reshape(-1,H,D);predicted=predicted/torch.linalg.vector_norm(predicted,dim=-1,keepdim=True).clamp_min(1e-12)
                predicted=predicted.reshape(-1,H*D)
            return ((predicted-truth)**2).mean(dim=1)
        for epoch in range(1,cfg['max_epochs']+1):
            if resource_guard:resource_guard()
            network.train();order=rng.permutation(len(x_train));train_sum=0.
            for section in batches(len(order),cfg['batch_size']):
                indices=order[section];bx,by=tensors(indices,x_train,y_train);optimizer.zero_grad()
                error=losses(network(bx).reshape(len(indices),-1),by);loss=error.mean()
                if not torch.isfinite(loss):raise ValueError('GLOBAL_STREAM_NONFINITE_TRAIN_LOSS')
                loss.backward();grad=max(grad,max((float(v.grad.abs().max())for v in network.parameters()if v.grad is not None),default=0.))
                torch.nn.utils.clip_grad_norm_(network.parameters(),1.);optimizer.step();train_sum+=float(loss.detach())*len(indices)
            network.eval();sums=np.zeros(node_count);counts=np.zeros(node_count)
            with torch.no_grad():
                for section in batches(len(x_validation),cfg['batch_size']):
                    bx,by=tensors(section,x_validation,y_validation);errors=losses(network(bx).reshape(len(bx),-1),by).cpu().numpy().astype(float)
                    np.add.at(sums,inverse[section],errors);np.add.at(counts,inverse[section],1)
            validation=float(np.mean(sums/counts))
            if not math.isfinite(validation):raise ValueError('GLOBAL_STREAM_NONFINITE_VALIDATION_LOSS')
            improved=validation<best-cfg['min_delta']
            if validation<best:
                best=validation;best_epoch=epoch;state={k:v.detach().clone()if torch.is_tensor(v)else copy.deepcopy(v)for k,v in network.state_dict().items()}
            stale=0 if improved else stale+1
            event=dict(epoch=epoch,train_loss=train_sum/len(x_train),validation_loss=validation,best_epoch=best_epoch,
                       learning_rate=float(optimizer.param_groups[0]['lr']),checkpoint_monitor='NODE_MACRO_VALIDATION_ONLY',test_used_for_training=False)
            curve.append(event)
            if callback:callback(event)
            schedule.step(validation)
            if epoch>=cfg['min_epochs']and stale>=cfg['patience']:break
        if state is None:raise ValueError('GLOBAL_STREAM_NO_FINITE_CHECKPOINT')
        network.load_state_dict(state);network.eval()
        delta=max((float((v-initial[k]).abs().max())for k,v in network.state_dict().items()if torch.is_tensor(v)),default=0.)
        if grad<=0 or delta<=0:raise ValueError('GLOBAL_STREAM_NETWORK_DID_NOT_LEARN')
        stop='VALIDATION_PATIENCE'if len(curve)>=cfg['min_epochs']and stale>=cfg['patience']else'MAX_EPOCHS'
        summary.update(actual_epochs=len(curve),best_epoch=best_epoch,best_validation_loss=best,stop_reason=stop,
                       sufficient_training=stop=='VALIDATION_PATIENCE',converged=stop=='VALIDATION_PATIENCE',
                       sufficiently_trained=stop=='VALIDATION_PATIENCE',
                       checkpoint_selection='NODE_MACRO_VALIDATION_ONLY',history=curve,maximum_epochs=cfg['max_epochs'],
                       min_epochs=cfg['min_epochs'],patience=cfg['patience'],gradient_maxabs=grad,best_parameter_change_maxabs=delta,
                       loss='NORMALIZED_SIN_COS_CHORD_MSE'if circular else'TRAIN_STANDARDIZED_TARGET_MSE',config=cfg)
        summary.update(optimizer_weighting='UNIFORM_TRAIN_ROWS',
                       checkpoint_weighting='EQUAL_EXACT_NODE_VALIDATION_MEAN',
                       group_selection_metric='NODE_MACRO_NATIVE_TYPED_MAE')
    summary['elapsed_seconds']=time.perf_counter()-begin;manifest['training_summary']=summary
    model=StreamModel(manifest,arrays,estimator=estimator,network=network,input4d=input4d)
    artifact=save(model,Path(outdir)/'model.expansion')
    replay=load(artifact).predict(x_validation)
    direct=model.predict(x_validation)
    if not np.allclose(direct,replay,rtol=1e-7,atol=1e-7):raise ValueError('GLOBAL_STREAM_FRESH_RELOAD_CHANGED_PREDICTIONS')
    return dict(artifact=artifact,training_summary=summary,runtime=manifest['runtime'],validation_predictions=direct,
                fresh_checkpoint_reload_verified=True,model=model)


def save(model,path):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);buffer=io.BytesIO()
    with zipfile.ZipFile(buffer,'w',compression=zipfile.ZIP_DEFLATED)as archive:
        archive.writestr('manifest.json',canonical(model.manifest))
        values=io.BytesIO();np.savez(values,**model.arrays);archive.writestr('moments.npz',values.getvalue())
        if model.estimator is not None:
            import joblib
            values=io.BytesIO();joblib.dump(model.estimator,values);archive.writestr('estimator.joblib',values.getvalue())
        if model.network is not None:
            import torch
            values=io.BytesIO();torch.save(model.network.state_dict(),values);archive.writestr('weights.pt',values.getvalue())
    temporary=path.with_name(path.name+'.tmp');temporary.write_bytes(buffer.getvalue());replace_with_retry(temporary,path)
    return dict(path=str(path.resolve()),sha256=sha(path),format=FORMAT)


def load(artifact,*,metadata=None):
    path=Path(artifact['path'])
    if sha(path)!=artifact['sha256']:raise ValueError('GLOBAL_STREAM_ARTIFACT_CHANGED')
    with zipfile.ZipFile(path)as archive:
        if set(archive.namelist())-{'manifest.json','moments.npz','estimator.joblib','weights.pt'}:raise ValueError('GLOBAL_STREAM_ARTIFACT_MEMBERS_INVALID')
        manifest=json.loads(archive.read('manifest.json'))
        if manifest['format']!=FORMAT or manifest['source_sha256']!=source_identity()or manifest['runtime']!=runtime():raise ValueError('GLOBAL_STREAM_SOURCE_OR_RUNTIME_CHANGED')
        if metadata is not None and hashlib.sha256(canonical(metadata)).hexdigest()!=manifest['metadata_sha256']:raise ValueError('GLOBAL_STREAM_METADATA_CHANGED')
        with np.load(io.BytesIO(archive.read('moments.npz')),allow_pickle=False)as values:arrays={k:values[k]for k in values.files}
        estimator=network=None;input4d=False
        if 'estimator.joblib'in archive.namelist():
            import joblib
            estimator=joblib.load(io.BytesIO(archive.read('estimator.joblib')))
        if 'weights.pt'in archive.namelist():
            import torch
            torch.set_num_threads(1);network,input4d=_network(manifest['method'],manifest['shape'],manifest['metadata'],manifest['config'])
            network.load_state_dict(torch.load(io.BytesIO(archive.read('weights.pt')),map_location='cpu',weights_only=True));network.eval()
    return StreamModel(manifest,arrays,estimator=estimator,network=network,input4d=input4d)
