"""Publish whole-inventory metadata progress, never unverified model scores.

Default execution is read-only. --publish is an explicit documentation write;
Git, operational stores, source data and model artifacts are never modified.
"""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path
import copy,hashlib,json,re,secrets

from app.core.atomic_io import replace_with_retry
from app.services import fusion_expansion_catalog as catalog

NAME='50_FUSION_EXPANSION_PROGRESS.json'
VERSION='fusion-expansion-public-progress-1'
BENCHMARK_ROOT=Path('D:/AI_Observation/outputs/fusion-expansion-benchmarks-20261210')
EXPANSION_ID=re.compile(r'fexp-[0-9a-f]{24}')
SHA=re.compile(r'[0-9a-f]{64}')
STAGES=('CLASSICAL','DEEP')


class ProgressError(ValueError):pass


def _read(path):return json.loads(Path(path).read_bytes())
def _snapshot(path):
 binary=Path(path).read_bytes();return json.loads(binary),hashlib.sha256(binary).hexdigest()
def _sha(path):
 with Path(path).open('rb')as f:return hashlib.file_digest(f,'sha256').hexdigest()
def _digest(value):return hashlib.sha256(catalog.canonical(value)).hexdigest()
def _number(value):
 if type(value)is not int or value<0:raise ProgressError('NEGATIVE_OR_NONINTEGER_PROGRESS_COUNTER')
 return value


def _privacy(value):
 forbidden={'token','lab_token','authorization','password','secret','source_files','artifact_path','prediction','actual','weights','coefficients','raw_rows','source_binding','data_root','benchmark_root'}
 def check(v):
  if isinstance(v,dict):
   if forbidden&set(v):raise ProgressError('PRIVATE_OR_NUMERICAL_FIELD_IN_PUBLIC_PROGRESS')
   for x in v.values():check(x)
  elif isinstance(v,list):
   for x in v:check(x)
  elif isinstance(v,str):
   if re.search(r'(?<!\w)[A-Za-z]:[\\/]|/(?:Users|home|mnt|tmp|AI_Observation)/|Bearer\s+|sk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{12,}',v):raise ProgressError('PRIVATE_PATH_OR_CAPABILITY_IN_PUBLIC_PROGRESS')
 check(value)


def _queue(root,identifier,packet):
 if identifier is None:return None,{},{}
 if not EXPANSION_ID.fullmatch(identifier):raise ProgressError('INVALID_EXPANSION_ID')
 folder=catalog.safe(Path(root)/identifier,root);status_path=folder/'status.json';plan_path=folder/'preparation-plan.json'
 status,status_sha=_snapshot(status_path);plan,plan_sha=_snapshot(plan_path)
 if plan_sha!=status.get('preparation_plan_sha256'):raise ProgressError('RUNNER_PLAN_HASH_CHANGED')
 if plan['protocol']['catalog_sha256']!=packet['catalog_sha256']:raise ProgressError('RUNNER_CATALOG_MISMATCH')
 declared={c['case_id']:c['spec_sha256']for c in packet['cases']};frozen={c['case_id']:c['spec_sha256']for c in plan['catalog_cases']}
 if declared!=frozen:raise ProgressError('RUNNER_WHOLE_CASE_ENROLLMENT_CHANGED')
 rows=status['cases'];ids=[r['case_id']for r in rows]
 if len(ids)!=len(set(ids))or set(ids)!=set(declared):raise ProgressError('RUNNER_CASE_STATUS_MEMBERSHIP_CHANGED')
 states={r['case_id']:r for r in rows};counts={}
 for stage in STAGES:
  values=[r['stage_status'][stage]for r in rows]
  counts[stage]=dict(cases=len(values),case_status_counts=dict(Counter(v['status']for v in values)),
   successful_candidate_results=sum(_number(v.get('completed_candidates',0))for v in values),
   failed_candidate_results=sum(_number(v.get('failed_candidates',0))for v in values),
   blocked_candidate_results=sum(_number(v.get('blocked_candidates',0))for v in values),
   validation_selectors_frozen=sum(v.get('selection_frozen')is True for v in values),
   test_evaluated_cases=sum(v.get('test_evaluated')is True for v in values))
 queue=dict(expansion_id=identifier,status=status['status'],phase=status['phase'],updated_at=status.get('updated_at'),
  attempted_candidates=_number(status.get('attempted_candidates',0)),fit_calls_including_failed_attempts=_number(status.get('model_fits',0)),
  fit_calls_are_not_successful_models_or_independent_samples=True,stages=counts,
  test_access_policy='AFTER_ALL_AUTHORITATIVE_PREPARATION_TERMINAL_AND_CASE_STAGE_VALIDATION_SELECTOR',
  deep_stage_policy='AFTER_ALL_CLASSICAL_CASES_TERMINAL_WITH_PRIOR_TEST_EXPOSURE_DISCLOSED',
  numerical_results_status='NOT_PUBLISHED_BY_METADATA_PROGRESS_WRITER')
 evidence=dict(runner_preparation_plan_sha256=plan_sha,runner_status_observed_sha256=status_sha)
 return queue,states,evidence


