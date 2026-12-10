"""Synthetic control fixtures; these are never reported as actual observations."""
from datetime import datetime,timedelta
from pathlib import Path
import copy
import types

import numpy as np
import pytest
from threadpoolctl import threadpool_limits
from sklearn.ensemble import HistGradientBoostingRegressor

from app.services import fusion_expansion_benchmark as b


@pytest.fixture(autouse=True)
def one_cpu_thread():
    with threadpool_limits(limits=1):yield


def fixture(tmp_path,monkeypatch,*,ragged=False):
    rng=np.random.default_rng(191)
    meta=dict(representation='SCALAR',target_type='SCALAR',node_ids=['A','B'],all_node_ids=['A','B'],
              source_ids=['SYNTHETIC_A','SYNTHETIC_B'],feature_ids=['target','covariate'],target_components=['target'],
              horizons_minutes=[60,360,1440],cadence_seconds=3600,lookback_steps=24,
              coordinates=[[35.,128.],[36.,129.]],coordinate_evidence=['SYNTHETIC','SYNTHETIC'],
              direction_convention='SYNTHETIC',clock_basis='NATIVE_SYNTHETIC_CLOCK')
    window=dict(start='2024-01-01T00:00:00',train_end='2025-01-01T00:00:00',validation_end='2026-01-01T00:00:00',end='2026-07-01T00:00:00')
    packets={}
    for split,start,count in [('TRAIN','2024-02-01',64),('VALIDATION','2025-02-01',32),('TEST','2026-02-01',32)]:
        origin=np.array([(datetime.fromisoformat(start)+timedelta(hours=6*i)).isoformat()for i in range(count)])
        targets=np.array([[(datetime.fromisoformat(t)+timedelta(minutes=h)).isoformat()for h in meta['horizons_minutes']]for t in origin])
        x=rng.normal(size=(count,2,24,2));y=np.repeat(x[:,:,-1:,:1]*.8+x[:,:,-2:-1,1:2]*.2,3,axis=2)
        if ragged:
            x=x.reshape(count*2,1,24,2);y=y.reshape(count*2,1,3,1)
            origin=np.repeat(origin,2);targets=np.repeat(targets,2,axis=0)
        packet=dict(x=x,y=y,seasonal=np.repeat(x[:,:,0:1,:1],3,axis=2),origin_times=origin,target_times=targets,
                    pair_ids=np.array([split+'-'+str(i)for i in range(len(x))]))
        if ragged:packet['row_node_ids']=np.tile(['A','B'],count)
        packets[split]=packet
    cid='fcase-'+'1'*24;did='fdata-'+'2'*24
    nodes=[dict(node_id=n,station=n,source='SYNTHETIC',grain={},coordinates=dict(latitude=35.+i,longitude=128.+i),coordinate_evidence='SYNTHETIC')for i,n in enumerate(['A','B'])]
    manifest=dict(dataset_id=did,case_id=cid,node_count=2,component_count=1,target_type='SCALAR',representation='SCALAR',
       metadata=meta,nodes=nodes,declared_nodes=nodes,excluded_nodes_before_fit=[],features=[dict(key=k)for k in meta['feature_ids']],target_components=['target'],
       spec=dict(layout='RAGGED_NODE_ROWS'if ragged else'SYNCHRONOUS_NODE_CUBE',protocol=dict(lookback_steps=24),window=window),
       window=window,clock_basis=meta['clock_basis'],splits={s:dict(rows=len(p['y']),coverage={})for s,p in packets.items()if s!='TEST'},
       binding=dict(case_spec_sha256='a'*64))
    catalog=dict(inventory_sha256='b'*64,catalog_sha256='c'*64,summary=dict(items=218,channels=2127),
       cases=[dict(case_id=cid,spec_sha256='a'*64,target_item='target',target_type='SCALAR',source='SYNTHETIC',grain={},node_ids=['A','B'],node_count=2,
                   layout=manifest['spec']['layout'],case_kind='SYNTHETIC_TEST_ONLY',protocol_id='SYNTHETIC',status='PLANNED',reason_codes=[])])
    released=[]
    def load(dataset_id,split,**kwargs):
        if split=='TEST':assert released,'TEST_READ_BEFORE_SELECTOR'
        return packets[split]
    def materialize(dataset_id,**kwargs):
        selector=b.read(kwargs['selector_path'])
        assert selector['all_candidates_closed']and selector['test_used']is False
        for proof in selector['candidate_manifests'].values():assert b.sha(proof['path'])==proof['sha256']
        assert b.sha(selector['expansion_plan_path'])==selector['expansion_plan_sha256']
        b.save(tmp_path/'data'/dataset_id/'test-release.json',{k:selector[k]for k in ('dataset_id','case_id','dataset_manifest_sha256','expansion_plan_sha256')})
        released.append(selector)
    mock=types.SimpleNamespace(ROOT=tmp_path/'data',__file__=__file__,load_split=load,materialize_test=materialize)
    mock.ROOT.mkdir()
    monkeypatch.setattr(b,'data',lambda:mock)
    monkeypatch.setattr(b,'catalog',lambda:types.SimpleNamespace(private_catalog=lambda **kw:catalog))
    monkeypatch.setattr(b,'_manifest',lambda *a,**k:manifest)
    monkeypatch.setattr(b,'_environment',lambda:{'SYNTHETIC_TEST_ONLY':True})
    monkeypatch.setattr(b.streaming,'source_identity',lambda:{'SYNTHETIC_CONTROL_FIXTURE_ONLY':'e'*64})
    monkeypatch.setattr(b,'resource_guard',lambda *a,**k:dict(free_disk_bytes=30*1024**3,available_memory_bytes=10*1024**3))
    # Full bootstrap arithmetic has separate independent oracle tests; these
    # fixtures isolate orchestration and never claim real uncertainty results.
    from app.services import fusion_expansion_reliability,fusion_reliability
    for module in (fusion_expansion_reliability,fusion_reliability):
        monkeypatch.setattr(module,'build_report',lambda *a,**k:dict(schema_version='SYNTHETIC_CONTROL_FIXTURE_ONLY'))
    b.save(mock.ROOT/'preparation-index.json',{cid:dict(status='READY_TRAIN_VALIDATION',dataset_id=did,manifest_sha256='d'*64)})
    return catalog,manifest,packets,released


