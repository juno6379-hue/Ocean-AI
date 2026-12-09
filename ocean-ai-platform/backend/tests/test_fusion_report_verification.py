"""Explicit synthetic completed studies, isolated from actual workers and data."""
from datetime import datetime,timedelta
from pathlib import Path
import copy
import json

import numpy as np
import pytest

from app.ml.fusion import evaluate,fit_model,load_model
from app.scripts import verify_fusion_model_reports as v


def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(v.canonical(value));return v.sha(path)


def npz(path,**values):
    path.parent.mkdir(parents=True,exist_ok=True);np.savez_compressed(path,**values)
    return dict(name=path.name,sha256=v.sha(path))


@pytest.fixture
def completed(tmp_path,monkeypatch):
    # Source Parquet/hour-cache I/O is separately exercised against actual
    # packets by independent pretest QA. This fixture isolates model/report I/O.
    monkeypatch.setattr(v,'verify_source_inputs',lambda *a,**k:dict(source_file_sha256s=[],source_hour_cache_sha256={}))
    root=tmp_path/'campaigns';data=tmp_path/'datasets';evidence=tmp_path/'evidence'
    cid='fusion-'+'1'*24;did='fusion-'+'2'*24;folder=root/cid;dataset=data/did
    meta=dict(representation='SCALAR',node_ids=['A','B','C'],source_ids=['GROUP:A','GROUP:B','GROUP:C'],
        feature_ids=['temperature','pressure'],target_components=['temperature'],coordinates=[[33,126],[35,128],[37,129]],
        coordinate_evidence=[{'synthetic':True}]*3,adjacency=[[0,.5,.5],[.5,0,.5],[.5,.5,0]],
        horizons_minutes=[60,360],cadence_seconds=3600,physical_approved=False,dataset_sha256='a'*64)
    w=dict(start='2024-01-01T00:00:00',train_end='2024-01-05T00:00:00',validation_end='2024-01-09T00:00:00',end='2024-01-13T00:00:00')
    nodes=[dict(source='SYNTHETIC_ONLY',station=code,grain={})for code in meta['node_ids']]
    manifest=dict(dataset_id=did,node_count=3,component_count=1,metadata=meta,features=[dict(key=k)for k in meta['feature_ids']],
        spec=dict(window=w,lookback_steps=4,horizons_minutes=[60,360],seasonal_period_minutes=1440,nodes=nodes),splits={})
    rng=np.random.default_rng(3);packets={};descriptors={}
    for split,low in [('TRAIN',w['start']),('VALIDATION',w['train_end']),('TEST',w['validation_end'])]:
        origins=[datetime.fromisoformat(low)+timedelta(hours=4+6*i)for i in range(8)];rows=[]
        for origin in origins:
            targets=[origin+timedelta(minutes=h)for h in [60,360]]
            row=dict(origin_time=origin.isoformat(),target_times=[t.isoformat()for t in targets],
                feature_times=[(origin-timedelta(hours=j)).isoformat()for j in [3,2,1,0]],
                seasonal_times=[(t-timedelta(days=1)).isoformat()for t in targets],split=split)
            row['pair_id']=v.digest(dict(nodes=nodes,row=row));rows.append(row)
        x=rng.normal(size=(8,3,4,2));y=np.repeat(x[:,:,-1:,:1],2,axis=2)+rng.normal(size=(8,3,2,1))
        p=dict(x=x,y=y,seasonal=np.repeat(x[:,:,-1:,:1],2,axis=2),origin_times=np.asarray([r['origin_time']for r in rows]),
            target_times=np.asarray([r['target_times']for r in rows]),pair_ids=np.asarray([r['pair_id']for r in rows]))
        packets[split]=p;directory=dataset/split
        a=npz(directory/'packet.npz',**p);m=write(directory/'membership.json',dict(rows=rows,membership_sha256=v.digest(rows)))
        descriptors[split]=dict(arrays=a,membership=dict(name='membership.json',sha256=m),rows=8)
        if split!='TEST':manifest['splits'][split]=descriptors[split]
    ms=write(dataset/'manifest.json',manifest)
    specs=[dict(model_id='fm-'+str(seed)*24,group_id='GROUP',family='Persistence',scope='POOLED',feature_set='MULTIVARIATE',seed=seed,parameters={})for seed in [1,2,3]]
    env=dict(source_sha256={},libraries={'numpy':np.__version__})
    plan=dict(candidates=specs,metadata=meta,dataset_id=did,dataset_manifest_sha256=ms,environment_sha256=v.digest(env),protocol=dict(seeds=[1,2,3]))
    ph=write(folder/'plan.json',plan);write(folder/'environment.json',env)
    results=[];proofs={};artifacts={};predictions=[]
    for spec in specs:
        path=folder/'models'/spec['model_id'];t=packets['TRAIN'];q=packets['VALIDATION'];test=packets['TEST']
        fitted=fit_model(dict(model_id='Persistence',scope='POOLED',seed=spec['seed']),t['x'],t['y'],q['x'],q['y'],meta,path/'pooled')
        model=load_model(fitted['artifact'],metadata=meta);val_pred=model.predict(q['x'],metadata=meta);test_pred=model.predict(test['x'],metadata=meta)
        validation=evaluate(q['y'],val_pred,np.repeat(q['x'][:,:,-1:,:1],2,axis=2),meta)
        raw=dict(model_id=spec['model_id'],status='SUCCEEDED',spec_sha256=v.digest(spec),dataset_manifest_sha256=ms,
            artifacts=[fitted['artifact']],validation_pair_ids_sha256=v.digest(q['pair_ids'].tolist()),
            validation_predictions=npz(path/'validation-predictions.npz',prediction=val_pred),validation=validation,
            test_used_for_fit=False,fresh_checkpoint_reload_verified=True)
        rh=write(path/'result.json',raw);proofs[spec['model_id']]=dict(path=str(path/'result.json'),sha256=rh,status='SUCCEEDED');artifacts[spec['model_id']]=raw['artifacts']
        result=dict(raw,test=evaluate(test['y'],test_pred,np.repeat(test['x'][:,:,-1:,:1],2,axis=2),meta));results.append(result);predictions.append(test_pred)
    validation=results[0]['validation'];cells=[dict(node_id=node['node_id'],horizon_minutes=r['horizon_minutes'],selection_loss_mean=r['mae'],selection_loss_std=0.)for node in validation['per_node']for r in node['per_horizon']]
    groups=[dict(group_id='GROUP',status='SUCCEEDED',validation=dict(selection_loss_mean=validation['selection_loss'],selection_loss_std=0.,per_node_horizon=cells))]
    selected={'60':'GROUP','360':'GROUP'};selected_node={code:dict(selected)for code in meta['node_ids']}
    selector=dict(plan_sha256=ph,test_used=False,all_candidates_closed=True,groups=groups,selected_by_horizon=selected,selected_by_node_horizon=selected_node,
        artifacts=artifacts,candidate_manifests=proofs)
    sh=write(folder/'selector.json',selector)
    release=dict(dataset_id=did,dataset_manifest_sha256=ms,selector_sha256=sh,split=descriptors['TEST'])
    release_sha=write(dataset/'test-release.json',release)
    test=packets['TEST'];comparison=npz(folder/'test-predictions.npz',actual=test['y'],predictions=np.stack(predictions),model_ids=np.asarray([s['model_id']for s in specs]),
        pair_ids=test['pair_ids'],origin_times=test['origin_times'],target_times=test['target_times'])
    report=dict(plan_sha256=ph,selector_sha256=sh,environment_sha256=v.digest(env),dataset_manifest_sha256=ms,test_release_sha256=release_sha,
        comparison=comparison,models=results,groups=groups,selected_by_horizon=selected,selected_by_node_horizon=selected_node,test_used_for_selection=False)
    report_sha=write(folder/'report.json',report)
    write(folder/'status.json',dict(selection_frozen=True,test_evaluated=True,report_sha256=report_sha,plan_sha256=ph,selector_sha256=sh))
    return dict(root=root,data_root=data,evidence_root=evidence,campaign=cid,folder=folder,dataset=dataset,packets=packets,manifest=manifest,plan=plan)


