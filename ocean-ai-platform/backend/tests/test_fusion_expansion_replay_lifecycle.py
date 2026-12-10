"""Real model fits in isolated synthetic cases, never actual experiment TEST.

This closes the normal CLASSICAL selector/TEST lifecycle before exercising the
independent verifier. Only the data source, bounded stage catalogue and optional
bootstrap report are synthetic fixtures. Saved Ridge artifacts are really fit,
serialized, reloaded and replayed; no actual campaign file is read or changed.
"""
from __future__ import annotations

import copy
import hashlib
import importlib.util
from pathlib import Path
import numpy as np
import pytest
from sklearn.ensemble import HistGradientBoostingRegressor
from threadpoolctl import threadpool_limits

from app.services import fusion_expansion_benchmark as b
from app.scripts import verify_fusion_expansion as replay

_spec=importlib.util.spec_from_file_location('_isolated_expansion_fixture',Path(__file__).with_name('test_fusion_expansion_benchmark.py'))
_fixtures=importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fixtures)


@pytest.fixture(autouse=True)
def one_thread():
    with threadpool_limits(limits=1):yield


def _bounded_stages(monkeypatch):
    stages=b.stage_definitions()
    candidates=stages['CLASSICAL']['definition']['candidate_specs']
    chosen=[next(s for s in candidates if s['family']==family and s['scope']==scope and s['feature_set']==features
                 and(family!='Ridge'or s['parameters']=={'alpha':1.}))
            for family,scope,features in [('Persistence','LOCAL','UNIVARIATE'),('Ridge','LOCAL','UNIVARIATE'),('Ridge','POOLED','MULTIVARIATE')]]
    for stage in b.STAGES:
        specs=chosen if stage=='CLASSICAL'else[dict(s,reference_stage='CLASSICAL')for s in chosen]
        definition=dict(stages[stage]['definition'],candidate_specs=specs,candidate_ids=[s['candidate_id']for s in specs],
                        fixture_scope='SYNTHETIC_CONTROL_THREE_PREREGISTERED_MODELS')
        stages[stage]=dict(definition=definition,stage_plan_sha256=b.digest(definition))
    monkeypatch.setattr(b,'stage_definitions',lambda:copy.deepcopy(stages))
    return chosen


def _case(tmp_path,monkeypatch,*,ragged=False,kind='SCALAR',partial=False):
    # Keep atomic temporary receipt names below Windows MAX_PATH without
    # changing any production path or global platform setting.
    tmp_path=tmp_path.parent/('fxr-'+hashlib.sha256(str(tmp_path).encode()).hexdigest()[:10])
    tmp_path.mkdir()
    _,manifest,packets,released=_fixtures.fixture(tmp_path,monkeypatch,ragged=ragged)
    chosen=_bounded_stages(monkeypatch)
    manifest['spec'].update(target_item='SYNTHETIC_TARGET',source='SYNTHETIC_SOURCE',grain={})
    if kind!='SCALAR':
        manifest.update(target_type='CIRCULAR'if kind=='CIRCULAR'else'VECTOR',representation=kind,component_count=2,
                        target_components=['target_x','target_y'],features=[dict(key=k)for k in ['target_x','target_y','covariate']])
        meta=manifest['metadata'];meta.update(representation=kind,target_type=manifest['target_type'],
                           feature_ids=['target_x','target_y','covariate'],target_components=['target_x','target_y'])
        for split,packet in packets.items():
            raw=packet['x'];one=raw[...,:1]
            x=np.concatenate([np.sin(one),np.cos(one),raw[...,1:2]],axis=-1)if kind=='CIRCULAR'else np.concatenate([one,-one*.5,raw[...,1:2]],axis=-1)
            target=packet['y']
            y=np.concatenate([np.sin(target),np.cos(target)],axis=-1)if kind=='CIRCULAR'else np.concatenate([target,-target*.5],axis=-1)
            packet.update(x=x,y=y,seasonal=np.repeat(x[:,:,0:1,:2],3,axis=2))
    data_root=b.data().ROOT;manifest_path=data_root/manifest['dataset_id']/'manifest.json'
    msha=b.save(manifest_path,manifest,immutable=True)
    index=b.read(data_root/'preparation-index.json')
    index[manifest['case_id']]['manifest_sha256']=msha;b.save(data_root/'preparation-index.json',index)
    def manifest_reader(dataset_id,expected,root):
        assert dataset_id==manifest['dataset_id']and b.sha(manifest_path)==expected
        return manifest
    monkeypatch.setattr(b,'_manifest',manifest_reader)
    root=tmp_path/'campaigns';expansion=b.create_expansion(root=root)
    if partial:
        b.run_expansion(expansion['expansion_id'],root=root,max_candidates=1)
    else:
        b.run_expansion(expansion['expansion_id'],root=root,max_candidates=len(chosen))
    state=b.get_expansion(expansion['expansion_id'],root=root)
    campaign_id=state['cases'][0]['campaign_ids']['CLASSICAL'];directory=root/campaign_id
    return dict(root=root,eid=expansion['expansion_id'],cid=campaign_id,directory=directory,
                packets=packets,manifest=manifest,released=released,chosen=chosen)


