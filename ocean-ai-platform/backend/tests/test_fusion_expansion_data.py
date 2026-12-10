"""Isolated synthetic protocol fixtures; never evidence of actual skill."""
from datetime import datetime,timedelta
from pathlib import Path
import gzip,json
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from app.services import fusion_expansion_data as d
from app.services import fusion_expansion_catalog as c


def channel(item,representation='SCALAR',grain=None):
 return dict(choice_id=c.digest(dict(item=item,grain=grain)),source='GD_OBS_BU',station='TW_0001',item=item,grain=grain or{key:None for key in d.base.DEPTH_KEYS},representation=representation,scalar_forecast_eligible=representation=='SCALAR',numeric_rows=100,numeric_count_complete=True,unit_evidence=[dict(sql='TW.sql',sql_sha256='0'*64,unit_literal='deg'if representation=='CIRCULAR_DEGREES'else'm')],monthly_coverage=[])


@pytest.fixture
def source(tmp_path,monkeypatch):
 monkeypatch.setattr(d,'MIN_FREE_BYTES',0);monkeypatch.setattr(d,'_direction_evidence',lambda x:x['unit_evidence'])
 first=datetime(2024,1,1);channels=[channel('WATER_TEMP'),channel('CURRENT_SPEED'),channel('CURRENT_DIRECT','CIRCULAR_DEGREES')];rows=[]
 for h in range(5):
  for minute in (0,10,20,30,40,50):
   clock=first+timedelta(hours=h,minutes=minute)
   for item,value in (('WATER_TEMP',h+minute/60),('CURRENT_SPEED',2.),('CURRENT_DIRECT',350. if minute<30 else 10.)):
    rows.append(dict(OBS_POST_ID='TW_0001',OBS_ITEM_CODE=item,OBS_TIME=clock.isoformat(),OBS_VALUE=str(value),QC_FLAG='',MQC_FLAG='',WATER_STEP=None,FROM_DEPTH=None,TO_DEPTH=None))
 # Equal duplicate is one native observation. Conflicting duplicate excludes
 # the entire scalar hour without hiding that hour's circular observations.
 rows.append(dict(rows[0]));bad=dict(rows[18]);bad['OBS_VALUE']='999';rows.append(bad)
 path=tmp_path/'actual-fixture.parquet';pq.write_table(pa.Table.from_pylist(rows),path);s=path.stat()
 f=dict(file_index=1,source='GD_OBS_BU',station=None,item=None,path=str(path),root=str(tmp_path),sha256=d.sha(path),source_sha256='1'*64,bytes=s.st_size,mtime_ns=s.st_mtime_ns,month='2024-01',available_start=first.isoformat(),available_end=(first+timedelta(hours=5)).isoformat())
 node=dict(source='GD_OBS_BU',station='TW_0001',grain=channels[0]['grain'],node_id='TW_0001',choices={x['item']:x['choice_id']for x in channels})
 return tmp_path,node,dict(channels=channels),[f],first


def test_month_warehouse_exact_dedup_circle_vector_and_hash(source):
 root,node,catalog,assets,first=source
 r=d._month_cache(node,first,first+timedelta(hours=5),catalog,assets,root)
 assert r['raw_rows']==74 # Four complete bins: 72 + equal/conflicting copies.
 p=dict(window=dict(start=first.isoformat(),train_end=(first+timedelta(hours=5)).isoformat()),scalar_items=['WATER_TEMP','CURRENT_SPEED'],circular_items=['CURRENT_DIRECT'],target_type='SCALAR',feature_ids=['WATER_TEMP','CURRENT_DIRECT_sin','CURRENT_DIRECT_cos'])
 policy=d._policies([r],p,node['choices']);assert all(v['cadence_seconds']==600 and v['minimum_unique_finite_clocks']==3 for v in policy.values())
 values,ids,audit=d._node_hours([r],policy,p)
 assert len(values)==3 and first+timedelta(hours=2)not in values
 row=values[first+timedelta(hours=1)];assert row[0]==pytest.approx(25/60)
 assert row[1]==pytest.approx(0,abs=1e-14)and row[2]==pytest.approx(np.cos(np.deg2rad(10)))
 p.update(target_type='VECTOR',target_item='DERIVED_VECTOR:CURRENT_SPEED+CURRENT_DIRECT',native_dependencies=['CURRENT_SPEED','CURRENT_DIRECT'],feature_ids=['NUMERIC_VECTOR_X','NUMERIC_VECTOR_Y'])
 vec,_,_=d._node_hours([r],policy,p);assert vec[first+timedelta(hours=1)]==pytest.approx([0,2*np.cos(np.deg2rad(10))],abs=1e-14)
 assert d._month_cache(node,first,first+timedelta(hours=5),catalog,assets,root)==r
 cache=Path(r['cache_directory']);(cache/'statistics.npz').write_bytes(b'corrupt')
 with pytest.raises(d.ExpansionError,match='HOUR_CACHE_ARRAY'):d._cached(cache)


