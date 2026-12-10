"""Publication boundaries use synthetic metadata, not synthetic skill claims."""
from copy import deepcopy
from pathlib import Path
import json
import pytest
from app.scripts import publish_fusion_expansion_progress as p


@pytest.fixture
def setup(tmp_path,monkeypatch):
 data=tmp_path/'data';data.mkdir();bench=tmp_path/'bench';bench.mkdir();repo=tmp_path/'repo';(repo/'docs').mkdir(parents=True)
 cid='fcase-'+'a'*24;other='fcase-'+'b'*24;eid='fexp-'+'c'*24;did='fdata-'+'d'*24
 packet=dict(items=[dict(item_code='WATER_TEMP',representation='SCALAR',v2_type='SCALAR'),dict(item_code='GNSS_X',representation='COORDINATE_COMPONENT',v2_type='AUXILIARY')],channels=[dict(choice_id='1',item='WATER_TEMP',station='TW_1',eligibility_status='SUPPORTED_NUMERIC_DEVELOPMENT',v2_reason_codes=[],required_action=['PREPARE'],case_ids=[cid,other]),dict(choice_id='2',item='GNSS_X',station='TW_2',eligibility_status='NOT_APPLICABLE',v2_reason_codes=['GEODESY_CONTRACT_REQUIRED'],required_action=['USE_GEODESY_TASK'],case_ids=[])],cases=[dict(case_id=cid,spec_sha256='a'*64),dict(case_id=other,spec_sha256='b'*64)],catalog_sha256='c'*64,inventory_sha256='e'*64,registry_station_count=3,station_reconciliation=[{}, {}, {}, {}],legacy_recovered=[{}],summary=dict(global_ragged_cases=1,sync_graph_cohorts=0))
 monkeypatch.setattr(p.catalog,'public_catalog',lambda **kwargs:deepcopy(packet))
 manifest=dict(dataset_id=did,case_id=cid,binding=dict(case_spec_sha256='a'*64,catalog_sha256=packet['catalog_sha256'],inventory_sha256=packet['inventory_sha256']));(data/did).mkdir();p.catalog.write(data/did/'manifest.json',manifest)
 msha=p._sha(data/did/'manifest.json');p.catalog.write(data/'preparation-index.json',{cid:dict(status='READY_TRAIN_VALIDATION',dataset_id=did,manifest_sha256=msha),other:dict(status='RESOURCE_WAIT',reason_codes=['RESOURCE_WAIT_DISK']), '_updated_at':'NOW'})
 p.catalog.write(repo/'docs'/'current_status.json',dict(existing={'nested':[1,2]},source='preserved',fusion_old={'status':'RUNNING'}))
 folder=bench/eid;folder.mkdir();plan=dict(protocol=dict(catalog_sha256=packet['catalog_sha256']),catalog_cases=packet['cases']);p.catalog.write(folder/'preparation-plan.json',plan)
 stages={s:dict(status='VALIDATION_CLOSED_WAITING_SOURCE_PREPARATION',completed_candidates=3,failed_candidates=1,blocked_candidates=2,selection_frozen=True,test_evaluated=False)for s in p.STAGES}
 state=dict(status='RUNNING',phase='CLASSICAL_BREADTH',preparation_plan_sha256=p._sha(folder/'preparation-plan.json'),cases=[dict(case_id=cid,stage_status=deepcopy(stages)),dict(case_id=other,stage_status={s:dict(status='WAITING_PREPARATION')for s in p.STAGES})],attempted_candidates=6,model_fits=4)
 p.catalog.write(folder/'status.json',state)
 return dict(data=data,bench=bench,repo=repo,cid=cid,other=other,eid=eid,did=did,packet=packet,folder=folder)


def build(s,**kwargs):return p.build_progress(data_root=s['data'],benchmark_root=s['bench'],expansion_id=s['eid'],as_of='FIXED',**kwargs)


