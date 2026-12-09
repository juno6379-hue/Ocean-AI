"""Synthetic protocol tests; no operational observations or model performance."""
import copy
from datetime import datetime,timezone
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from app.services import fusion_station_holdout as s


def packets(kind='SCALAR'):
    rng=np.random.default_rng(43);D=1 if kind=='SCALAR'else 2;F=D+2
    metadata=dict(representation=kind,node_ids=['EXACT_A','EXACT_B','EXACT_C'],source_ids=['GROUP:A:grain0','GROUP:B:grain0','GROUP:C:grain0'],
        feature_ids=[f'target{i}'for i in range(D)]+['pressure','wind'],target_components=[f'target{i}'for i in range(D)],
        coordinates=[[33,126],[35,128],[37,129]],horizons_minutes=[60,360],cadence_seconds=3600,dataset_sha256='c'*64,
        direction_convention='DECLARED_NUMERIC_SIN_COS',physical_approved=False)
    output=[]
    for O in (40,17,11):
        x=rng.normal(size=(O,3,4,F));y=np.repeat(x[:,:,-1:,:D],2,axis=2)+rng.normal(size=(O,3,2,D))*.2
        if kind=='CIRCULAR':
            y/=np.linalg.norm(y,axis=-1,keepdims=True)
        output.append(dict(x=x,y=y,pair_ids=np.asarray([f'{i:064x}'for i in range(O)]),
            origin_times=np.asarray([f'2025-01-{i%28+1:02}T00:00:00'for i in range(O)]),
            target_times=np.asarray([[f'2025-01-{i%28+1:02}T01:00:00',f'2025-01-{i%28+1:02}T06:00:00']for i in range(O)])))
    return metadata,output


@pytest.mark.parametrize('kind',['SCALAR','CIRCULAR','VECTOR_UV'])
def test_heldout_poison_cannot_change_scaler_weights_or_validation_selection(kind):
    meta,(train,val,_)=packets(kind);original=s.fit_fold(train,val,meta,1,dict(dataset_id='fixture'))
    tx=copy.deepcopy(train);vx=copy.deepcopy(val)
    tx['x'][:,1]=8e8;tx['y'][:,1]=-9e8;vx['x'][:,1]=-7e8;vx['y'][:,1]=6e8
    changed=s.fit_fold(tx,vx,meta,1,dict(dataset_id='fixture'))
    assert original['selected_by_horizon']==changed['selected_by_horizon']
    assert original['models']==changed['models']
    assert original['results']==changed['results']
    for model in original['models']:
        assert model['training_metadata']['node_ids']==['EXACT_A','EXACT_C']
        assert model['allowed_prediction_contexts']['HELDOUT_TEST']['node_ids']==['EXACT_B']
        assert model['heldout_values_used']is False


def test_scaler_and_ranges_use_only_remaining_training_not_validation():
    metadata,(train,val,_)=packets();val['x']+=10000
    fold=s.fit_fold(train,val,metadata,2,dict(dataset_id='fixture'))
    for model in fold['models']:
        F=model['shape']['features'];flat=train['x'][:,:2,...,:F].reshape(-1,4*F)
        np.testing.assert_allclose(model['x_mean'],flat.mean(axis=0),atol=0,rtol=0)
        np.testing.assert_allclose(model['training_feature_min'],flat.min(axis=0),atol=0,rtol=0)
        assert model['train_node_rows']==len(train['x'])*2


@pytest.fixture
def actual_shape_fixture(tmp_path,monkeypatch):
    metadata,values=packets();data_root=tmp_path/'datasets';root=tmp_path/'holdouts';dataset='fusion-'+'a'*24
    folder=data_root/dataset;folder.mkdir(parents=True)
    manifest=dict(dataset_id=dataset,node_count=3,component_count=1,metadata=metadata,
        splits={split:dict(membership=dict(sha256=(str(i)*64)))for i,split in enumerate(('TRAIN','VALIDATION'),1)})
    s.save(folder/'manifest.json',manifest);calls=[]
    def load(dataset_id,split,**kwargs):
        calls.append(split)
        if split=='TEST'and not kwargs.get('allow_test'):raise AssertionError('No TEST permission')
        return values[{'TRAIN':0,'VALIDATION':1,'TEST':2}[split]]
    monkeypatch.setattr(s,'data',lambda:SimpleNamespace(ROOT=data_root,load_split=load))
    return dict(root=root,data_root=data_root,dataset=dataset,folder=folder,manifest_sha=s.sha(folder/'manifest.json'),calls=calls)


def prepare(f):
    return s.prepare_holdouts(f['dataset'],f['manifest_sha'],root=f['root'],data_root=f['data_root'])