def _assert_verifier_cannot_fit_or_materialize(monkeypatch):
    def forbidden(*args,**kwargs):raise AssertionError('READONLY_CHECKER_MUST_NOT_FIT_OR_MATERIALIZE')
    monkeypatch.setattr(b.data(),'materialize_test',forbidden)
    monkeypatch.setattr(b.streaming,'fit',forbidden)
    monkeypatch.setattr(b.base.models(),'fit_model',forbidden)


def _rebind_candidate_for_equation_oracle(case,mid):
    """Deliberately re-seal fixture metadata so equations, not only SHA, fail."""
    directory=case['directory'];selector=b.read(directory/'selector.json')
    selector['candidate_manifests'][mid]['sha256']=b.sha(directory/'models'/mid/'result.json')
    selector_sha=b.save(directory/'selector.json',selector)
    state=b.read(directory/'status.json');state['selector_sha256']=selector_sha;b.save(directory/'status.json',state)


@pytest.mark.parametrize('ragged',[False,True])
@pytest.mark.parametrize('kind',['SCALAR','CIRCULAR','VECTOR_UV'])
def test_closed_classical_validation_and_already_released_test_replay_are_exact(tmp_path,monkeypatch,ragged,kind):
    case=_case(tmp_path,monkeypatch,ragged=ragged,kind=kind)
    assert len(case['released'])==1
    public=b.get_campaign(case['cid'],root=case['root'])
    assert public['selection_frozen']and public['test_evaluated']
    _assert_verifier_cannot_fit_or_materialize(monkeypatch)
    validation=replay.verify_campaign(case['cid'],root=case['root'],split='VALIDATION')
    test=replay.verify_campaign(case['cid'],root=case['root'],split='TEST')
    for proof,split in [(validation,'VALIDATION'),(test,'TEST')]:
        assert proof['status']=='PASS'and proof['verified_models']==3 and proof['model_fits']==0
        assert proof['test_opened']is False and proof['test_arrays_read']==(split=='TEST')
        assert proof['max_fresh_prediction_difference']<1e-9
        assert len(proof['metric_rows'])==3*2*3
        assert {(r['node_id'],r['samples'])for r in proof['metric_rows']}=={('A',32),('B',32)}
        assert all(r['stage']=='CLASSICAL'and r['split']==split and r['parameters']in ['{}','{"alpha": 1.0}']for r in proof['metric_rows'])
    dependencies=test['dependencies']
    assert str((case['directory']/'report.json').resolve())in dependencies
    assert str((case['directory']/'selector.json').resolve())in dependencies
    report=b.read(case['directory']/'report.json')
    assert dependencies[str((case['directory']/report['comparison']['name']).resolve())]==report['comparison']['sha256']
    assert replay.verify_campaign(case['cid'],root=case['root'],split='TEST')==test