def verify(f):return v.verify_campaign(f['campaign'],root=f['root'],data_root=f['data_root'],evidence_root=f['evidence_root'])


def test_complete_synthetic_campaign_replays_models_scales_cells_and_val_selector(completed):
    receipt=verify(completed)
    assert receipt['status']=='PASS'and receipt['model_count']==3 and receipt['artifact_count']==3
    assert receipt['actual_fresh_reloads']==3 and receipt['actual_fresh_prediction_replays']==6
    assert receipt['max_replay_abs_difference']==0 and receipt['max_scaler_abs_difference']==0
    assert receipt['selector_verified']and receipt['metrics_verified']and receipt['test_not_used_in_fit']
    assert len(receipt['artifact_sha256s'])==receipt['artifact_count']
    first=next(iter(receipt['hyperparameter_summary'].values()))[0]
    assert first['actual_parameters']['lookback_steps']==4 and first['node_ids']==['A','B','C']
    assert 'path'not in json.dumps(first)and 'coefficient'not in json.dumps(first)
    assert Path(receipt['receipt_path']).is_file()


def test_test_not_ready_fails_before_opening_reports_or_models(tmp_path,monkeypatch):
    cid='fusion-'+'a'*24;write(tmp_path/cid/'status.json',dict(selection_frozen=True,test_evaluated=False))
    monkeypatch.setattr(v,'load_model',lambda *a,**k:pytest.fail('Must not load a model before TEST gate'))
    with pytest.raises(v.VerificationError,match='TEST_NOT_READY'):v.verify_campaign(cid,root=tmp_path)


