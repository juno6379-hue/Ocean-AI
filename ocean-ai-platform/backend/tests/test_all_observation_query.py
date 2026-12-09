"""Synthetic transport fixtures, never actual model performance or DB access."""
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from datetime import datetime,timedelta
import inspect
import json

import numpy as np
import pytest

from app.services import all_observation_benchmark as b
from app.services import all_observation_query as q


@pytest.fixture
def fixture(tmp_path):
    cid='abench-'+'1'*24;jid='channel-'+'2'*20
    folder=tmp_path/cid/jid;folder.mkdir(parents=True)
    candidates=[];actual=np.array([[1.,2.,3.],[4.,5.,6.],[7.,8.,9.]])
    predictions=np.stack([actual+.25,actual-.5],axis=1)
    for index,family in enumerate(['Persistence','Ridge']):
        metric={'per_horizon':[dict(horizon_minutes=h,count=3,mae=.25 if index==0 else .5,rmse=.25 if index==0 else .5,bias=.25 if index==0 else -.5,r2=None,skill_vs_persistence=0 if index==0 else -1) for h in [60,360,1440]]}
        candidates.append(dict(candidate_id=family+'-synthetic',family=family,validation=metric,test=metric))
    origins=[datetime(2026,1,1)+timedelta(hours=6*i) for i in range(3)]
    target_times=np.array([[(t+timedelta(hours=h)).isoformat(sep=' ') for h in [1,6,24]] for t in origins])
    arrays=dict(actual=actual,predictions=predictions,pair_ids=np.array(['synthetic-0','synthetic-1','synthetic-2']),
        origin_times=np.array([t.isoformat(sep=' ') for t in origins]),target_times=target_times)
    descriptor=b._npz(folder/'test-predictions.npz',**arrays)
    selector_sha=b._save(folder/'selector.json',dict(selection_basis='VALIDATION_ONLY',test_used=False))
    choice=dict(choice_id='synthetic-only',source='SYNTHETIC_TEST_ONLY',station='NOT_ACTUAL',item='WATER_TEMP',grain={},unit=None,clock_basis='NATIVE_UNCONFIRMED',representation='SCALAR')
    report=dict(candidates=candidates,choice=choice,protocol={'horizons_minutes':[60,360,1440]},comparison=descriptor,
        selector_sha256=selector_sha,selected_candidate_id=candidates[0]['candidate_id'],
        selected_by_horizon={str(h):candidates[0]['candidate_id'] for h in [60,360,1440]},test_snapshot_sha256='e'*64)
    report_sha=b._save(folder/'report.json',report)
    b._save(folder/'status.json',dict(selection_frozen=True,test_evaluated=True,report_sha256=report_sha,pretest_snapshot_sha256='f'*64))
    b._save(folder.parent/'plan.json',dict(protocol=report['protocol'],channels=[dict(task_id=jid,choice=choice,window={'start':'2023-01-01 00:00:00','train_end':'2025-01-01 00:00:00','validation_end':'2026-01-01 00:00:00','end':'2026-07-01 00:00:00'})]))
    return cid,jid,folder,report_sha


@pytest.mark.parametrize('horizon',[1,6,24])
@pytest.mark.parametrize('offset,limit',[(0,2000),(1,1),(10,20)])
def test_eager_query_is_deep_equal_to_frozen_projection(fixture,tmp_path,horizon,offset,limit):
    cid,jid,_,sha=fixture
    old_global=b.comparison;old_code=b.compare.__code__
    expected=b.compare(cid,jid,sha,None,horizon,limit=limit,offset=offset,root=tmp_path)
    actual=q.compare(cid,jid,sha,None,horizon,limit=limit,offset=offset,root=tmp_path)
    assert actual==expected
    assert b.comparison is old_global and b.compare.__code__ is old_code