def test_closed_test_is_not_read_while_only_one_candidate_snapshot_exists(tmp_path,monkeypatch):
    case=_case(tmp_path,monkeypatch,partial=True)
    before=replay.verify_campaign(case['cid'],root=case['root'],split='VALIDATION')
    assert before['verified_models']==1 and not case['released']
    public=b.get_campaign(case['cid'],root=case['root']);assert not public['selection_frozen']
    original=b.data().load_split
    def readonly_load(dataset_id,split,**kwargs):
        if split=='TEST':raise AssertionError('CLOSED_TEST_WAS_READ')
        return original(dataset_id,split,**kwargs)
    with monkeypatch.context()as bounded:
        bounded.setattr(b.data(),'load_split',readonly_load)
        proof=replay.verify_campaign(case['cid'],root=case['root'],split='TEST')
        assert proof['status']=='NOT_READY'and proof['verified_models']==0
    b.run_expansion(case['eid'],root=case['root'],max_candidates=2)
    after=replay.verify_campaign(case['cid'],root=case['root'],split='VALIDATION')
    assert after['verified_models']==3 and before['verified_models']==1
    assert set(before['dependencies'])<set(after['dependencies'])
    assert len(list((case['directory']/'independent-replay').glob('validation-*.json')))==2
    assert len(case['released'])==1
    _assert_verifier_cannot_fit_or_materialize(monkeypatch)
    assert replay.verify_campaign(case['cid'],root=case['root'],split='TEST')['verified_models']==3


def test_wrong_stored_metric_is_denied_even_when_candidate_replay_matches(tmp_path,monkeypatch):
    case=_case(tmp_path,monkeypatch)
    spec=case['chosen'][1];path=case['directory']/'models'/spec['model_id']/'result.json'
    value=b.read(path);value['validation']['per_node'][0]['per_horizon'][0]['mae']+=1.
    b.save(path,value)
    _rebind_candidate_for_equation_oracle(case,spec['model_id'])
    _assert_verifier_cannot_fit_or_materialize(monkeypatch)
    with pytest.raises(ValueError,match='METRIC_MISMATCH'):
        replay.verify_campaign(case['cid'],root=case['root'],split='VALIDATION')


@pytest.mark.parametrize('member',['model','axes','release'])
def test_test_descriptor_hash_mismatch_is_denied_before_receipt(tmp_path,monkeypatch,member):
    case=_case(tmp_path,monkeypatch);report=b.read(case['directory']/'report.json')
    if member=='model':path=case['directory']/report['comparison']['model_files'][0]['name']
    elif member=='axes':path=case['directory']/report['comparison']['name']
    else:path=b.data().ROOT/case['manifest']['dataset_id']/'test-release.json'
    # ZIP readers permit trailing bytes and JSON accepts trailing whitespace.
    # Numeric equality cannot substitute for the recorded exact file digest.
    original=path.read_bytes();path.write_bytes(original+b' ')
    _assert_verifier_cannot_fit_or_materialize(monkeypatch)
    with pytest.raises((ValueError,b.ExpansionBenchmarkError,AssertionError)):
        replay.verify_campaign(case['cid'],root=case['root'],split='TEST')
    assert not list((case['directory']/'independent-replay').glob('test-*.json'))


def test_stored_population_count_is_verified_in_addition_to_metric_values(tmp_path,monkeypatch):
    case=_case(tmp_path,monkeypatch);spec=case['chosen'][1]
    path=case['directory']/'models'/spec['model_id']/'result.json';result=b.read(path)
    result['validation']['per_node'][0]['per_horizon'][0]['samples']+=1
    b.save(path,result)
    _rebind_candidate_for_equation_oracle(case,spec['model_id'])
    _assert_verifier_cannot_fit_or_materialize(monkeypatch)
    with pytest.raises(ValueError,match='SAMPLE|POPULATION|COUNT'):
        replay.verify_campaign(case['cid'],root=case['root'],split='VALIDATION')


def test_report_stage_cannot_be_rebound_to_other_stage(tmp_path,monkeypatch):
    case=_case(tmp_path,monkeypatch);directory=case['directory'];report=b.read(directory/'report.json')
    report['stage']='DEEP';report_sha=b.save(directory/'report.json',report)
    state=b.read(directory/'status.json');state['report_sha256']=report_sha;b.save(directory/'status.json',state)
    _assert_verifier_cannot_fit_or_materialize(monkeypatch)
    with pytest.raises(ValueError,match='STAGE_CHANGED'):
        replay.verify_campaign(case['cid'],root=case['root'],split='TEST')