def spec(first,nodes,layout='SYNCHRONOUS_NODE_CUBE'):
 return dict(window=dict(start=first.isoformat(),train_end=(first+timedelta(days=14)).isoformat(),validation_end=(first+timedelta(days=21)).isoformat(),end=(first+timedelta(days=28)).isoformat()),layout=layout,nodes=[dict(node_id=n)for n in nodes],feature_ids=['T'],target_components=['T'],protocol=dict(origin_stride_minutes=360,lookback_steps=24,horizons_minutes=[60,360,1440],seasonal_period_minutes=1440,minimum_month_fraction=.5,minimum_months=dict(TRAIN=0,VALIDATION=0,TEST=0),minimum_origins=dict(TRAIN=40,VALIDATION=12,TEST=12)))


def test_causal_purged_exact_windows_and_ragged_nodes_do_not_global_drop():
 first=datetime(2024,1,1);times=[first+timedelta(hours=h)for h in range(28*24)];a={t:np.array([h],dtype=float)for h,t in enumerate(times)};b={t:v for t,v in a.items()if t.hour!=5}
 s=spec(first,['A','B']);rows,ready=d._membership([a,b],[{},{}],s,'TRAIN');assert rows==[]
 s['layout']='RAGGED_NODE_ROWS';rows,ready=d._membership([a,b],[{},{}],s,'TRAIN')
 assert {r['node_id']for r in rows}=={'A'}and ready[0]['ready']and not ready[1]['ready']
 assert len(rows)>=40
 for row in rows:
  origin=d.base._stamp(row['origin_time']);assert max(map(d.base._stamp,row['feature_times']))==origin
  assert min(map(d.base._stamp,row['feature_times']))>=first
  assert max(map(d.base._stamp,row['target_times']))<d.base._stamp(s['window']['train_end'])
  assert max(map(d.base._stamp,row['seasonal_times']))<=origin
 val,_=d._membership([a],[{}],spec(first,['A']),'VALIDATION');assert len(val)>=12
 assert min(d.base._stamp(r['origin_time'])for r in val)>=first+timedelta(days=14)


def test_coverage_uses_completed_bin_start_not_hour_end():
 times=[datetime(2024,2,1)];rows=d._coverage(times,datetime(2024,1,1),datetime(2024,2,1),0)
 assert rows[0]['month']=='2024-01'and rows[0]['qualified_hours']==1


def test_test_rejected_before_source_decode(tmp_path,monkeypatch):
 did='fdata-'+'a'*24;folder=tmp_path/did;folder.mkdir();m=dict(binding=dict(producer=d.producer_binding()),splits={});d.write(folder/'manifest.json',m)
 with pytest.raises(d.ExpansionError,match='TEST_NOT_RELEASED'):d.load_split(did,'TEST',expected_manifest_sha256=d.sha(folder/'manifest.json'),output_root=tmp_path)