def test_prepare_closes_all_folds_hashes_replays_without_test(actual_shape_fixture):
    f=actual_shape_fixture;value=prepare(f)
    assert f['calls']==['TRAIN','VALIDATION']
    assert value['status']=='PRETEST_CLOSED'and len(value['folds'])==3
    assert value['heldout_validation_evaluated']is False and value['test_values_decoded']is False
    assert sum(len(x['artifacts'])for x in value['folds'])==18
    repeated=prepare(f);assert repeated==value
    assert f['calls']==['TRAIN','VALIDATION']


def test_finalize_gate_prevents_test_access(actual_shape_fixture):
    f=actual_shape_fixture;value=prepare(f)
    with pytest.raises(s.HoldoutError,match='TEST_NOT_RELEASED'):
        s.finalize_holdouts(value['holdout_id'],root=f['root'],data_root=f['data_root'])
    assert 'TEST'not in f['calls']


def test_cannot_newly_prepare_after_primary_test_release(actual_shape_fixture):
    f=actual_shape_fixture;s.save(f['folder']/'test-release.json',dict(dataset_id=f['dataset']))
    with pytest.raises(s.HoldoutError,match='CANNOT_NEWLY_PREPARE'):
        prepare(f)
    assert not f['calls']


def release(f):
    s.save(f['folder']/'test-release.json',dict(dataset_id=f['dataset'],dataset_manifest_sha256=f['manifest_sha'],test_used_for_fit_or_selection=False))


def test_actual_json_model_reload_inference_context_and_hash_guard(actual_shape_fixture):
    f=actual_shape_fixture;value=prepare(f);descriptor=value['folds'][0]['artifacts'][0]
    model=s.load_model(descriptor,model_root=f['root'])
    meta=model['allowed_prediction_contexts']['HELDOUT_TEST'];x=np.ones((3,1,4,model['shape']['features']))
    assert s.predict(model,x,meta,purpose='HELDOUT_TEST').shape==(3,1,2,1)
    changed=copy.deepcopy(meta);changed['node_ids']=['WRONG_SOURCE']
    with pytest.raises(s.HoldoutError,match='SOURCE_OR_SCOPE'):
        s.predict(model,x,changed,purpose='HELDOUT_TEST')
    Path(descriptor['path']).write_text('{}',encoding='utf-8')
    with pytest.raises(s.HoldoutError,match='MODEL_SHA_CHANGED'):
        s.verify_pretest(value['holdout_id'],root=f['root'],data_root=f['data_root'])


def test_selector_tamper_rejected_before_test(actual_shape_fixture):
    f=actual_shape_fixture;value=prepare(f);path=Path(value['folds'][0]['selector_path'])
    body=s.read(path);body['selected_by_horizon']['60']='NOT_FROZEN_MODEL';s.save(path,body,immutable=False);release(f)
    with pytest.raises(s.HoldoutError,match='SELECTOR_SHA_CHANGED'):
        s.finalize_holdouts(value['holdout_id'],root=f['root'],data_root=f['data_root'])
    assert 'TEST'not in f['calls']


def test_finalization_uses_frozen_remaining_node_val_selection_and_common_axes(actual_shape_fixture):
    f=actual_shape_fixture;closed=prepare(f);release(f)
    report=s.finalize_holdouts(closed['holdout_id'],root=f['root'],data_root=f['data_root'])
    assert f['calls']==['TRAIN','VALIDATION','TEST']
    assert len(report['folds'])==3 and report['test_reselection']is False
    for frozen,fold in zip(closed['folds'],report['folds']):
        assert fold['selected_by_horizon']==frozen['selected_by_horizon']
        assert fold['test_rows']==11
        assert fold['selected_policy_metrics']['global']['samples']==22
        assert all(c['metrics']['global']['samples']==22 for c in fold['candidate_metrics'])
    assert s.finalize_holdouts(closed['holdout_id'],root=f['root'],data_root=f['data_root'])==report
    assert f['calls']==['TRAIN','VALIDATION','TEST']


def test_changed_primary_release_binding_fails_before_test(actual_shape_fixture):
    f=actual_shape_fixture;closed=prepare(f)
    s.save(f['folder']/'test-release.json',dict(dataset_id='fusion-'+'b'*24,dataset_manifest_sha256=f['manifest_sha'],test_used_for_fit_or_selection=False))
    with pytest.raises(s.HoldoutError,match='RELEASE_BINDING_CHANGED'):
        s.finalize_holdouts(closed['holdout_id'],root=f['root'],data_root=f['data_root'])
    assert 'TEST'not in f['calls']