@pytest.mark.parametrize('member',['origin_times','target_times','pair_ids','row_node_ids','actual'])
def test_saved_axes_cannot_be_changed_even_with_rewritten_outer_hashes(tmp_path,monkeypatch,member):
    case=_case(tmp_path,monkeypatch,ragged=True);directory=case['directory'];report=b.read(directory/'report.json')
    descriptor=report['comparison'];path=directory/descriptor['name']
    with np.load(path,allow_pickle=False)as file:arrays={k:file[k].copy()for k in file.files}
    if member=='actual':arrays[member][0,0,0,0]+=.25
    else:arrays[member][[0,2]]=arrays[member][[2,0]]
    # Row-node permutation must actually differ; the normal alternating order
    # places the same node at indices0/2.
    if member=='row_node_ids':arrays[member][[0,1]]=arrays[member][[1,0]]
    saved=b.base.save_npz(path,**arrays);report['comparison'].update(saved)
    report['comparison_sha256']=b.digest(report['comparison'])
    report_sha=b.save(directory/'report.json',report)
    state=b.read(directory/'status.json');state.update(report_sha256=report_sha,comparison_sha256=report['comparison_sha256']);b.save(directory/'status.json',state)
    _assert_verifier_cannot_fit_or_materialize(monkeypatch)
    with pytest.raises(ValueError,match='AXES_OR_ACTUAL_POPULATION'):
        replay.verify_campaign(case['cid'],root=case['root'],split='TEST')


def test_report_cannot_announce_a_different_winner_from_frozen_validation(tmp_path,monkeypatch):
    case=_case(tmp_path,monkeypatch);directory=case['directory'];report=b.read(directory/'report.json')
    current=report['selected_by_horizon']['60'];report['selected_by_horizon']['60']=next(g['group_id']for g in report['groups']if g['group_id']!=current)
    sha=b.save(directory/'report.json',report);state=b.read(directory/'status.json');state['report_sha256']=sha;b.save(directory/'status.json',state)
    _assert_verifier_cannot_fit_or_materialize(monkeypatch)
    with pytest.raises(ValueError,match='VALIDATION_SELECTION_CHANGED'):
        replay.verify_campaign(case['cid'],root=case['root'],split='TEST')


def test_even_a_rebound_selector_is_recomputed_from_val_before_test_read(tmp_path,monkeypatch):
    case=_case(tmp_path,monkeypatch);directory=case['directory'];selector=b.read(directory/'selector.json')
    prior=selector['selected_by_horizon']['60'];selector['selected_by_horizon']['60']=next(g['group_id']for g in selector['groups']if g['group_id']!=prior)
    selector_sha=b.save(directory/'selector.json',selector)
    report=b.read(directory/'report.json');report.update(selector_sha256=selector_sha,selected_by_horizon=selector['selected_by_horizon'])
    report_sha=b.save(directory/'report.json',report);state=b.read(directory/'status.json')
    state.update(selector_sha256=selector_sha,report_sha256=report_sha,selected_by_horizon=selector['selected_by_horizon']);b.save(directory/'status.json',state)
    original=b.data().load_split
    def no_test(dataset_id,split,**kwargs):
        assert split!='TEST','FORGED_VAL_SELECTOR_REACHED_TEST'
        return original(dataset_id,split,**kwargs)
    monkeypatch.setattr(b.data(),'load_split',no_test)
    _assert_verifier_cannot_fit_or_materialize(monkeypatch)
    with pytest.raises(ValueError,match='GLOBAL_SELECTION_CHANGED'):
        replay.verify_campaign(case['cid'],root=case['root'],split='TEST')