def test_budget_and_pickle_guards(tmp_path):
 with pytest.raises(d.ExpansionError,match='OBJECT_ARRAY'):d._npz(tmp_path/'bad.npz',v=np.asarray([{}],dtype=object))
 with pytest.raises(d.ExpansionError,match='NONFINITE'):d._npz(tmp_path/'bad.npz',v=np.array([float('nan')]))
 with pytest.raises(d.ExpansionError,match='PERIOD_OUTSIDE'):list(d._bounds(datetime(2026,7,1),datetime(2026,8,1)))


def test_training_cadence_excludes_validation_modal_change():
 a=dict(identity=dict(first='2024-01-01T00:00:00',last='2025-01-01T00:00:00'),clock_histograms={'T':[dict(seconds=60,count=3)]})
 b=dict(identity=dict(first='2025-01-01T00:00:00',last='2026-01-01T00:00:00'),clock_histograms={'T':[dict(seconds=300,count=999999)]})
 s=dict(window=dict(start='2024-01-01T00:00:00',train_end='2025-01-01T00:00:00'))
 assert d._policies([a,b],s,['T'])['T']['cadence_seconds']==60


def test_selector_requires_full_plan_closure_and_hash_bound_artifacts(tmp_path):
 folder=tmp_path/'dataset';folder.mkdir();d.write(folder/'manifest.json',{})
 m=dict(_folder=str(folder),case_id='fcase-'+'b'*24,binding=dict(case_spec_sha256='b'*64))
 artifact=tmp_path/'model.bin';artifact.write_bytes(b'model-fixture-not-trained')
 result=tmp_path/'result.json';r=dict(dataset_id='fdata-'+'a'*24,dataset_manifest_sha256=d.sha(folder/'manifest.json'),status='SUCCEEDED');d.write(result,r)
 stage=dict(candidate_ids=['c1']);plan=dict(enrolled_cases=[dict(case_id=m['case_id'],case_spec_sha256='b'*64,dataset_id=r['dataset_id'],dataset_manifest_sha256=r['dataset_manifest_sha256'])],stages=dict(CLASSICAL=stage,DEEP=dict(candidate_ids=['c2'])));pp=tmp_path/'plan.json';d.write(pp,plan)
 s=dict(**{k:v for k,v in r.items()if k!='status'},case_id=m['case_id'],selection_basis='VALIDATION_ONLY',all_candidates_closed=True,test_used=False,stage='CLASSICAL',expansion_plan_path=str(pp),expansion_plan_sha256=d.sha(pp),stage_plan_sha256=d.digest(stage),candidate_manifests=dict(c1=dict(path=str(result),sha256=d.sha(result),status='SUCCEEDED')),artifacts=dict(c1=[dict(path=str(artifact),sha256=d.sha(artifact))]))
 sp=tmp_path/'selector.json';d.write(sp,s);assert d._selector(r['dataset_id'],m,sp,d.sha(sp),tmp_path)['stage']=='CLASSICAL'
 artifact.write_bytes(b'tampered')
 with pytest.raises(d.ExpansionError,match='MODEL_ARTIFACT_CHANGED'):d._selector(r['dataset_id'],m,sp,d.sha(sp),tmp_path)