def build_progress(*,data_root=None,benchmark_root=None,expansion_id=None,as_of=None):
 root=Path(data_root or catalog.ROOT);packet=catalog.public_catalog(root=root)
 case_by={r['case_id']:r for r in packet['cases']};index_path=root/'preparation-index.json';index,index_sha=_snapshot(index_path)if index_path.exists()else({},None)
 if any(k not in case_by and k!='_updated_at'for k in index):raise ProgressError('UNDECLARED_PREPARATION_CASE')
 prep={cid:index.get(cid,dict(status='WAITING_ACTUAL_PREPARATION'))for cid in case_by}
 for cid,row in prep.items():
  if row['status']=='READY_TRAIN_VALIDATION':
   did=row.get('dataset_id');msha=row.get('manifest_sha256')
   if not isinstance(did,str)or not re.fullmatch(r'fdata-[0-9a-f]{24}',did)or not isinstance(msha,str)or not SHA.fullmatch(msha):raise ProgressError('NUMERIC_READY_WITHOUT_MANIFEST_BINDING')
   path=catalog.safe(root/did/'manifest.json',root)
   if _sha(path)!=msha:raise ProgressError('READY_MANIFEST_HASH_CHANGED')
   manifest=_read(path)
   binding=manifest.get('binding',{})
   if manifest.get('dataset_id')!=did or manifest.get('case_id')!=cid or binding.get('case_spec_sha256')!=case_by[cid]['spec_sha256']:raise ProgressError('READY_MANIFEST_CASE_CHANGED')
   if binding.get('catalog_sha256')!=packet['catalog_sha256']or binding.get('inventory_sha256')!=packet['inventory_sha256']:raise ProgressError('READY_MANIFEST_CATALOG_OR_INVENTORY_CHANGED')
 queue,runner,evidence=_queue(Path(benchmark_root or BENCHMARK_ROOT),expansion_id,packet)
 items=[]
 for item in packet['items']:
  native=item['item_code'];channels=[r for r in packet['channels']if r['item']==native]
  case_ids=sorted({cid for row in channels for cid in row.get('case_ids',[])})
  case_counts=Counter(prep[cid]['status']for cid in case_ids)
  stage_counts={stage:dict(Counter(runner[cid]['stage_status'][stage]['status']for cid in case_ids if cid in runner))for stage in STAGES}
  items.append(dict(item_code=native,representation=item.get('representation'),v2_type=item.get('v2_type'),channel_count=len(channels),
   metadata_channel_status_counts=dict(Counter(r['eligibility_status']for r in channels)),metadata_declared_target_or_derived_dependency_cases=len(case_ids),
   actual_preparation_case_status_counts=dict(case_counts),stage_case_status_counts=stage_counts,
   metadata_reason_codes=sorted({reason for row in channels for reason in row.get('v2_reason_codes',[])}),
   actual_preparation_reason_codes=sorted({reason for cid in case_ids for reason in prep[cid].get('reason_codes',[])}),
   actual_preparation_required_actions=sorted({action for cid in case_ids for action in prep[cid].get('required_action',[])}),
   required_action=sorted({a for row in channels for a in row.get('required_action',[])})))
 counts=dict(Counter(r['status']for r in prep.values()));summary=packet['summary']
 evidence.update(catalog_sha256=packet['catalog_sha256'],inventory_sha256=packet['inventory_sha256'],
  public_catalog_file_sha256=_sha(root/'public-catalog.json')if(root/'public-catalog.json').exists()else None,
  preparation_index_observed_sha256=index_sha,publisher_source_sha256=_sha(__file__))
 result=dict(schema_version=VERSION,as_of=as_of or datetime.now(timezone.utc).isoformat(),expansion_id=expansion_id,
  inventory_scope=packet.get('inventory_scope','MANIFEST_RECONCILED_PARQUET_CATALOG'),
  additional_source_scopes=packet.get('additional_source_scopes',[]),
  global_denominator=dict(native_items=len(packet['items']),native_channels=len(packet['channels']),native_exact_station_codes=len({r['station']for r in packet['channels']}),
   registry_entities=packet['registry_station_count'],registry_native_code_union=len(packet['station_reconciliation']),metadata_cases=len(case_by),
   global_ragged_cases=summary['global_ragged_cases'],synchronous_cohort_cases=summary['sync_graph_cohorts'],
   legacy_target_only_prepared_inputs=len(packet['legacy_recovered']),legacy_inputs_are_not_v2_trained_models=True),
  preparation=dict(case_status_counts=counts,numeric_ready_train_validation=counts.get('READY_TRAIN_VALIDATION',0),
   numeric_readiness_basis='AUTHORITATIVE_PREPARATION_MANIFEST_NOT_INDEPENDENT_PER_CASE_REPLAY',
   actual_blocked_cases=counts.get('BLOCKED_ACTUAL_PREPARATION',0),resource_wait_cases=counts.get('RESOURCE_WAIT',0),
   numeric_preparation_completed_for_whole_catalog=all(r['status']in {'READY_TRAIN_VALIDATION','BLOCKED_ACTUAL_PREPARATION'}for r in prep.values()),
   metadata_items_with_declared_numeric_cases=sum(bool(i['metadata_declared_target_or_derived_dependency_cases'])for i in items),
   metadata_items_preserved_without_numeric_cases=sum(not i['metadata_declared_target_or_derived_dependency_cases']for i in items)),
  queue=queue,items=items,evidence=evidence,score_rows=[],score_publication='SEPARATE_INDEPENDENTLY_VERIFIED_NUMERICAL_PUBLISHER_REQUIRED',
  count_semantics=dict(item_case_counts='TARGET_OR_DERIVED_TARGET_DEPENDENCY;NOT_COVARIATE_ACHIEVEMENT',per_item_counts_are_not_additive=True,
   raw_source_rows_not_independent_forecast_origins=True,metadata_plan_is_not_numeric_preparation=True,numeric_ready_is_not_fit_or_operational_approval=True),
  limitations=['NATIVE_CODE_COUNTS_ARE_NOT_APPROVED_PHYSICAL_SITE_COUNTS','UNKNOWN_UNITS_QC_TIMEZONE_AND_SENSOR_CONTINUITY_ARE_NOT_APPROVED',
   'SHORT_DEVELOPMENT_PROTOCOLS_ARE_SEPARATE_FROM_PRIMARY_AND_TEN_YEAR_STUDIES','SHARED_RAW_SOURCE_READS_CAN_OVERLAP_OTHER_PROTOCOL_TEST_INTERVALS',
   'GLOBAL_RAGGED_POOL_IS_NOT_ALL_STATION_SYNCHRONOUS_GRAPH','LEGACY8_INPUT_RECOVERY_REQUIRES_NEW_TEST_BRIDGE_BEFORE_V2_TRAINING'],
  markers=dict(source='ACTUAL_METADATA_AND_PERSISTED_PROGRESS',development_only=True,production_approved=False,project_unseen_test_claimed=False))
 _privacy(result);return result