def test_each_npz_array_is_decompressed_once(fixture,tmp_path,monkeypatch):
    cid,jid,_,sha=fixture;original=np.load;reads=Counter()
    class Archive:
        def __init__(self,value):self.value=value
        def __enter__(self):return self
        def __exit__(self,*args):self.value.close()
        def __getitem__(self,key):reads[key]+=1;return self.value[key]
    monkeypatch.setattr(q.np,'load',lambda *a,**k:Archive(original(*a,**k)))
    q.compare(cid,jid,sha,None,1,root=tmp_path)
    assert reads=={key:1 for key in q._KEYS}


def test_default_keyword_default_and_closure_are_propagated_without_global_mutation():
    def factory(token):
        def call(value=2,*,multiplier=3):
            return token,value,multiplier,comparison('explicit-synthetic')  # noqa: F821
        return call
    original=factory('captured')
    before=dict(original.__globals__)
    bound=q._with_comparison(original,lambda value:'reader:'+value)
    assert inspect.signature(bound)==inspect.signature(original)
    assert bound.__code__ is original.__code__ and bound.__closure__ is original.__closure__
    assert bound()==('captured',2,3,'reader:explicit-synthetic')
    assert original.__globals__==before
    bound.__kwdefaults__['multiplier']=7
    assert original.__kwdefaults__=={'multiplier':3}


def test_concurrent_projection_calls_preserve_original_globals(fixture,tmp_path):
    cid,jid,_,sha=fixture;before=b.comparison;original_globals=b.compare.__globals__.copy()
    def run(h):return q.compare(cid,jid,sha,None,h,root=tmp_path)
    with ThreadPoolExecutor(max_workers=4) as workers:
        results=list(workers.map(run,[1,6,24,1,24,6]))
    assert [r['horizon_hours'] for r in results]==[1,6,24,1,24,6]
    assert b.comparison is before and b.compare.__globals__==original_globals


@pytest.mark.parametrize('file,expected',[('selector.json','SELECTOR_HASH_CHANGED'),
    ('report.json','REPORT_HASH_CHANGED'),('test-predictions.npz','COMPARISON_HASH_CHANGED')])
def test_original_integrity_gates_still_fail_before_array_access(fixture,tmp_path,monkeypatch,file,expected):
    cid,jid,folder,sha=fixture
    path=folder/file;path.write_bytes(path.read_bytes()+b'changed')
    monkeypatch.setattr(q.np,'load',lambda *_a,**_k:pytest.fail('Hash gates precede decompression'))
    with pytest.raises(b.BenchmarkError,match=expected):q.compare(cid,jid,sha,None,1,root=tmp_path)


def test_original_test_not_ready_and_revision_gates(fixture,tmp_path,monkeypatch):
    cid,jid,folder,sha=fixture
    with pytest.raises(b.BenchmarkError,match='REPORT_REVISION_STALE'):
        q.compare(cid,jid,'0'*64,None,1,root=tmp_path)
    state=json.loads((folder/'status.json').read_bytes());state['selection_frozen']=False
    b._save(folder/'status.json',state)
    monkeypatch.setattr(q.np,'load',lambda *_a,**_k:pytest.fail('Closed TEST must not open NPZ'))
    with pytest.raises(b.BenchmarkError,match='TEST_NOT_READY'):
        q.compare(cid,jid,sha,None,1,root=tmp_path)


@pytest.mark.parametrize('models,horizon,limit,offset,code',[
    (['unknown'],1,20,0,'COMPARISON_MODEL_SELECTION_INVALID'),
    (None,2,20,0,'HORIZON_NOT_IN_FROZEN_PROTOCOL'),
    (None,1,2001,0,'LIMIT_INVALID'),(None,1,20,-1,'OFFSET_INVALID')])
def test_original_scope_guards_preserved(fixture,tmp_path,models,horizon,limit,offset,code):
    cid,jid,_,sha=fixture
    with pytest.raises(b.BenchmarkError,match=code):
        q.compare(cid,jid,sha,models,horizon,limit=limit,offset=offset,root=tmp_path)