def test_mmap_random_rows_reuse_shared_hours_without_month_zip_or_aggregation(tmp_path,monkeypatch):
 first=datetime(2024,1,1);s=spec(first,['A','B','C'],'RAGGED_NODE_ROWS');s['target_type']='SCALAR'
 receipts=[];rows=[]
 for n,node in enumerate(s['nodes']):
  values={first+timedelta(hours=h):np.array([float(h+n*1000)])for h in range(28*24)}
  r=dict(node_id=node['node_id'],policies={},receipts=[]);r['qualified_view']=d._qualified_cache(values,dict(r,receipts=[dict(cache_id=str(n))]),s,tmp_path);receipts.append(r)
  members,_=d._membership([values],[{}],dict(s,nodes=[node]),'TRAIN');rows.extend(members)
 m=dict(spec=s,nodes=s['nodes'],_output_root=str(tmp_path));view=d.IndexedWindowView(rows,m,receipts)
 monkeypatch.setattr(d,'_node_hours',lambda *a,**k:pytest.fail('Monthly aggregation must not run on indexed batch access'))
 a=view[[1,len(rows)//3+2,len(rows)*2//3+3]];b=view[[1,len(rows)//3+2,len(rows)*2//3+3]]
 assert np.array_equal(a,b)and a.shape==(3,1,24,1)
 assert d._mapped_file.cache_info().hits>=6
 with pytest.raises(d.ExpansionError,match='WHOLE_ARRAY_COPY'):np.asarray(view)
 with pytest.raises(d.ExpansionError,match='BATCH_BOUND'):view[[0]*513]
 d._mapped_file.cache_clear()


def test_selector_real_stage_definition_hash_and_boolean_must_be_exact(tmp_path):
 folder=tmp_path/'dataset';folder.mkdir();d.write(folder/'manifest.json',{});did='fdata-'+'e'*24
 m=dict(_folder=str(folder),case_id='fcase-'+'b'*24,binding=dict(case_spec_sha256='b'*64));definition=dict(candidate_specs=[dict(candidate_id='c1',model_id='Persistence')]);stage=dict(definition=definition,stage_plan_sha256=d.digest(definition))
 artifact=tmp_path/'model.bin';artifact.write_bytes(b'synthetic fixture')
 result=tmp_path/'result.json';d.write(result,dict(dataset_id=did,dataset_manifest_sha256=d.sha(folder/'manifest.json'),status='SUCCEEDED'));plan=tmp_path/'plan.json';d.write(plan,dict(enrolled_cases=[dict(case_id=m['case_id'],case_spec_sha256='b'*64,dataset_id=did,dataset_manifest_sha256=d.sha(folder/'manifest.json'))],stages=dict(CLASSICAL=stage)))
 s=dict(dataset_id=did,dataset_manifest_sha256=d.sha(folder/'manifest.json'),case_id=m['case_id'],selection_basis='VALIDATION_ONLY',all_candidates_closed=True,test_used=False,stage='CLASSICAL',expansion_plan_path=str(plan),expansion_plan_sha256=d.sha(plan),stage_plan_sha256=d.digest(definition),candidate_manifests=dict(c1=dict(path=str(result),sha256=d.sha(result),status='SUCCEEDED')),artifacts=dict(c1=[dict(path=str(artifact),sha256=d.sha(artifact))]));sp=tmp_path/'selector.json';d.write(sp,s)
 assert d._selector(did,m,sp,d.sha(sp),tmp_path)['stage']=='CLASSICAL'
 s['all_candidates_closed']=1;d.write(sp,s)
 with pytest.raises(d.ExpansionError,match='SELECTOR_NOT_CLOSED'):d._selector(did,m,sp,d.sha(sp),tmp_path)


def test_deep_stage_reuses_identical_test_indices_after_new_bound_selector(tmp_path,monkeypatch):
 did='fdata-'+'d'*24;folder=tmp_path/did;folder.mkdir();m=dict(case_id='fcase-'+'a'*24,binding=dict(producer=d.producer_binding()))
 d.write(folder/'manifest.json',m);msha=d.sha(folder/'manifest.json');release=dict(expansion_plan_sha256='e'*64,case_id=m['case_id'],dataset_manifest_sha256=msha,split=dict(rows=4));d.write(folder/'test-release.json',release)
 before=(folder/'test-release.json').read_bytes();monkeypatch.setattr(d,'_selector',lambda *a,**k:dict(stage='DEEP',expansion_plan_sha256='e'*64));monkeypatch.setattr(d,'_split_rows',lambda *a,**k:([],[]));monkeypatch.setattr(d,'_prepare_nodes',lambda *a,**k:pytest.fail('Existing TEST must not be decoded or rebuilt for DEEP'))
 assert d.materialize_test(did,expected_manifest_sha256=msha,selector_path=tmp_path/'selector.json',selector_sha256='f'*64,output_root=tmp_path)==release
 assert(folder/'test-release.json').read_bytes()==before
 access=d.read(next((folder/'stage-access').glob('*.json')));assert access['prior_test_exposure_stages']==['CLASSICAL']and not access['test_used_for_selection']