def test_report_hash_tamper_rejected(completed):
    f=completed;path=f['folder']/'report.json';body=v.read(path);body['test_used_for_selection']=True;write(path,body)
    with pytest.raises(v.VerificationError,match='REPORT_SHA'):verify(f)


def test_artifact_tamper_rejected(completed):
    f=completed;path=Path(v.read(f['folder']/'report.json')['models'][0]['artifacts'][0]['path']);path.write_bytes(path.read_bytes()+b'tamper')
    with pytest.raises(v.VerificationError,match='MODEL_SHA'):verify(f)


def test_source_pair_digest_and_future_clock_tamper_rejected(completed):
    f=completed;rows=v.read(f['dataset']/'TRAIN'/'membership.json')['rows'];rows[0]['pair_id']='f'*64
    with pytest.raises(v.VerificationError,match='SOURCE_PAIR_DIGEST'):
        v._chronology(f['packets']['TRAIN'],rows,f['manifest'],'TRAIN',v.Checks())
    rows=v.read(f['dataset']/'TRAIN'/'membership.json')['rows'];rows[0]['feature_times'][-1]=rows[0]['target_times'][0]
    with pytest.raises(v.VerificationError):v._chronology(f['packets']['TRAIN'],rows,f['manifest'],'TRAIN',v.Checks())


def test_node_horizon_metric_context_cannot_reuse_global(completed):
    f=completed;m=f['plan']['metadata'];p=f['packets']['TEST'];pred=np.repeat(p['x'][:,:,-1:,:1],2,axis=2)
    result=evaluate(p['y'],pred,pred,m);result['per_node'][0]['per_horizon'][0]['mae']=result['global']['mae']+100
    with pytest.raises(v.VerificationError,match='METRIC_mae'):v.verify_metrics(p['y'],pred,pred,m,result,v.Checks())


def test_independent_circular_and_vector_math_definitions():
    def polar(values):return np.stack([np.sin(np.deg2rad(values)),np.cos(np.deg2rad(values))],axis=-1)
    actual=polar([359,1]).reshape(2,1,1,2);prediction=polar([1,359]).reshape(actual.shape)
    result=v.independent_metrics(actual,prediction,actual,'CIRCULAR')
    assert result['mae']==pytest.approx(2)and result['bias']==pytest.approx(0)and result['r2']is None
    actual=np.zeros((2,1,1,2));prediction=np.array([[3,4],[-3,-4]]).reshape(actual.shape)
    result=v.independent_metrics(actual,prediction,prediction,'VECTOR')
    assert result['mae']==result['rmse']==5 and result['vector_bias_norm']==0 and result['bias']is None
    assert result['direction_mae']is None


def test_train_only_scaler_guard_uses_remaining_actual_training(completed):
    f=completed;r=v.read(f['folder']/'report.json')['models'][0];model=load_model(r['artifacts'][0],metadata=f['plan']['metadata']);model.base.x_mean+=.1
    with pytest.raises(v.VerificationError,match='TRAIN_ONLY_SCALER'):
        v.verify_scalers(model,f['packets']['TRAIN']['x'],f['packets']['TRAIN']['y'],'SCALAR',v.Checks())


def test_selector_is_recomputed_from_three_seeds_validation_not_test(completed):
    f=completed;selector=v.read(f['folder']/'selector.json');scores={}
    for spec in f['plan']['candidates']:
        result=v.read(f['folder']/'models'/spec['model_id']/'result.json');scores[spec['model_id']]={(n['node_id'],h['horizon_minutes']):h['mae']for n in result['validation']['per_node']for h in n['per_horizon']}
    selector['selected_by_horizon']['60']='TEST_WINNER'
    with pytest.raises(v.VerificationError,match='GLOBAL_VAL_SELECTOR'):
        v.verify_selector(f['plan'],selector,{s['model_id']:v.read(f['folder']/'models'/s['model_id']/'result.json')for s in f['plan']['candidates']},scores,v.Checks())
