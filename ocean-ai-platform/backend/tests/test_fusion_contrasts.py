"""Synthetic immutable fixtures only; never describes actual fitted scores."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta
from pathlib import Path
import json

import numpy as np
import pytest

from app.services import fusion_contrasts as c


def save(path,value):
    path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(c._binary(value));return c._sha(path)


@pytest.fixture
def fixture(tmp_path):
    root=tmp_path/'campaigns';out=tmp_path/'contrast';data=tmp_path/'data';ids=[]
    for i in range(5):
        cid='fusion-'+str(i)*24;ids.append(cid);folder=root/cid;dataset='fusion-'+str(i+5)*24
        dh=save(data/dataset/'manifest.json',{'fixture':'not actual observations'})
        env=save(folder/'environment.json',{'source_sha256':{}});specs=[]
        def group(family,scope,features,alpha=None):
            gid='g-'+str(len(specs));params={} if alpha is None else {'alpha':alpha}
            for seed in (20261209,20261210,20261211):
                specs.append(dict(model_id='fm-'+str(len(specs)),group_id=gid,family=family,scope=scope,
                                  feature_set=features,seed=seed,parameters=params))
        for alpha in (.1,1.,10.):
            for scope in ('LOCAL','POOLED'):
                for features in ('UNIVARIATE','MULTIVARIATE'):group('Ridge',scope,features,alpha)
        for family in ('TemporalGNN','TemporalGRU','STGCN','TemporalCNN_NoGraph'):
            for features in ('UNIVARIATE','MULTIVARIATE'):group(family,'POOLED',features)
        meta=dict(node_ids=['N0','N1','N2'],horizons_minutes=[60,360,1440],target_components=['RAW_TIDE'],
                  target_type='SCALAR',clock_basis='NATIVE_UNAPPROVED')
        plan=dict(campaign_id=cid,dataset_id=dataset,dataset_manifest_sha256=dh,environment_sha256=env,
                  candidates=specs,metadata=meta,data_root=str(data),protocol={'seeds':[20261209,20261210,20261211]})
        ph=save(folder/'plan.json',plan)
        save(folder/'status.json',dict(test_evaluated=False,selection_frozen=False,plan_sha256=ph,environment_sha256=env))
    return root,out,data,ids


def seal(fixture):
    root,out,data,ids=fixture
    return c.freeze(ids,benchmark_root=root,output_root=out)


def complete(fixture,cid):
    root,out,data,_=fixture;folder=root/cid;plan=c._read(folder/'plan.json');meta=plan['metadata']
    selector=dict(test_used=False,all_candidates_closed=True,selected_by_horizon={},selected_by_node_horizon={})
    sh=save(folder/'selector.json',selector)
    rng=np.random.default_rng(817);truth=rng.normal(size=(120,3,3,1));groups=[]
    for gid in dict.fromkeys(s['group_id'] for s in plan['candidates']):
        groups.append(dict(group_id=gid,status='SUCCEEDED',model_ids=[s['model_id'] for s in plan['candidates'] if s['group_id']==gid]))
    times=np.asarray([(datetime(2026,1,1)+timedelta(days=i)).isoformat() for i in range(120)])
    np.savez_compressed(folder/'test.npz',actual=truth,predictions=np.stack([truth+rng.normal(size=truth.shape)*.3 for _ in plan['candidates']]),
        model_ids=np.asarray([s['model_id'] for s in plan['candidates']]),origin_times=times)
    release=save(data/plan['dataset_id']/'test-release.json',dict(selector_sha256=sh,dataset_manifest_sha256=plan['dataset_manifest_sha256']))
    report=dict(dataset_id=plan['dataset_id'],dataset_manifest_sha256=plan['dataset_manifest_sha256'],plan_sha256=c._sha(folder/'plan.json'),
        environment_sha256=plan['environment_sha256'],selector_sha256=sh,test_used_for_selection=False,
        selected_by_horizon={},selected_by_node_horizon={},test_release_sha256=release,groups=groups,
        comparison={'name':'test.npz','sha256':c._sha(folder/'test.npz')})
    rh=save(folder/'report.json',report)
    state=c._read(folder/'status.json');state.update(test_evaluated=True,selection_frozen=True,report_sha256=rh)
    save(folder/'status.json',state);return rh


def test_fixed_six_multi_six_pool_four_graph_contrasts(fixture):
    root,_,_,ids=fixture;result=c.definitions(c._read(root/ids[0]/'plan.json'))
    assert len(result)==16
    assert {k:sum(r['category']==k for r in result)for k in ('MULTIVARIATE_EFFECT','POOLING_EFFECT','GRAPH_EFFECT')}=={
        'MULTIVARIATE_EFFECT':6,'POOLING_EFFECT':6,'GRAPH_EFFECT':4}
    assert all(len(r['candidate_model_ids'])==len(r['reference_model_ids'])==3 for r in result)


@pytest.mark.parametrize('mutation',['test','selector','missing_seed'])
def test_freeze_rejects_late_test_selector_or_changed_seed_group(fixture,mutation):
    root,out,_,ids=fixture;folder=root/ids[0]
    if mutation=='test':
        value=c._read(folder/'status.json');value['test_evaluated']=True;save(folder/'status.json',value)
    elif mutation=='selector':save(folder/'selector.json',{})
    else:
        value=c._read(folder/'plan.json');value['candidates'].pop(0);h=save(folder/'plan.json',value)
        state=c._read(folder/'status.json');state['plan_sha256']=h;save(folder/'status.json',state)
    with pytest.raises(c.ContrastError):c.freeze(ids,benchmark_root=root,output_root=out)
    assert not(out/'plan.json').exists()


def test_freeze_is_immutable_and_records_native_identity_without_paths(fixture):
    root,out,_,ids=fixture;first=seal(fixture);raw=(out/'plan.json').read_bytes()
    assert first==c.freeze(ids,benchmark_root=root,output_root=out)
    assert raw==(out/'plan.json').read_bytes()
    value=json.loads(raw);assert len(value['campaigns'])==5 and value['test_opened_during_freeze'] is False
    assert str(root) not in raw.decode() and value['source_sha256']==c._source_hashes()


def test_incomplete_campaign_cannot_open_test_arrays(fixture,monkeypatch):
    root,out,_,ids=fixture;f=seal(fixture)
    monkeypatch.setattr(c.np,'load',lambda *a,**k:pytest.fail('unfinished TEST opened'))
    with pytest.raises(c.ContrastError,match='TEST_NOT_READY'):
        c.evaluate(ids[0],expected_plan_sha256=f['plan_sha256'],expected_report_sha256='a'*64,benchmark_root=root,output_root=out)


def test_completed_fixture_is_paired_not_persistence_and_hash_bound(fixture):
    root,out,_,ids=fixture;f=seal(fixture);rh=complete(fixture,ids[0])
    result=c.evaluate(ids[0],expected_plan_sha256=f['plan_sha256'],expected_report_sha256=rh,benchmark_root=root,output_root=out)
    public=c.public_result(ids[0],benchmark_root=root,output_root=out)
    assert result['rows']==16*4*3*3 and public['pretest_frozen'] is True
    assert public['protocol']['test_reselection'] is False
    row=public['rows'][0]
    assert row['skill_vs_reference']==pytest.approx(1-row['candidate_rmse']/row['reference_rmse'])
    assert row['rmse_improvement']==pytest.approx(row['reference_rmse']-row['candidate_rmse'])
    assert all('skill_vs_persistence' not in r for r in public['rows'])
    assert {r['block_days'] for r in public['rows']}=={3,7,14}
    text=json.dumps(public);assert str(root) not in text and str(out) not in text and 'prediction' not in public
    assert c.evaluate(ids[0],expected_plan_sha256=f['plan_sha256'],expected_report_sha256=rh,benchmark_root=root,output_root=out)==result


@pytest.mark.parametrize('tamper',['stale','comparison','result','source'])
def test_stale_or_tampered_results_are_rejected(fixture,tamper):
    root,out,_,ids=fixture;f=seal(fixture);rh=complete(fixture,ids[0])
    c.evaluate(ids[0],expected_plan_sha256=f['plan_sha256'],expected_report_sha256=rh,benchmark_root=root,output_root=out)
    if tamper=='stale':
        with pytest.raises(c.ContrastError,match='STALE'):
            c.evaluate(ids[0],expected_plan_sha256=f['plan_sha256'],expected_report_sha256='f'*64,benchmark_root=root,output_root=out)
        return
    if tamper=='comparison':(root/ids[0]/'test.npz').write_bytes(b'corrupt immutable fixture')
    elif tamper=='result':
        path=out/'results'/(ids[0]+'.json');value=c._read(path);value['rows'][0]['candidate_rmse']=123.;save(path,value)
    else:
        path=out/'plan.json';value=c._read(path);value['source_sha256']['app/services/fusion_contrasts.py']='0'*64;save(path,value)
    with pytest.raises(c.ContrastError):c.public_result(ids[0],benchmark_root=root,output_root=out)


def test_exclusive_publication_never_overwrites_another_complete_record(tmp_path):
    path=tmp_path/'record.json'
    def publish(i):
        try:c._write_immutable(path,{'writer':i,'complete':'x'*10000},tmp_path);return True
        except c.ContrastError:return False
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(publish,[1,2]))
    assert sum(results)==1 and c._read(path)['writer'] in (1,2)
    assert not list(tmp_path.glob('*.tmp'))
    with pytest.raises(c.ContrastError,match='OUTSIDE_ROOT'):c._safe(tmp_path/'..'/'outside.json',tmp_path)