def _atomic(path,value,*,pretty=False):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);binary=(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode('utf8')if pretty else catalog.canonical(value)
 temp=path.with_name(path.name+'.'+secrets.token_hex(8)+'.tmp')
 with temp.open('xb')as f:f.write(binary)
 replace_with_retry(temp,path);return _sha(path)


def publish_progress(*,repo,expansion_id=None,data_root=None,benchmark_root=None,publish=False,expected_current_status_sha256=None,as_of=None):
 repo=Path(repo).absolute();docs=catalog.safe(repo/'docs',repo);status_path=catalog.safe(docs/'current_status.json',repo)
 old_bytes=status_path.read_bytes()if status_path.exists()else None;old_sha=hashlib.sha256(old_bytes).hexdigest()if old_bytes is not None else None
 if expected_current_status_sha256 is not None and old_sha!=expected_current_status_sha256:raise ProgressError('CURRENT_STATUS_STALE_EXPECTED_SHA')
 result=build_progress(data_root=data_root,benchmark_root=benchmark_root,expansion_id=expansion_id,as_of=as_of)
 digest=_digest(result);descriptor=dict(name=NAME,sha256=digest,schema_version=VERSION,catalog_sha256=result['evidence']['catalog_sha256'],
  expansion_id=expansion_id,as_of=result['as_of'],native_items=result['global_denominator']['native_items'],native_channels=result['global_denominator']['native_channels'],
  metadata_cases=result['global_denominator']['metadata_cases'],numeric_ready_train_validation=result['preparation']['numeric_ready_train_validation'],
  numerical_scores_published=False,development_only=True)
 if not publish:return dict(published=False,descriptor=descriptor,progress=result)
 current=json.loads(old_bytes)if old_bytes is not None else{};updated=copy.deepcopy(current);updated['fusion_expansion_progress']=descriptor
 if (status_path.read_bytes()if status_path.exists()else None)!=old_bytes:raise ProgressError('CURRENT_STATUS_CHANGED_DURING_PUBLICATION')
 _atomic(docs/NAME,result)
 if (status_path.read_bytes()if status_path.exists()else None)!=old_bytes:raise ProgressError('CURRENT_STATUS_CHANGED_DURING_PUBLICATION')
 _atomic(status_path,updated,pretty=True)
 if any(updated.get(k)!=v for k,v in current.items()if k!='fusion_expansion_progress'):raise ProgressError('UNRELATED_CURRENT_STATUS_CHANGED')
 return dict(published=True,descriptor=descriptor,progress=result)


def main(argv=None):
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--repo',type=Path,required=True);parser.add_argument('--expansion-id');parser.add_argument('--data-root',type=Path);parser.add_argument('--benchmark-root',type=Path);parser.add_argument('--publish',action='store_true');parser.add_argument('--expected-current-status-sha256')
 args=parser.parse_args(argv);r=publish_progress(repo=args.repo,expansion_id=args.expansion_id,data_root=args.data_root,benchmark_root=args.benchmark_root,publish=args.publish,expected_current_status_sha256=args.expected_current_status_sha256)
 print(catalog.canonical(dict(published=r['published'],descriptor=r['descriptor'])).decode());return 0


if __name__=='__main__':raise SystemExit(main())