def test_whole_stage_counts_candidates_are_unique_and_definitions_frozen():
    stages=b.stage_definitions();c=stages['CLASSICAL']['definition'];d=stages['DEEP']['definition']
    assert len(c['candidate_specs'])==24
    assert len(d['candidate_specs'])==96
    assert sum(s['reference_stage']is None for s in d['candidate_specs'])==72
    assert len(set(d['candidate_ids']))==96
    assert all(s['seed']==20261209 for s in c['candidate_specs'])
    assert stages['DEEP']['stage_plan_sha256']==b.digest(d)


@pytest.mark.parametrize('ragged',[False,True])
def test_window_stream_views_preserve_exact_rows_nodes_features_and_flatten(tmp_path,monkeypatch,ragged):
    _,m,p,_=fixture(tmp_path,monkeypatch,ragged=ragged);meta=b._metadata(m)
    spec=dict(scope='POOLED',feature_set='MULTIVARIATE')
    x,y,n,mm=b._training_views(p['TRAIN'],meta,spec)
    expected=p['TRAIN']['x'].reshape(-1,1,24,2)
    assert np.array_equal(x[np.arange(len(x))],expected)
    assert np.array_equal(y,p['TRAIN']['y'].reshape(-1,1,3,1))
    assert n.tolist()==list(np.tile(['A','B'],64))
    assert mm['node_ids']==['RAGGED_ROW']and mm['all_node_ids']==['A','B']
    for i,node in enumerate(meta['node_ids']):
        lx,ly,ln,lm=b._training_views(p['TRAIN'],meta,dict(scope='LOCAL',feature_set='UNIVARIATE'),i)
        expected=p['TRAIN']['x'][i::2,:,:,:1]if ragged else p['TRAIN']['x'][:,i:i+1,:,:1]
        assert np.array_equal(lx[:],expected)
        assert len(ly)==64 and set(ln)=={node}and lm['node_ids']==[node]