def test_all_item_denominators_blocked_and_resource_wait_not_training(setup):
 r=build(setup);assert r['global_denominator']['native_items']==2 and r['global_denominator']['native_channels']==2
 assert r['preparation']['numeric_ready_train_validation']==1 and r['preparation']['resource_wait_cases']==1
 assert not r['preparation']['numeric_preparation_completed_for_whole_catalog']
 assert r['preparation']['metadata_items_preserved_without_numeric_cases']==1
 assert r['items'][1]['metadata_reason_codes']==['GEODESY_CONTRACT_REQUIRED']
 assert r['queue']['fit_calls_including_failed_attempts']==4
 assert r['queue']['stages']['CLASSICAL']['successful_candidate_results']==3
 assert r['score_rows']==[]and all('mae'not in x for x in r['items'])
 p._privacy(r)


def test_dry_run_never_mutates_docs_or_current_status(setup):
 path=setup['repo']/'docs'/'current_status.json';before=path.read_bytes()
 r=p.publish_progress(repo=setup['repo'],data_root=setup['data'],benchmark_root=setup['bench'],expansion_id=setup['eid'])
 assert not r['published']and path.read_bytes()==before and not(setup['repo']/'docs'/p.NAME).exists()


def test_explicit_publication_preserves_unrelated_current_status_and_hash(setup):
 path=setup['repo']/'docs'/'current_status.json';before=p._read(path)
 r=p.publish_progress(repo=setup['repo'],data_root=setup['data'],benchmark_root=setup['bench'],expansion_id=setup['eid'],publish=True,expected_current_status_sha256=p._sha(path))
 after=p._read(path)
 assert {k:after[k]for k in before}==before
 assert b'\n  "existing": {'in path.read_bytes()and path.read_bytes().endswith(b'\n')
 assert after['fusion_expansion_progress']['sha256']==p._sha(setup['repo']/'docs'/p.NAME)==r['descriptor']['sha256']
 assert b'\r\n'not in(setup['repo']/'docs'/p.NAME).read_bytes()


def test_stale_status_cas_blocks_before_any_write(setup):
 with pytest.raises(p.ProgressError,match='STALE_EXPECTED'):p.publish_progress(repo=setup['repo'],data_root=setup['data'],publish=True,expected_current_status_sha256='0'*64)
 assert not(setup['repo']/'docs'/p.NAME).exists()


def test_ready_manifest_tampering_and_unlisted_case_block_publication(setup):
 (setup['data']/setup['did']/'manifest.json').write_text('{}')
 with pytest.raises(p.ProgressError,match='MANIFEST_HASH'):build(setup)


def test_runner_catalog_or_membership_tampering_is_rejected(setup):
 path=setup['folder']/'status.json';s=p._read(path);s['cases'].pop();p.catalog.write(path,s)
 with pytest.raises(p.ProgressError,match='STATUS_MEMBERSHIP'):build(setup)


def test_runner_plan_hash_and_bad_counters_block(setup):
 path=setup['folder']/'status.json';s=p._read(path);s['model_fits']=True;p.catalog.write(path,s)
 with pytest.raises(p.ProgressError,match='NONINTEGER'):build(setup)
 s['preparation_plan_sha256']='0'*64;p.catalog.write(path,s)
 with pytest.raises(p.ProgressError,match='PLAN_HASH'):build(setup)


@pytest.mark.parametrize('value',[{'token':'abc'},{'x':'D:/AI_Observation/source/private.parquet'},{'prediction':[1,2]},{'x':'Bearer secretcap'},{'source_files':[]}])
def test_privacy_guards(value):
 with pytest.raises(p.ProgressError):p._privacy(value)


def test_preparation_observed_hash_binds_read_snapshot_not_later_file(setup,monkeypatch):
 path=setup['data']/'preparation-index.json';old_hash=p._sha(path);original=p._queue
 def change(*a,**k):
  index=p._read(path);index['_updated_at']='LATER';p.catalog.write(path,index);return original(*a,**k)
 monkeypatch.setattr(p,'_queue',change);r=build(setup)
 assert r['evidence']['preparation_index_observed_sha256']==old_hash!=p._sha(path)


def test_no_runner_is_unknown_queue_not_zero_accuracy(setup):
 r=p.build_progress(data_root=setup['data']);assert r['queue']is None and r['score_rows']==[]
