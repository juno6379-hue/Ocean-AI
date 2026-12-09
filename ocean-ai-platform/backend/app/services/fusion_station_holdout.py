"""Separate deterministic leave-one-source-node-out Ridge verification.

No held-out TRAIN/VALIDATION values enter fitting, preprocessing or selection.
This is unseen-from-fit/selection at known source identities; inference may use
the held-out node's own past. It is not geographic extrapolation or graph
inductive transfer, and its scope differs from primary known-node graph models.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets

import numpy as np
from sklearn.linear_model import Ridge
from threadpoolctl import threadpool_limits

from app.core.atomic_io import replace_with_retry
from app.ml.fusion import evaluate
from app.ml.fusion.metrics import project_prediction

ROOT = Path('D:/AI_Observation/outputs/fusion-station-holdouts')
VERSION = 'fusion-leave-one-node-out-ridge-1'
ID = re.compile(r'holdout-[0-9a-f]{24}')
DATA_ID = re.compile(r'fusion-[0-9a-f]{24}')
PROTOCOL = dict(algorithm='RIDGE', alphas=[.1, 1., 10.], feature_sets=['UNIVARIATE','MULTIVARIATE'],
    fitting='REMAINING_NODES_TRAIN_ONLY', preprocessing='REMAINING_NODES_TRAIN_ONLY_X_AND_Y_STANDARDIZATION',
    selection='REMAINING_NODES_VALIDATION_TYPED_MAE_PER_HORIZON', heldout_train_or_validation_used=False,
    random_seed_replicates=1, deterministic=True, seed_variability='NOT_APPLICABLE_DETERMINISTIC_RIDGE',
    cpu_threads=1, test_reselection=False, inference='HELDOUT_NODE_OWN_PAST_ONLY_NO_FUTURE_NEIGHBOR_VALUES',
    generalization_scope='UNSEEN_FROM_FIT_AND_SELECTION_SOURCE_NODE_WITH_OWN_PAST_AT_INFERENCE',
    comparison_scope='DIFFERENT_FROM_PRIMARY_KNOWN_NODE_TEMPORAL_GNN', physical_approved=False,
    production_approved=False, operational_writes=0)


class HoldoutError(ValueError):
    pass


def canonical(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def sha(path):
    with Path(path).open('rb')as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def _safe(path, root):
    path,root=Path(path).absolute(),Path(root).absolute()
    if not path.resolve().is_relative_to(root.resolve()):raise HoldoutError('HOLDOUT_PATH_ESCAPE')
    for p in [path,*path.parents]:
        if p.is_symlink()or getattr(p,'is_junction',lambda:False)():raise HoldoutError('HOLDOUT_REPARSE_REJECTED')
    return path


def read(path):
    if Path(path).stat().st_size>64_000_000:raise HoldoutError('HOLDOUT_JSON_RESOURCE_BOUND')
    return json.loads(Path(path).read_bytes())


def save(path,value,*,immutable=True):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);binary=canonical(value)
    if immutable and path.exists():
        if path.read_bytes()!=binary:raise HoldoutError('HOLDOUT_IMMUTABLE_RECORD_CHANGED')
        return sha(path)
    temporary=path.with_name(path.name+'.'+secrets.token_hex(8)+'.tmp')
    try:
        with temporary.open('xb')as stream:stream.write(binary);stream.flush();os.fsync(stream.fileno())
        replace_with_retry(temporary,path)
    finally:temporary.unlink(missing_ok=True)
    return hashlib.sha256(binary).hexdigest()


@contextmanager
def _lease(folder):
    from app.scripts.observe_observation_campaign import observer_lock
    with observer_lock(Path(folder)/'control'):yield


def data():
    from app.services import fusion_dataset
    return fusion_dataset


def _descriptor(dataset_id,expected_manifest_sha256,data_root):
    if not DATA_ID.fullmatch(str(dataset_id)):raise HoldoutError('HOLDOUT_DATASET_ID_INVALID')
    folder=_safe(Path(data_root)/dataset_id,data_root);path=folder/'manifest.json'
    if sha(path)!=expected_manifest_sha256:raise HoldoutError('HOLDOUT_DATASET_MANIFEST_CHANGED')
    manifest=read(path)
    if manifest.get('dataset_id')!=dataset_id or manifest['node_count']!=3:raise HoldoutError('HOLDOUT_THREE_EXACT_NODES_REQUIRED')
    metadata=manifest['metadata']
    if len(metadata['node_ids'])!=3 or len(set(metadata['node_ids']))!=3:raise HoldoutError('HOLDOUT_NODE_IDENTITIES_INVALID')
    if metadata['feature_ids'][:manifest['component_count']]!=metadata['target_components']:raise HoldoutError('HOLDOUT_TARGET_FEATURES_NOT_FIRST')
    return folder,manifest


def _subset(metadata,nodes,features):
    result=dict(metadata)
    for key in ('node_ids','source_ids','coordinates'):
        if key in result:result[key]=[metadata[key][i]for i in nodes]
    result['feature_ids']=metadata['feature_ids'][:features]
    if 'coordinate_evidence'in result:result['coordinate_evidence']=[metadata['coordinate_evidence'][i]for i in nodes]
    return result


def _array_sha(value):
    value=np.ascontiguousarray(value,dtype='<f8')
    return hashlib.sha256(canonical(list(value.shape))+value.tobytes()).hexdigest()


def _fit_remaining(x,y,vx,vy,training_metadata,heldout_metadata,alpha,identity):
    """No held-out arrays can be supplied to this fitting function."""
    if x.ndim!=4 or y.ndim!=4 or x.shape[:2]!=y.shape[:2]or vx.shape[1:]!=x.shape[1:]or vy.shape[1:]!=y.shape[1:]:
        raise HoldoutError('HOLDOUT_REMAINING_ARRAY_SHAPE_INVALID')
    if x.shape[1]!=2 or any(not np.isfinite(v).all()for v in (x,y,vx,vy)):raise HoldoutError('HOLDOUT_TWO_FINITE_FITTING_NODES_REQUIRED')
    O,N,L,F=x.shape;H,D=y.shape[-2:]
    tx=x.reshape(O*N,L*F);ty=project_prediction(y,training_metadata).reshape(O*N,H*D)
    xmean,xscale=tx.mean(axis=0),tx.std(axis=0);xscale=np.where(xscale<1e-12,1.,xscale)
    ymean,yscale=ty.mean(axis=0),ty.std(axis=0);yscale=np.where(yscale<1e-12,1.,yscale)
    with threadpool_limits(limits=1):
        estimator=Ridge(alpha=alpha,fit_intercept=True,solver='cholesky').fit((tx-xmean)/xscale,(ty-ymean)/yscale)
    model=dict(schema_version=VERSION,algorithm='RIDGE_JSON_COEFFICIENTS',alpha=alpha,identity=identity,
        training_metadata=training_metadata,allowed_prediction_contexts=dict(VALIDATION_REMAINING=training_metadata,HELDOUT_TEST=heldout_metadata),
        shape=dict(lookback=L,features=F,horizons=H,components=D),x_mean=xmean.tolist(),x_scale=xscale.tolist(),
        y_mean=ymean.tolist(),y_scale=yscale.tolist(),coefficient=np.asarray(estimator.coef_).tolist(),intercept=np.asarray(estimator.intercept_).tolist(),
        train_x_sha256=_array_sha(x),train_y_sha256=_array_sha(y),train_rows=O,train_node_rows=O*N,
        training_feature_min=tx.min(axis=0).tolist(),training_feature_max=tx.max(axis=0).tolist(),
        preprocessing_fit='REMAINING_NODES_TRAIN_ONLY',heldout_values_used=False,deterministic=True,
        independent_seed_replicates=False,runtime=dict(numpy=np.__version__,scikit_learn=__import__('sklearn').__version__,cpu_threads=1))
    prediction=predict(model,vx,training_metadata,purpose='VALIDATION_REMAINING')
    metrics=evaluate(vy,prediction,np.repeat(vx[:,:,-1:,:D],H,axis=2),training_metadata)
    return model,prediction,metrics


def predict(model,x,metadata,*,purpose):
    expected=model['allowed_prediction_contexts'].get(purpose)
    if expected is None or digest(expected)!=digest(metadata):raise HoldoutError('HOLDOUT_INFERENCE_SOURCE_OR_SCOPE_MISMATCH')
    x=np.asarray(x,dtype=float);shape=model['shape'];O=len(x);N=len(metadata['node_ids'])
    if x.shape!=(O,N,shape['lookback'],shape['features'])or not O or not np.isfinite(x).all():raise HoldoutError('HOLDOUT_INFERENCE_SHAPE_INVALID')
    tx=x.reshape(O*N,-1)
    result=((tx-np.asarray(model['x_mean']))/np.asarray(model['x_scale']))@np.asarray(model['coefficient']).T+np.asarray(model['intercept'])
    result=result*np.asarray(model['y_scale'])+np.asarray(model['y_mean'])
    return project_prediction(result.reshape(O,N,shape['horizons'],shape['components']),metadata)


def load_model(descriptor,*,model_root):
    path=_safe(descriptor['path'],model_root)
    if sha(path)!=descriptor['sha256']:raise HoldoutError('HOLDOUT_MODEL_SHA_CHANGED')
    model=read(path)
    if model.get('schema_version')!=VERSION or model.get('algorithm')!='RIDGE_JSON_COEFFICIENTS':raise HoldoutError('HOLDOUT_MODEL_SCHEMA_INVALID')
    if model.get('heldout_values_used')is not False:raise HoldoutError('HOLDOUT_MODEL_FITTING_SCOPE_INVALID')
    return model


def fit_fold(train,validation,metadata,heldout_index,identity):
    """Slice first: held-out TRAIN/VAL arrays never reach fit or tuning."""
    if type(heldout_index)is not int or heldout_index not in (0,1,2):raise HoldoutError('HOLDOUT_FOLD_INVALID')
    remaining=[i for i in range(3)if i!=heldout_index];D=len(metadata['target_components']);F=len(metadata['feature_ids'])
    results=[];models=[]
    for feature_set in PROTOCOL['feature_sets']:
        width=D if feature_set=='UNIVARIATE'else F
        tm=_subset(metadata,remaining,width);hm=_subset(metadata,[heldout_index],width)
        for alpha in PROTOCOL['alphas']:
            spec=dict(feature_set=feature_set,alpha=alpha);cid='ridge-'+digest(spec)[:16]
            model,prediction,metrics=_fit_remaining(train['x'][:,remaining,...,:width],train['y'][:,remaining],
                validation['x'][:,remaining,...,:width],validation['y'][:,remaining],tm,hm,alpha,
                dict(identity,heldout_node=metadata['node_ids'][heldout_index],heldout_index=heldout_index,remaining_nodes=tm['node_ids'],candidate=spec))
            results.append(dict(candidate_id=cid,spec=spec,validation=metrics,validation_prediction_sha256=_array_sha(prediction)))
            models.append(model)
    selected={}
    for h,minutes in enumerate(metadata['horizons_minutes']):
        selected[str(minutes)]=min(results,key=lambda r:(r['validation']['per_horizon'][h]['selection_loss'],r['candidate_id']))['candidate_id']
    return dict(heldout_index=heldout_index,heldout_node=metadata['node_ids'][heldout_index],remaining_nodes=[metadata['node_ids'][i]for i in remaining],
                results=results,models=models,selected_by_horizon=selected,heldout_validation_evaluated=False)


def prepare_holdouts(dataset_id,expected_manifest_sha256,*,root=None,data_root=None):
    root=Path(root or ROOT);data_root=Path(data_root or data().ROOT)
    dataset_folder,manifest=_descriptor(dataset_id,expected_manifest_sha256,data_root)
    binding=dict(schema_version=VERSION,dataset_id=dataset_id,dataset_manifest_sha256=expected_manifest_sha256,
                 protocol=PROTOCOL,producer_sha256=sha(__file__),metric_source_sha256=sha(Path(__file__).parents[1]/'ml/fusion/metrics.py'))
    holdout_id='holdout-'+digest(binding)[:24];folder=_safe(root/holdout_id,root);folder.mkdir(parents=True,exist_ok=True)
    with _lease(folder):
        if(folder/'pretest-closed.json').exists():return verify_pretest(holdout_id,root=root,data_root=data_root)
        if(dataset_folder/'test-release.json').exists():raise HoldoutError('HOLDOUT_CANNOT_NEWLY_PREPARE_AFTER_TEST_RELEASE')
        train=data().load_split(dataset_id,'TRAIN',expected_manifest_sha256=expected_manifest_sha256,output_root=data_root)
        validation=data().load_split(dataset_id,'VALIDATION',expected_manifest_sha256=expected_manifest_sha256,output_root=data_root)
        if train['x'].shape[1]!=3 or validation['x'].shape[1]!=3:raise HoldoutError('HOLDOUT_THREE_NODE_PACKET_REQUIRED')
        metadata=manifest['metadata'];folds=[]
        for index in range(3):
            fold=fit_fold(train,validation,metadata,index,binding);directory=folder/('fold-'+str(index));directory.mkdir(exist_ok=True)
            descriptors=[]
            for result,model in zip(fold['results'],fold.pop('models')):
                path=directory/(result['candidate_id']+'.json');model_sha=save(path,model)
                descriptors.append(dict(candidate_id=result['candidate_id'],path=str(path),sha256=model_sha))
                reloaded=load_model(descriptors[-1],model_root=folder)
                remaining=[i for i in range(3)if i!=index];width=model['shape']['features']
                replay=predict(reloaded,validation['x'][:,remaining,...,:width],model['training_metadata'],purpose='VALIDATION_REMAINING')
                if _array_sha(replay)!=result['validation_prediction_sha256']:raise HoldoutError('HOLDOUT_FRESH_RELOAD_DIFFERS')
            selector=dict(binding,heldout_node=fold['heldout_node'],heldout_index=index,
                remaining_nodes=fold['remaining_nodes'],selected_by_horizon=fold['selected_by_horizon'],candidates=fold['results'],artifacts=descriptors,
                train_membership_sha256=manifest['splits']['TRAIN']['membership']['sha256'],
                validation_membership_sha256=manifest['splits']['VALIDATION']['membership']['sha256'],
                selection_basis='REMAINING_NODES_VALIDATION_ONLY',test_used=False,heldout_train_validation_values_used=False,
                deterministic_seed_variability='NOT_APPLICABLE',all_candidates_closed=True)
            path=directory/'selector.json';s=save(path,selector)
            folds.append(dict(heldout_node=fold['heldout_node'],heldout_index=index,selector_path=str(path),selector_sha256=s,
                              selected_by_horizon=fold['selected_by_horizon'],artifacts=descriptors))
        # Reject a race with a primary release that occurred during fitting.
        if(dataset_folder/'test-release.json').exists():raise HoldoutError('HOLDOUT_TEST_RELEASE_RACED_PRETEST_CLOSURE')
        closed=dict(schema_version=VERSION,holdout_id=holdout_id,binding=binding,folds=folds,status='PRETEST_CLOSED',
                    closed_at_utc=datetime.now(timezone.utc).isoformat(),test_values_decoded=False,
                    train_origins=len(train['x']),validation_origins=len(validation['x']),heldout_validation_evaluated=False,
                    original_primary_models_changed=False,operational_writes=0)
        save(folder/'pretest-closed.json',closed)
        return verify_pretest(holdout_id,root=root,data_root=data_root)


def verify_pretest(holdout_id,*,root=None,data_root=None):
    root=Path(root or ROOT);data_root=Path(data_root or data().ROOT)
    if not ID.fullmatch(str(holdout_id)):raise HoldoutError('HOLDOUT_ID_INVALID')
    folder=_safe(root/holdout_id,root);closed=read(folder/'pretest-closed.json');binding=closed['binding']
    if closed.get('holdout_id')!=holdout_id or digest(binding)[:24]!=holdout_id[8:]:raise HoldoutError('HOLDOUT_PRETEST_BINDING_CHANGED')
    if sha(__file__)!=binding['producer_sha256']or sha(Path(__file__).parents[1]/'ml/fusion/metrics.py')!=binding['metric_source_sha256']:raise HoldoutError('HOLDOUT_IMPLEMENTATION_CHANGED')
    _,manifest=_descriptor(binding['dataset_id'],binding['dataset_manifest_sha256'],data_root)
    if len(closed['folds'])!=3 or sorted(f['heldout_index']for f in closed['folds'])!=[0,1,2]:raise HoldoutError('HOLDOUT_FOLD_POPULATION_CHANGED')
    for fold in closed['folds']:
        path=_safe(fold['selector_path'],folder)
        if sha(path)!=fold['selector_sha256']:raise HoldoutError('HOLDOUT_SELECTOR_SHA_CHANGED')
        selector=read(path)
        if any(selector.get(k)!=v for k,v in binding.items()):raise HoldoutError('HOLDOUT_SELECTOR_DATASET_BINDING_CHANGED')
        if selector['heldout_index']!=fold['heldout_index']or selector['heldout_node']!=fold['heldout_node']or selector['selected_by_horizon']!=fold['selected_by_horizon']:
            raise HoldoutError('HOLDOUT_SELECTOR_CONTEXT_CHANGED')
        if selector.get('test_used')is not False or selector.get('heldout_train_validation_values_used')is not False:raise HoldoutError('HOLDOUT_SELECTOR_POPULATION_INVALID')
        if selector['artifacts']!=fold['artifacts']or len(fold['artifacts'])!=6:raise HoldoutError('HOLDOUT_SELECTOR_ARTIFACT_POPULATION_CHANGED')
        index=fold['heldout_index'];remaining=[i for i in range(3)if i!=index]
        for artifact in fold['artifacts']:
            model=load_model(artifact,model_root=folder);width=model['shape']['features']
            if model['identity']['heldout_index']!=index or model['identity']['dataset_manifest_sha256']!=binding['dataset_manifest_sha256']:
                raise HoldoutError('HOLDOUT_MODEL_FOLD_BINDING_CHANGED')
            if model['training_metadata']!=_subset(manifest['metadata'],remaining,width)or model['allowed_prediction_contexts']['HELDOUT_TEST']!=_subset(manifest['metadata'],[index],width):
                raise HoldoutError('HOLDOUT_MODEL_SOURCE_CONTEXT_CHANGED')
    return dict(closed,pretest_sha256=sha(folder/'pretest-closed.json'),path=str(folder/'pretest-closed.json'))


def finalize_holdouts(holdout_id,*,root=None,data_root=None):
    root=Path(root or ROOT);data_root=Path(data_root or data().ROOT)
    closed=verify_pretest(holdout_id,root=root,data_root=data_root);folder=root/holdout_id;binding=closed['binding']
    dataset_folder,manifest=_descriptor(binding['dataset_id'],binding['dataset_manifest_sha256'],data_root)
    release_path=dataset_folder/'test-release.json'
    if not release_path.is_file():raise HoldoutError('HOLDOUT_TEST_NOT_RELEASED_BY_PRIMARY_STUDY')
    release=read(release_path)
    if release.get('dataset_id')!=binding['dataset_id']or release.get('dataset_manifest_sha256')!=binding['dataset_manifest_sha256']or release.get('test_used_for_fit_or_selection')is not False:
        raise HoldoutError('HOLDOUT_PRIMARY_TEST_RELEASE_BINDING_CHANGED')
    if datetime.fromisoformat(closed['closed_at_utc']).timestamp()>release_path.stat().st_mtime:
        raise HoldoutError('HOLDOUT_SELECTORS_NOT_CLOSED_BEFORE_TEST_RELEASE')
    with _lease(folder):
        if(folder/'report.json').exists():
            report=read(folder/'report.json')
            if report['primary_test_release_sha256']!=sha(release_path)or report['pretest_sha256']!=closed['pretest_sha256']:raise HoldoutError('HOLDOUT_FINALIZED_DEPENDENCY_CHANGED')
            return report
        packet=data().load_split(binding['dataset_id'],'TEST',expected_manifest_sha256=binding['dataset_manifest_sha256'],output_root=data_root,allow_test=True)
        folds=[];metadata=manifest['metadata'];H=len(metadata['horizons_minutes']);D=len(metadata['target_components'])
        for fold in closed['folds']:
            selector=read(fold['selector_path']);index=fold['heldout_index'];actual=packet['y'][:,index:index+1]
            baseline=np.repeat(packet['x'][:,index:index+1,-1:,:D],H,axis=2);models={};scored=[];predictions=[];ids=[]
            for artifact in fold['artifacts']:
                model=load_model(artifact,model_root=folder);m=model['allowed_prediction_contexts']['HELDOUT_TEST'];width=model['shape']['features']
                prediction=predict(model,packet['x'][:,index:index+1,...,:width],m,purpose='HELDOUT_TEST')
                models[artifact['candidate_id']]=prediction;predictions.append(prediction);ids.append(artifact['candidate_id'])
                scored.append(dict(candidate_id=artifact['candidate_id'],metrics=evaluate(actual,prediction,baseline,m),artifact_sha256=artifact['sha256']))
            selected=np.concatenate([models[selector['selected_by_horizon'][str(minutes)]][:,:,h:h+1]for h,minutes in enumerate(metadata['horizons_minutes'])],axis=2)
            selected_meta=_subset(metadata,[index],len(metadata['feature_ids']));metrics=evaluate(actual,selected,baseline,selected_meta)
            directory=folder/('fold-'+str(index));path=directory/'test-predictions.npz';temporary=path.with_name(path.stem+'.tmp.npz')
            np.savez_compressed(temporary,actual=actual,predictions=np.stack(predictions),candidate_ids=np.asarray(ids),selected_prediction=selected,
                pair_ids=packet['pair_ids'],origin_times=packet['origin_times'],target_times=packet['target_times'])
            replace_with_retry(temporary,path)
            folds.append(dict(heldout_node=fold['heldout_node'],heldout_index=index,selected_by_horizon=selector['selected_by_horizon'],
                selector_sha256=fold['selector_sha256'],candidate_metrics=scored,selected_policy_metrics=metrics,
                comparison=dict(name='fold-'+str(index)+'/test-predictions.npz',sha256=sha(path)),test_rows=len(actual)))
        report=dict(schema_version=VERSION,holdout_id=holdout_id,dataset_id=binding['dataset_id'],dataset_manifest_sha256=binding['dataset_manifest_sha256'],
            pretest_sha256=closed['pretest_sha256'],primary_test_release_sha256=sha(release_path),protocol=PROTOCOL,
            folds=folds,test_reselection=False,scope=PROTOCOL['generalization_scope'],primary_graph_comparison_scope=PROTOCOL['comparison_scope'],
            deterministic_seed_variability='NOT_APPLICABLE',physical_approved=False,operational_writes=0)
        save(folder/'report.json',report)
        return report