@pytest.mark.parametrize('ragged',[False,True])
def test_fixed_packet_rejects_duplicate_pairs_wrong_node_and_test_boundary(tmp_path,monkeypatch,ragged):
    _,m,p,_=fixture(tmp_path,monkeypatch,ragged=ragged);plan=dict(metadata=b._metadata(m),window=m['window'])
    b.validate_packet(p['VALIDATION'],plan,'VALIDATION')
    wrong=copy.deepcopy(p['VALIDATION']);wrong['pair_ids'][1]=wrong['pair_ids'][0]
    with pytest.raises(b.ExpansionBenchmarkError,match='PAIR_AXES'):b.validate_packet(wrong,plan,'VALIDATION')
    wrong=copy.deepcopy(p['VALIDATION']);wrong['target_times'][0,0]='2026-01-01T00:00:00'
    with pytest.raises(b.ExpansionBenchmarkError,match='TARGET_SPLIT'):b.validate_packet(wrong,plan,'VALIDATION')


def test_preparation_is_readonly_and_planned_campaign_is_not_available(tmp_path,monkeypatch):
    cat,m,p,released=fixture(tmp_path,monkeypatch)
    expansion=b.create_expansion(root=tmp_path/'runs')
    assert expansion['total_cases']==1 and not expansion['cases'][0]['stage_status']['CLASSICAL']['campaign_available']
    result=b.run_expansion(expansion['expansion_id'],root=tmp_path/'runs',prepare_only=True)
    assert result['prepared_cases']==1 and result['cases'][0]['stage_status']['CLASSICAL']['campaign_available']
    assert not released
    assert result['stage_counts']['CLASSICAL']['completed']==0


def test_case_subset_keeps_global_denominator_and_unknown_or_duplicate_fails(tmp_path,monkeypatch):
    cat,_,_,_=fixture(tmp_path,monkeypatch)
    for i in range(2,63):cat['cases'].append(dict(cat['cases'][0],case_id='fcase-'+f'{i:024x}'))
    expansion=b.create_expansion(root=tmp_path/'runs');eid=expansion['expansion_id']
    assert expansion['returned_rows']==50 and expansion['total_cases']==62
    cid=cat['cases'][-1]['case_id'];selected=b.get_expansion(eid,case_ids=[cid],root=tmp_path/'runs')
    assert selected['returned_rows']==1 and selected['cases'][0]['case_id']==cid and selected['stage_counts']['CLASSICAL']['total']==62
    with pytest.raises(b.ExpansionBenchmarkError):b.get_expansion(eid,case_ids=[cid,cid],root=tmp_path/'runs')
    with pytest.raises(b.ExpansionBenchmarkError,match='NOT_FOUND'):b.get_expansion(eid,case_ids=['fcase-'+'f'*24],root=tmp_path/'runs')


@pytest.mark.parametrize('ragged',[False,True])
def test_actual_synthetic_ridge_fit_save_reload_resume_validation_compare_and_cas(tmp_path,monkeypatch,ragged):
    _,m,p,released=fixture(tmp_path,monkeypatch,ragged=ragged)
    root=tmp_path/'runs';exp=b.create_expansion(root=root)
    # Persistence first, then exact Ridge; no pruning based on score.
    specs=b.candidate_specs('CLASSICAL')
    chosen=[next(s for s in specs if s['family']==name and s['scope']=='LOCAL'and s['feature_set']=='UNIVARIATE')for name in ['Persistence','Ridge']]
    state=b.run_expansion(exp['expansion_id'],root=root,prepare_only=True)
    cid=state['cases'][0]['campaign_ids']['CLASSICAL'];directory=root/cid
    plan=b.read(directory/'plan.json');train=p['TRAIN'];validation=p['VALIDATION']
    for spec in chosen:
        path=directory/'models'/spec['model_id'];path.mkdir(parents=True)
        result=b._fit_candidate(path,spec,train,validation,plan,lambda _:None)
        b.save(path/'result.json',result,immutable=True)
        assert result['status']=='SUCCEEDED'and result['fresh_checkpoint_reload_verified']
        assert np.allclose(b._artifact_predict(result,validation,plan),b._prediction_file(directory,spec,result),atol=1e-9)
    internal=b.read(directory/'status.json');b._campaign_state(directory,plan,internal,validation)
    public=b.get_campaign(cid,root=root)
    nodehash=public['pair_population_sha256_by_node']['VALIDATION']['A']
    compare=b.compare(cid,public['validation_snapshot_sha256'],nodehash,'CLASSICAL',model_ids=[s['model_id']for s in chosen],node_index=0,horizon_hours=6,split='VALIDATION',limit=3,offset=2,root=root)
    assert len(compare['rows'])==3 and compare['total_rows']==32
    assert compare['metrics'][0]['samples']==32
    assert compare['pair_population_sha256']==nodehash
    assert all(r['node_id']=='A'for r in public['models'][0]['validation']['per_node']if r['node_id']=='A')
    with pytest.raises(b.ExpansionBenchmarkError,match='STALE'):b.compare(cid,'0'*64,nodehash,'CLASSICAL',split='VALIDATION',root=root)
    with pytest.raises(b.ExpansionBenchmarkError,match='PAIR_POPULATION'):b.compare(cid,public['validation_snapshot_sha256'],'0'*64,'CLASSICAL',split='VALIDATION',root=root)
    with pytest.raises(b.ExpansionBenchmarkError,match='STAGE_MISMATCH'):b.compare(cid,public['validation_snapshot_sha256'],nodehash,'DEEP',split='VALIDATION',root=root)
    with pytest.raises(b.ExpansionBenchmarkError,match='TEST_NOT_READY'):b.compare(cid,'0'*64,nodehash,'CLASSICAL',root=root)
    assert not released
    # A source/model tamper must fail closed before reuse.
    r=b._result(directory,chosen[0]);a=Path(r['artifacts'][0]['path']);a.write_bytes(a.read_bytes()+b'x')
    with pytest.raises(b.ExpansionBenchmarkError,match='ARTIFACT_CHANGED'):b._result(directory,chosen[0])