def test_cached_receipt_still_checks_source_guards_and_its_own_content(tmp_path,monkeypatch):
    case=_case(tmp_path,monkeypatch);_assert_verifier_cannot_fit_or_materialize(monkeypatch)
    proof=replay.verify_campaign(case['cid'],root=case['root'],split='VALIDATION')
    def unavailable(*args,**kwargs):raise ValueError('SOURCE_SPLIT_HASH_CHANGED')
    with monkeypatch.context()as patch:
        patch.setattr(b.data(),'load_split',unavailable)
        with pytest.raises(ValueError,match='SOURCE_SPLIT_HASH_CHANGED'):
            replay.verify_campaign(case['cid'],root=case['root'],split='VALIDATION')
    file=next((case['directory']/'independent-replay').glob('validation-*.json'))
    changed=b.read(file);changed['metric_rows'][0]['mae']+=100;b.save(file,changed)
    with pytest.raises(ValueError,match='RECEIPT_CONTENT_CHANGED'):
        replay.verify_campaign(case['cid'],root=case['root'],split='VALIDATION')


def test_vector_signed_component_bias_is_independently_checked(tmp_path,monkeypatch):
    case=_case(tmp_path,monkeypatch,kind='VECTOR_UV');spec=case['chosen'][1]
    path=case['directory']/'models'/spec['model_id']/'result.json';result=b.read(path)
    result['validation']['per_node'][0]['component_bias'][0]+=1
    b.save(path,result);_rebind_candidate_for_equation_oracle(case,spec['model_id']);_assert_verifier_cannot_fit_or_materialize(monkeypatch)
    with pytest.raises(ValueError,match='METRIC_MISMATCH'):
        replay.verify_campaign(case['cid'],root=case['root'],split='VALIDATION')


def test_selector_commit_window_creates_new_receipt_when_only_freeze_state_advances(tmp_path,monkeypatch):
    case=_case(tmp_path,monkeypatch);directory=case['directory'];state=b.read(directory/'status.json')
    state['selection_frozen']=False;b.save(directory/'status.json',state)
    _assert_verifier_cannot_fit_or_materialize(monkeypatch)
    before=replay.verify_campaign(case['cid'],root=case['root'],split='VALIDATION')
    state['selection_frozen']=True;b.save(directory/'status.json',state)
    after=replay.verify_campaign(case['cid'],root=case['root'],split='VALIDATION')
    assert before['selection_frozen']is False and after['selection_frozen']is True
    assert before['dependencies']==after['dependencies']
    assert len(list((directory/'independent-replay').glob('validation-*.json')))==2


@pytest.mark.parametrize('member',['node','horizon','train_rows'])
def test_extra_node_horizon_or_wrong_training_population_is_not_ignored(tmp_path,monkeypatch,member):
    case=_case(tmp_path,monkeypatch);spec=case['chosen'][1]
    path=case['directory']/'models'/spec['model_id']/'result.json';result=b.read(path)
    if member=='node':result['validation']['per_node'].append(dict(result['validation']['per_node'][0],node_id='UNKNOWN'))
    elif member=='horizon':result['validation']['per_node'][0]['per_horizon'].append(dict(result['validation']['per_node'][0]['per_horizon'][0],horizon_minutes=999))
    else:result['train_rows']+=1
    b.save(path,result);_rebind_candidate_for_equation_oracle(case,spec['model_id']);_assert_verifier_cannot_fit_or_materialize(monkeypatch)
    with pytest.raises(ValueError,match='POPULATION'):
        replay.verify_campaign(case['cid'],root=case['root'],split='VALIDATION')


def test_no_prepared_cases_has_zero_bound_skips_but_whole_queue_stays_incomplete(tmp_path,monkeypatch):
    _fixtures.fixture(tmp_path,monkeypatch);b.save(b.data().ROOT/'preparation-index.json',{})
    root=tmp_path/'campaigns';expansion=b.create_expansion(root=root)
    b.run_expansion(expansion['expansion_id'],root=root,prepare_only=True)
    proof=replay.verify_expansion(expansion['expansion_id'],root=root)
    assert proof['pending_campaigns']==0 and proof['bounded_unvisited_available_campaigns']==0
    assert proof['pending_campaigns_semantics']=='ONLY_AVAILABLE_CAMPAIGNS_SKIPPED_BY_BOUND_NOT_WHOLE_QUEUE'
    assert proof['declared_cases']==1 and proof['declared_stage_cases']==2
    assert proof['whole_expansion_complete']is False and proof['whole_inventory_success']is False
    assert proof['verified_campaigns']==0
    assert proof['not_test_evaluated_including_blocked_by_stage']=={'CLASSICAL':1,'DEEP':1}