def test_ragged_metrics_are_equal_node_and_never_rich_node_weighted():
    packet=dict(y=np.zeros((101,1,1,1)),row_node_ids=np.array(['A']*100+['B']))
    pred=np.ones_like(packet['y']);pred[-1]=100
    meta=dict(node_ids=['A','B'],target_components=['t'],horizons_minutes=[60],representation='SCALAR')
    value=b.evaluate_packet(packet,pred,np.ones_like(pred),meta)
    assert value['selection_loss']==50.5 and value['global']['samples']==101
    assert value['per_horizon'][0]['mae']==50.5


def test_real_runner_cannot_enable_synthetic_epoch_bypass(tmp_path,monkeypatch):
    _,m,p,_=fixture(tmp_path,monkeypatch)
    plan=dict(environment=b._environment(),training_config=dict(synthetic_only=True,min_epochs=1,max_epochs=1))
    with pytest.raises(b.ExpansionBenchmarkError,match='SYNTHETIC_BYPASS'):b._assert_environment(plan)


def test_resource_wait_disk_memory_and_single_worker_guard(monkeypatch,tmp_path):
    monkeypatch.setattr(b.shutil,'disk_usage',lambda _:types.SimpleNamespace(free=9*1024**3))
    with pytest.raises(b.ExpansionBenchmarkError,match='10_GIB'):b.resource_guard(tmp_path)
    monkeypatch.setattr(b.shutil,'disk_usage',lambda _:types.SimpleNamespace(free=20*1024**3))
    monkeypatch.setattr(b.psutil,'virtual_memory',lambda:types.SimpleNamespace(available=100))
    with pytest.raises(b.ExpansionBenchmarkError,match='MEMORY'):b.resource_guard(tmp_path)


def test_classical_stage_full_selector_then_test_closed_before_deep(tmp_path,monkeypatch):
    _,_,_,released=fixture(tmp_path,monkeypatch,ragged=True)
    root=tmp_path/'runs';exp=b.create_expansion(root=root)
    state=b.run_expansion(exp['expansion_id'],root=root,max_candidates=24)
    row=state['cases'][0];assert row['stage_status']['CLASSICAL']['test_evaluated']
    assert row['stage_status']['DEEP']['status']=='WAITING_CLASSICAL_BREADTH'
    assert len(released)==1 and released[0]['stage']=='CLASSICAL'
    assert state['model_fits']>24 # LOCAL fits actual separate A and B artifacts.
    public=b.get_campaign(row['campaign_ids']['CLASSICAL'],root=root)
    assert public['selection_frozen']and public['test_evaluated']
    mid=next(m['model_id']for m in public['models']if m['status']=='SUCCEEDED')
    cmp=b.compare(public['campaign_id'],public['report_sha256'],public['pair_population_sha256_by_node']['TEST']['B'],
                  'CLASSICAL',model_ids=[mid],node_index=1,horizon_hours=24,limit=2,root=root)
    assert cmp['total_rows']==32 and cmp['metrics'][0]['samples']==32 and len(cmp['rows'])==2
    assert cmp['selection_basis']=='VALIDATION_ONLY'


def test_first_case_test_failure_does_not_starve_next_ready_case(tmp_path,monkeypatch):
    cat,m,packets,released=fixture(tmp_path,monkeypatch)
    second='fcase-'+'3'*24
    cat['cases'].append(dict(cat['cases'][0],case_id=second))
    source=b.data();index=b.read(source.ROOT/'preparation-index.json')
    index[second]=dict(index[m['case_id']]);b.save(source.ROOT/'preparation-index.json',index)
    original=source.materialize_test
    def materialize(dataset_id,**kwargs):
        selector=b.read(kwargs['selector_path'])
        if selector['case_id']==m['case_id']:raise b.ExpansionBenchmarkError('FROZEN_TEST_POPULATION_INSUFFICIENT_NO_RESELECTION',422)
        return original(dataset_id,**kwargs)
    source.materialize_test=materialize
    root=tmp_path/'runs';exp=b.create_expansion(root=root)
    result=b.run_expansion(exp['expansion_id'],root=root,max_candidates=48)
    first,last=result['cases']
    assert first['stage_status']['CLASSICAL']['status']=='BLOCKED_FROZEN_TEST_POPULATION'
    assert last['stage_status']['CLASSICAL']['test_evaluated']
    assert len(released)==1
    assert first['stage_status']['CLASSICAL']['selection_frozen']


def test_new_ready_case_is_adopted_without_changing_first_case_plan_or_retraining(tmp_path,monkeypatch):
    cat,m,packets,released=fixture(tmp_path,monkeypatch)
    second='fcase-'+'3'*24;cat['cases'].append(dict(cat['cases'][0],case_id=second))
    root=tmp_path/'runs';exp=b.create_expansion(root=root)
    first=b.run_expansion(exp['expansion_id'],root=root,max_candidates=24)
    first_campaign=first['cases'][0]['campaign_ids']['CLASSICAL']
    before=b.sha(root/first_campaign/'plan.json');selector=b.sha(root/first_campaign/'selector.json')
    assert not(root/first_campaign/'report.json').exists()and not released
    source=b.data();index=b.read(source.ROOT/'preparation-index.json');index[second]=dict(index[m['case_id']])
    b.save(source.ROOT/'preparation-index.json',index)
    result=b.run_expansion(exp['expansion_id'],root=root,max_candidates=24)
    assert result['prepared_cases']==2 and result['stage_counts']['CLASSICAL']['completed']==2
    assert b.sha(root/first_campaign/'plan.json')==before and b.sha(root/first_campaign/'selector.json')==selector
    assert len(released)==2


def test_zero_prepared_cases_never_become_completed_grid(tmp_path,monkeypatch):
    _,_,_,released=fixture(tmp_path,monkeypatch)
    b.save(b.data().ROOT/'preparation-index.json',{})
    root=tmp_path/'runs';exp=b.create_expansion(root=root)
    result=b.run_expansion(exp['expansion_id'],root=root)
    assert result['prepared_cases']==0 and result['status']=='WAITING_AUTHORITATIVE_PREPARATION'
    assert result['test_evaluated_campaigns']==0 and result['stage_counts']['CLASSICAL']['completed']==0
    assert not released


def test_windows_read_retry_only_for_transient_permission_errors(monkeypatch):
    calls=[]
    def locked():
        calls.append(1)
        if len(calls)<3:
            error=PermissionError('SYNTHETIC_WINDOWS_LOCK');error.winerror=32;raise error
        return 'complete-bytes'
    monkeypatch.setattr(b.time,'sleep',lambda _:None)
    assert b._io(locked)=='complete-bytes'and len(calls)==3
    for error in (ValueError('bad-json'),PermissionError('unrelated')):
        with pytest.raises(type(error)):b._io(lambda:(_ for _ in ()).throw(error))