def test_partial_validation_snapshot_cannot_claim_whole_expansion_complete(tmp_path,monkeypatch):
    case=_case(tmp_path,monkeypatch,partial=True);_assert_verifier_cannot_fit_or_materialize(monkeypatch)
    proof=replay.verify_expansion(case['eid'],root=case['root'],max_campaigns=1)
    assert proof['verified_validation_campaigns']==1 and proof['verified_test_campaigns']==0
    assert proof['verified_model_split_evaluations']==1
    assert proof['pending_campaigns']==1 and proof['bounded_unvisited_available_campaigns']==1
    assert proof['declared_stage_cases']==2 and proof['whole_expansion_complete']is False
    assert proof['not_test_evaluated_including_blocked_by_stage']=={'CLASSICAL':1,'DEEP':1}
    assert proof['verifier_source_sha256']==b.sha(replay.__file__)
    folder,state,_=b._read_expansion(case['eid'],case['root'])
    state.update(phase='ALL_DECLARED_STAGES_CLOSED',status='PARTIAL_SCOPE_DECLARED_QUEUE_CLOSED',full_inventory_success=False)
    b.save(folder/'status.json',state)
    terminal=replay.verify_expansion(case['eid'],root=case['root'],max_campaigns=1)
    assert terminal['whole_expansion_complete']is True and terminal['whole_inventory_success']is False


@pytest.mark.parametrize('cached',[False,True])
def test_frozen_candidate_elapsed_metadata_tamper_is_denied_before_cached_return(tmp_path,monkeypatch,cached):
    case=_case(tmp_path,monkeypatch);_assert_verifier_cannot_fit_or_materialize(monkeypatch)
    if cached:assert replay.verify_campaign(case['cid'],root=case['root'],split='VALIDATION')['status']=='PASS'
    spec=case['chosen'][1];path=case['directory']/'models'/spec['model_id']/'result.json'
    result=b.read(path);result['elapsed_seconds']+=10.;b.save(path,result)
    with pytest.raises(ValueError,match='CANDIDATE_PROOF_HASH_CHANGED'):
        replay.verify_campaign(case['cid'],root=case['root'],split='VALIDATION')


@pytest.mark.parametrize('member',['missing_candidate','status'])
def test_resealed_selector_cannot_drop_candidate_or_change_terminal_status(tmp_path,monkeypatch,member):
    case=_case(tmp_path,monkeypatch);directory=case['directory'];selector=b.read(directory/'selector.json')
    mid=case['chosen'][1]['model_id']
    if member=='missing_candidate':selector['candidate_manifests'].pop(mid)
    else:selector['candidate_manifests'][mid]['status']='FAILED'
    selector_sha=b.save(directory/'selector.json',selector);state=b.read(directory/'status.json');state['selector_sha256']=selector_sha;b.save(directory/'status.json',state)
    _assert_verifier_cannot_fit_or_materialize(monkeypatch)
    with pytest.raises(ValueError,match='CLOSURE_CHANGED|CANDIDATE_STATUS'):
        replay.verify_campaign(case['cid'],root=case['root'],split='VALIDATION')


def _unpublished_selector(case):
    directory=case['directory'];path=directory/'selector.json';payload=path.read_bytes()
    path.unlink();state=b.read(directory/'status.json');state['selection_frozen']=False;b.save(directory/'status.json',state)
    def publish():
        path.write_bytes(payload);state['selection_frozen']=True;b.save(directory/'status.json',state)
    return publish


@pytest.mark.parametrize('cached',[False,True])
def test_selector_first_append_retries_a_fresh_or_cached_unfrozen_snapshot(tmp_path,monkeypatch,cached):
    case=_case(tmp_path,monkeypatch);publish=_unpublished_selector(case)
    _assert_verifier_cannot_fit_or_materialize(monkeypatch)
    if cached:
        prefix=replay.verify_campaign(case['cid'],root=case['root'],split='VALIDATION')
        assert prefix['selection_frozen']is False
    original=b._packet;calls=[]
    def append_during_packet(plan,split):
        value=original(plan,split);calls.append(split)
        if len(calls)==1:publish()
        return value
    monkeypatch.setattr(b,'_packet',append_during_packet)
    proof=replay.verify_campaign(case['cid'],root=case['root'],split='VALIDATION')
    assert proof['status']=='PASS'and proof['selection_frozen']is True
    assert calls==['VALIDATION','VALIDATION']
    assert str((case['directory']/'selector.json').resolve())in proof['dependencies']
    assert len(list((case['directory']/'independent-replay').glob('validation-*.json')))==(2 if cached else 1)


def test_selector_append_does_not_hide_changed_old_artifact_or_retry_it(tmp_path,monkeypatch):
    case=_case(tmp_path,monkeypatch);publish=_unpublished_selector(case)
    _assert_verifier_cannot_fit_or_materialize(monkeypatch)
    original=b._artifact_predict;snapshots=[];get=b.get_campaign;changed=[]
    def public(*args,**kwargs):
        snapshots.append(1);return get(*args,**kwargs)
    def tamper_after_replay(result,packet,plan):
        values=original(result,packet,plan)
        if not changed:
            artifact=Path(result['artifacts'][0]['path']);artifact.write_bytes(artifact.read_bytes()+b' ')
            changed.append(artifact);publish()
        return values
    monkeypatch.setattr(b,'get_campaign',public);monkeypatch.setattr(b,'_artifact_predict',tamper_after_replay)
    with pytest.raises(ValueError,match='ARTIFACT_CHANGED'):
        replay.verify_campaign(case['cid'],root=case['root'],split='VALIDATION')
    assert len(snapshots)==1
    assert not list((case['directory']/'independent-replay').glob('validation-*.json'))


def test_selector_append_does_not_hide_changed_old_result_metadata(tmp_path,monkeypatch):
    case=_case(tmp_path,monkeypatch);publish=_unpublished_selector(case)
    _assert_verifier_cannot_fit_or_materialize(monkeypatch)
    original=b._artifact_predict;changed=[]
    def tamper_after_replay(result,packet,plan):
        values=original(result,packet,plan)
        if not changed:
            file=case['directory']/'models'/result['model_id']/'result.json'
            saved=b.read(file);saved['elapsed_seconds']+=1.;b.save(file,saved);publish();changed.append(1)
        return values
    monkeypatch.setattr(b,'_artifact_predict',tamper_after_replay)
    with pytest.raises(ValueError,match='REPLAY_DEPENDENCIES_CHANGED'):
        replay.verify_campaign(case['cid'],root=case['root'],split='VALIDATION')
    assert not list((case['directory']/'independent-replay').glob('validation-*.json'))


def test_selector_snapshot_retry_never_catches_other_delta_or_exceeds_two_retries(tmp_path,monkeypatch):
    before={'old-artifact':'a'};selector=str((tmp_path/'selector.json').resolve())
    for split,public,report,after in [
        ('TEST',{'selection_frozen':False},None,{**before,selector:'b'}),
        ('VALIDATION',{'selection_frozen':True},None,{**before,selector:'b'}),
        ('VALIDATION',{'selection_frozen':False},{},{**before,selector:'b'}),
        ('VALIDATION',{'selection_frozen':False},None,{'old-artifact':'changed',selector:'b'}),
        ('VALIDATION',{'selection_frozen':False},None,{**before,selector:'b','extra':'c'}),
    ]:
        with pytest.raises(ValueError,match='DEPENDENCIES_CHANGED'):
            replay._check_dependency_snapshot(before,after,tmp_path,public,split,report)
    calls=[]
    def retryable(*args,**kwargs):calls.append(1);raise replay._SelectorSnapshotAppeared()
    monkeypatch.setattr(replay,'_verify_campaign_snapshot',retryable)
    with pytest.raises(ValueError,match='RETRY_LIMIT'):replay.verify_campaign('fixture')
    assert len(calls)==3
