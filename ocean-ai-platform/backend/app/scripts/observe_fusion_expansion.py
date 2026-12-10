"""One opt-in Git writer for verified expansion and optional scalar progress.

Never fits, opens a TEST gate, changes workers, or exports raw observations.
Run only after manual code publication and an explicit private handoff receipt.
"""
from __future__ import annotations
import argparse,csv,hashlib,json,math,os,re,time
from pathlib import Path
import psutil
from app.core import publication_io
from app.scripts import observe_observation_campaign as legacy
from app.scripts import publish_fusion_expansion_progress as progress

VERSION='fusion-expansion-unified-observer-1'
ROOT=Path('D:/AI_Observation/outputs/fusion-expansion-benchmarks-20261210')
FILES={'docs/50_FUSION_EXPANSION_PROGRESS.json','docs/50_FUSION_EXPANSION_REPLAY.json',
 'docs/50_FUSION_EXPANSION_VALIDATION_METRICS.csv','docs/50_FUSION_EXPANSION_TEST_METRICS.csv','docs/current_status.json'}
PART=re.compile(r'50_FUSION_EXPANSION_(VALIDATION|TEST)_METRICS(?:_([0-9]{4}))?\.csv')
Error=legacy.ObserverError
read=legacy.read
save=legacy.save
sha=legacy.digest
HASH=re.compile(r'[0-9a-f]{64}')
FORBIDDEN={'actual','prediction','predictions','obs_value','value_raw','token','password','weights','coefficients','state_dict','model_state','x_train','y_train','source_rows'}


def _sensitive(value):
 legacy._sensitive(value)
 if isinstance(value,dict):
  if FORBIDDEN&{str(k).lower()for k in value}:raise Error('RAW_MODEL_OR_OBSERVATION_VALUES_IN_PUBLICATION')
  for v in value.values():_sensitive(v)
 elif isinstance(value,list):
  for v in value:_sensitive(v)


def _file(repo,name):
 path=Path(repo)/name
 if path.is_symlink()or getattr(path,'is_junction',lambda:False)()or not path.is_file()or path.resolve().parent!=(Path(repo)/'docs').resolve():raise Error('PUBLICATION_PATH_OR_REPARSE_INVALID')
 if path.stat().st_size>90_000_000:raise Error('PUBLICATION_FILE_EXCEEDS_NINETY_MB')
 return path


def allowed_files(repo,include_legacy=False):
 result=set(FILES);summary=read(_file(repo,'docs/50_FUSION_EXPANSION_REPLAY.json'));parts=summary.get('artifacts')
 if not isinstance(parts,list):raise Error('EXPANSION_CSV_MANIFEST_MISSING')
 seen=set();total=0
 for split in ('VALIDATION','TEST'):
  selected=[r for r in parts if r.get('split')==split]
  if not selected:raise Error('EXPANSION_CSV_SPLIT_MANIFEST_MISSING')
  base='50_FUSION_EXPANSION_'+split+'_METRICS.csv';result.discard('docs/'+base)
  for i,part in enumerate(selected,1):
   if set(part)!={'file','split','rows','bytes','sha256'}:raise Error('EXPANSION_CSV_MANIFEST_SCHEMA')
   expected=base if len(selected)==1 else base.removesuffix('.csv')+f'_{i:04}.csv'
   if part['file']!=expected or expected in seen or not PART.fullmatch(expected):raise Error('EXPANSION_CSV_MANIFEST_NAME')
   if type(part['rows'])is not int or not 0<=part['rows']<=10000 or len(selected)>1 and part['rows']==0 or not HASH.fullmatch(str(part['sha256'])):raise Error('EXPANSION_CSV_MANIFEST_BINDING')
   seen.add(expected);path=_file(repo,'docs/'+expected)
   if path.stat().st_size!=part['bytes']or sha(path)!=part['sha256']:raise Error('EXPANSION_CSV_FILE_CHANGED')
   with path.open(encoding='utf8',newline='')as stream:
    reader=csv.DictReader(stream);count=0
    if set(reader.fieldnames or [])&FORBIDDEN:raise Error('RAW_VALUES_IN_PUBLICATION')
    for row in reader:
     if row.get('split')!=split:raise Error('EXPANSION_CSV_WRONG_SPLIT')
     _sensitive(row);count+=1
   if count!=part['rows']:raise Error('EXPANSION_CSV_ROW_COUNT_CHANGED')
   total+=count;result.add('docs/'+expected)
 if len(parts)!=len(seen)or summary.get('metric_rows')!=total:raise Error('EXPANSION_CSV_TOTAL_CHANGED')
 if summary.get('status')!='PASS' or summary.get('test_opened')is not False:raise Error('INDEPENDENT_REPLAY_REQUIRED_WITHOUT_TEST_OPEN')
 pub=read(_file(repo,'docs/50_FUSION_EXPANSION_PROGRESS.json'));status=read(_file(repo,'docs/current_status.json'));descriptor=status.get('fusion_expansion_progress',{})
 if descriptor.get('sha256')!=sha(Path(repo)/'docs/50_FUSION_EXPANSION_PROGRESS.json')or descriptor.get('catalog_sha256')!=pub['evidence']['catalog_sha256']:raise Error('CURRENT_PROGRESS_DESCRIPTOR_CHANGED')
 if summary.get('expansion_id')!=pub.get('expansion_id'):raise Error('PUBLIC_EXPANSION_ID_MISMATCH')
 if include_legacy:result|=legacy.allowed_files(repo)
 return result


def public_bytes(repo,paths,include_legacy=False):
 allowed=allowed_files(repo,include_legacy);out={}
 for name in paths:
  if name not in allowed:raise Error('PUBLICATION_PATH_NOT_ALLOWED')
  path=_file(repo,name);binary=publication_io.read_bytes(path)
  if name.endswith('.json'):
   value=json.loads(binary)
   if name=='docs/current_status.json':
    for k in ('fusion_expansion_progress','all_observation_model_search'):
     if k in value:_sensitive(value[k])
   else:_sensitive(value)
  else:
   with path.open(encoding='utf-8-sig',newline='')as stream:
    reader=csv.DictReader(stream)
    if set(reader.fieldnames or[])&FORBIDDEN:raise Error('RAW_VALUES_IN_PUBLICATION')
    for row in reader:_sensitive(row)
  out[name]=binary
 return out


def _normalized(value):
 """Timestamps/opaque observations never justify a documentation commit."""
 if isinstance(value,dict):
  return {k:_normalized(v)for k,v in value.items()if k not in {'as_of','created_at','updated_at','generated_at','last_publication_at','sha256'}and not k.endswith('_sha256')}
 if isinstance(value,list):return [_normalized(v)for v in value]
 return value


def semantic_public(repo,include_legacy=False):
 result={}
 for name in sorted(allowed_files(repo,include_legacy)):
  path=_file(repo,name)
  result[name]=progress._digest(_normalized(read(path)))if name.endswith('.json')else sha(path)
 return progress._digest(result)


class GitPublication(legacy.GitPublication):
 def __init__(self,repo,include_legacy=False):super().__init__(repo);self.include_legacy=include_legacy
 def current_status_delta(self):
  old=json.loads(self.call(['show','HEAD:docs/current_status.json']));current=read(self.repo/'docs/current_status.json');keys={'fusion_expansion_progress'}
  if self.include_legacy:keys.add('all_observation_model_search')
  if {k:v for k,v in old.items()if k not in keys}!={k:v for k,v in current.items()if k not in keys}:raise Error('CURRENT_STATUS_UNRELATED_DELTA')
  for key in keys:
   if key in current:legacy._sensitive(current[key])
 def commit_push(self,identifier,count):
  self.guard(push=True);changes=self.changes()
  if not changes:return None
  allowed=allowed_files(self.repo,self.include_legacy)
  if set(changes)-allowed:raise Error('GIT_FOREIGN_CHANGES_REVIEW_REQUIRED')
  if any(v not in {' M','??'}for v in changes.values()):raise Error('GIT_STAGED_OR_NONMODIFICATION_REVIEW_REQUIRED')
  new=[k for k,v in changes.items()if v=='??']
  if any(k in FILES or k in legacy.FILES for k in new):raise Error('FIXED_PUBLICATION_NOT_TRACKED_IN_BASELINE')
  self.current_status_delta();content=public_bytes(self.repo,changes,self.include_legacy);paths=sorted(changes)
  expected={k:self.call(['hash-object','--stdin','--path='+k],binary=v).strip()for k,v in content.items()}
  self.guard(push=True)
  if any((self.repo/k).read_bytes()!=v for k,v in content.items()):raise Error('GENERATED_PUBLICATION_CHANGED')
  if new:self.call(['add','--',*sorted(new)])
  parent=self.expected_head;self.call(['commit','--only','-m',f'docs: verified whole-inventory progress {identifier} ({count} model splits)','--',*paths]);head=self.head();self.expected_head=head
  if self.call(['rev-list','--parents','-n','1','HEAD']).strip().split()!=[head,parent]:raise Error('GIT_COMMIT_PARENT_CHANGED')
  changed=set(filter(None,self.call(['diff-tree','--no-commit-id','--name-only','-z','-r','HEAD']).split('\0')))
  if changed!=set(paths):raise Error('GIT_COMMIT_PATHS_CHANGED')
  for name,blob in expected.items():
   if self.call(['rev-parse','HEAD:'+name]).strip()!=blob:raise Error('GIT_COMMIT_CONTENT_CHANGED')
  self.clean()
  if self.remote()!=parent:raise Error('GIT_REMOTE_CHANGED_BEFORE_PUSH')
  self.call(['-c','credential.username=juno6379-hue','-c','http.version=HTTP/1.1','push','--porcelain',legacy.REMOTE,'HEAD:main'])
  self.remote_head=self.remote()
  if self.remote_head!=head:raise Error('GIT_REMOTE_SHA_VERIFICATION_FAILED')
  return head


def source_hashes():
 here=Path(__file__);scripts=here.parent
 names=[here,scripts/'publish_fusion_expansion_progress.py',scripts/'verify_fusion_expansion.py',Path(legacy.__file__)]
 names+=[scripts/n for n in ('verify_observation_model_reports.py','publish_observation_model_reports.py')]
 return {p.name:sha(p)for p in names}


def snapshot(options):
 root=Path(options.root);folder=root/options.expansion_id;state=read(folder/'status.json');plan_path=folder/'preparation-plan.json';plan=read(plan_path)
 if sha(plan_path)!=state.get('preparation_plan_sha256'):raise Error('EXPANSION_PLAN_CHANGED')
 if Path(plan['data_root']).resolve()!=Path(options.data_root).resolve():raise Error('EXPANSION_DATA_ROOT_CHANGED')
 index=read(Path(options.data_root)/'preparation-index.json')if(Path(options.data_root)/'preparation-index.json').exists()else{}
 immutable={};campaigns={};expected_rows=0
 for row in state['cases']:
  ready=index.get(row['case_id'],{})
  if ready.get('status')=='READY_TRAIN_VALIDATION':immutable['data:'+row['case_id']]=ready['manifest_sha256']
  for stage in ('CLASSICAL','DEEP'):
   info=row['stage_status'][stage]
   if not info.get('campaign_available'):continue
   cid=row['campaign_ids'][stage];directory=root/cid;status=read(directory/'status.json')
   values={k:status.get(k)for k in ('status','completed_candidates','failed_candidates','blocked_candidates','fit_calls','selection_frozen','test_evaluated','report_sha256','validation_snapshot_sha256')}
   campaigns[cid]=values
   if status.get('test_evaluated'):
    if not HASH.fullmatch(str(status.get('report_sha256'))):raise Error('TEST_COMPLETION_WITHOUT_REPORT_HASH')
    immutable['report:'+cid]=status['report_sha256']
   successful=[m for m in status.get('models',[])if m.get('status')=='SUCCEEDED']
   for m in successful:immutable['model:'+cid+':'+m['model_id']]=sha(directory/'models'/m['model_id']/'result.json')
   expected_rows+=len(successful)*max(1,row.get('actual_node_count',row['node_count']))*3*(2 if status.get('test_evaluated')else 1)
 legacy_state=None;legacy_folder=None
 if options.legacy_campaign_id:
  legacy_folder,legacy_state=legacy.campaign_snapshot(options.legacy_campaign_id)
  legacy.check_worker(options.legacy_campaign_id,options.legacy_worker_pid,options.legacy_worker_create_time,legacy_state)
  immutable.update({'legacy:'+k:v for k,v in legacy.completed_reports(legacy_state).items()})
 signature=progress._digest(dict(preparation={k:{x:v.get(x)for x in ('status','dataset_id','manifest_sha256','reason_codes','split_counts')}for k,v in index.items()if isinstance(v,dict)},campaigns=campaigns,immutable=immutable))
 return dict(state=state,plan_sha256=state['preparation_plan_sha256'],environment_sha256=progress._digest(plan['environment']),signature=signature,immutable=immutable,expected_metric_rows=expected_rows,legacy_state=legacy_state,
  final=state['status']=='COMPLETED_ELIGIBLE_GRID_WITH_EXPLICIT_BLOCKS'and(not legacy_state or legacy_state.get('phase')=='COMPLETE'and legacy_state.get('status')in {'SUCCEEDED','PARTIAL'}))


def _handoff(options):
 if not options.handoff_receipt or not options.handoff_sha256:raise Error('EXPLICIT_PRIVATE_HANDOFF_REQUIRED')
 path=Path(options.handoff_receipt)
 if path.resolve().is_relative_to(Path(options.repo).resolve()):raise Error('HANDOFF_MUST_REMAIN_PRIVATE')
 if sha(path)!=options.handoff_sha256:raise Error('HANDOFF_HASH_CHANGED')
 value=read(path)
 if value.get('schema_version')!='fusion-expansion-observer-handoff-1'or value.get('expansion_id')!=options.expansion_id or value.get('expected_head')!=options.expected_head or value.get('authorized')is not True:raise Error('HANDOFF_SCOPE_CHANGED')
 if value.get('legacy_campaign_id')!=options.legacy_campaign_id:raise Error('HANDOFF_LEGACY_SCOPE_CHANGED')
 old=value.get('previous_observer')
 if old:
  backup=Path(old.get('backup_path',''))
  if backup.resolve().is_relative_to(Path(options.repo).resolve())or not backup.is_file()or sha(backup)!=old.get('backup_sha256')or old.get('backup_sha256')!=old.get('original_state_sha256'):raise Error('PREVIOUS_OBSERVER_HISTORY_NOT_PRESERVED')
  status,_=legacy._alive(old['pid'],old['create_time'])
  if status=='RUNNING':raise Error('PREVIOUS_GIT_OBSERVER_STILL_RUNNING')
 return value


def publish_cycle(options):
 from app.scripts import verify_fusion_expansion as verifier
 proof=verifier.verify_expansion(options.expansion_id,root=options.root)
 if proof.get('status')!='PASS'or proof.get('test_opened')is not False:raise Error('INDEPENDENT_EXPANSION_VERIFICATION_FAILED')
 scalar=None
 if options.legacy_campaign_id:
  scalar=legacy.verify(options.legacy_campaign_id)
  if scalar.get('status')!='PASS'or scalar.get('failed_jobs'):raise Error('INDEPENDENT_LEGACY_VERIFICATION_FAILED')
 bindings={}
 if not options.dry_run:
  summary=verifier.publish(options.repo,proof)
  bindings.update({'docs/'+a['file']:a['sha256']for a in summary['artifacts']})
  bindings['docs/50_FUSION_EXPANSION_REPLAY.json']=hashlib.sha256((json.dumps(summary,ensure_ascii=False,indent=2)+'\n').encode('utf8')).hexdigest()
  if options.legacy_campaign_id:
   status_path=Path(options.repo)/'docs/current_status.json';old_status=read(status_path)
   legacy.publish(options.repo,options.legacy_campaign_id)
   updated=read(status_path)
   # The legacy writer predates docs50. Its global timestamp/scope must not
   # replace the current project's metadata while updating its own summary.
   for key in ('as_of','scope'):
    if key in old_status:updated[key]=old_status[key]
    else:updated.pop(key,None)
   progress._atomic(status_path,updated,pretty=True)
  outcome=progress.publish_progress(repo=options.repo,expansion_id=options.expansion_id,data_root=options.data_root,benchmark_root=options.root,publish=True)
  bindings['docs/50_FUSION_EXPANSION_PROGRESS.json']=outcome['descriptor']['sha256']
 return dict(verified_model_split_evaluations=proof['verified_model_split_evaluations'],pending_campaigns=proof['pending_campaigns'],pending_legacy_jobs=scalar.get('pending_completed_jobs',0)if scalar else 0,metric_rows=len(proof['metric_rows']),legacy_verified=scalar is not None,expected_public_hashes=bindings)


def observe(options,*,reader=snapshot,publisher=publish_cycle,git_factory=GitPublication,sleeper=time.sleep,source_reader=source_hashes,max_cycles=None,handoff_checker=_handoff):
 if not options.push and not options.dry_run and not options.once:raise Error('NO_PUSH_CONTINUOUS_REQUIRES_READONLY_DRY_RUN')
 directory=Path(options.root)/options.expansion_id/'unified-observer'
 if directory.resolve().is_relative_to(Path(options.repo).resolve()):raise Error('OBSERVER_STATE_MUST_REMAIN_PRIVATE')
 directory.mkdir(parents=True,exist_ok=True);path=directory/('dry-run-'+str(time.time_ns())+'.json'if options.dry_run else'state.json')
 handoff_checker(options);git=git_factory(options.repo,include_legacy=bool(options.legacy_campaign_id))
 state=read(path)if path.exists()else dict(schema_version=VERSION,expansion_id=options.expansion_id,baseline_source_hashes=source_reader(),baseline_head=options.expected_head,immutable_bindings={},last_signature=None,created_at=legacy.now())
 if state['expansion_id']!=options.expansion_id or state['baseline_head']!=options.expected_head:raise Error('OBSERVER_BASELINE_CHANGED')
 with legacy.observer_lock(directory):
  try:
   git.start(push=options.push,expected_head=state.get('expected_head',options.expected_head),branch=state.get('branch'))
   state.update(expected_head=git.expected_head,branch=git.branch);cycles=0
   while True:
    if(directory/'stop.json').exists():state['status']='STOPPED_BY_EXPLICIT_CONTROL';save(path,state);return state
    if source_reader()!=state['baseline_source_hashes']:raise Error('OBSERVER_SOURCE_BASELINE_CHANGED')
    git.guard(clean=True,push=options.push);current=reader(options)
    if state.get('plan_sha256',current['plan_sha256'])!=current['plan_sha256']or state.get('environment_sha256',current['environment_sha256'])!=current['environment_sha256']:raise Error('EXPANSION_FROZEN_SCOPE_CHANGED')
    if any(current['immutable'].get(k)!=v for k,v in state['immutable_bindings'].items()):raise Error('PUBLISHED_OR_VERIFIED_HISTORY_CHANGED')
    state.update(plan_sha256=current['plan_sha256'],environment_sha256=current['environment_sha256'],status='OBSERVING',updated_at=legacy.now())
    if current['signature']!=state['last_signature']or current['final']or state.get('last_result',{}).get('pending_legacy_jobs',0)>0:
     # Conservative memory boundary before the checker collects public rows.
     required=max(768*1024**2,current['expected_metric_rows']*2048)
     if psutil.virtual_memory().available<required:
      state.update(status='WAITING_AVAILABLE_MEMORY_FOR_INDEPENDENT_REPLAY',required_available_memory_bytes=required,updated_at=legacy.now())
      save(path,state);cycles+=1
      if options.once or max_cycles is not None and cycles>=max_cycles:return state
      sleeper(options.interval_seconds);continue
     allowed=allowed_files(options.repo,bool(options.legacy_campaign_id));before_semantic=semantic_public(options.repo,bool(options.legacy_campaign_id))
     originals={name:publication_io.read_bytes(Path(options.repo)/name)for name in allowed if name.endswith('.json')}
     try:result=publisher(options)
     except Exception as error:
      if getattr(error,'code',None)!='VERIFIER_LEASE_BUSY':raise
      state.update(status='WAITING_FOR_INDEPENDENT_VERIFIER_LEASE',updated_at=legacy.now());save(path,state);cycles+=1
      if options.once or max_cycles is not None and cycles>=max_cycles:return state
      sleeper(options.interval_seconds);continue
     latest=reader(options)
     if any(latest['immutable'].get(k)!=v for k,v in current['immutable'].items()):raise Error('FROZEN_HISTORY_CHANGED_DURING_VERIFICATION')
     if not options.dry_run:
      for name,expected in result.get('expected_public_hashes',{}).items():
       if sha(_file(options.repo,name))!=expected:raise Error('INDEPENDENT_PUBLICATION_BYTES_CHANGED')
      git.current_status_delta();public_bytes(options.repo,allowed_files(options.repo,bool(options.legacy_campaign_id)),bool(options.legacy_campaign_id))
      after_semantic=semantic_public(options.repo,bool(options.legacy_campaign_id))
      if before_semantic==after_semantic:
       for name,binary in originals.items():
        target=Path(options.repo)/name
        if target.read_bytes()!=binary:
         temp=target.with_name(target.name+'.observer-restore.tmp');temp.write_bytes(binary);legacy.replace_with_retry(temp,target)
       git.guard(clean=True,push=options.push);state['status']='NO_SEMANTIC_PUBLICATION_CHANGE'
      else:
       commit=git.commit_push(options.expansion_id,result['verified_model_split_evaluations'])if options.push else None
       state.update(status='PUBLISHED_AND_PUSHED',last_commit=commit,remote_verified_head=git.remote_head)
     else:state['status']='DRY_RUN_NO_REPOSITORY_OR_GIT_WRITES'
     state.update(immutable_bindings=current['immutable'],last_signature=current['signature'],expected_head=git.expected_head,last_result=result)
    save(path,state);cycles+=1
    if current['final']and state.get('last_result',{}).get('pending_campaigns',1)==0 and state.get('last_result',{}).get('pending_legacy_jobs',0)==0:state['status']='COMPLETE_FINAL_VERIFIED_PUBLICATION';save(path,state);return state
    if options.once or max_cycles is not None and cycles>=max_cycles:return state
    sleeper(options.interval_seconds)
  except Exception as error:
   state.update(status='BLOCKED_OBSERVER_WORKERS_UNCHANGED',error_code=getattr(error,'code','OBSERVER_'+type(error).__name__.upper()),expected_head=git.expected_head,updated_at=legacy.now(),model_workers_modified=False)
   save(path,state)
   if isinstance(error,Error):raise
   raise Error(state['error_code'])from None


def main(argv=None):
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--repo',type=Path,required=True);parser.add_argument('--expansion-id',required=True);parser.add_argument('--root',type=Path,default=ROOT);parser.add_argument('--data-root',type=Path,default=progress.catalog.ROOT);parser.add_argument('--expected-head',required=True);parser.add_argument('--handoff-receipt',type=Path,required=True);parser.add_argument('--handoff-sha256',required=True);parser.add_argument('--legacy-campaign-id');parser.add_argument('--legacy-worker-pid',type=int);parser.add_argument('--legacy-worker-create-time',type=float);parser.add_argument('--interval-seconds',type=float,default=300);parser.add_argument('--push',action='store_true');parser.add_argument('--dry-run',action='store_true');parser.add_argument('--once',action='store_true');options=parser.parse_args(argv)
 if not progress.EXPANSION_ID.fullmatch(options.expansion_id)or not re.fullmatch(r'[0-9a-f]{40}',options.expected_head)or not HASH.fullmatch(options.handoff_sha256)or not math.isfinite(options.interval_seconds)or not 1<=options.interval_seconds<=3600 or options.push==options.dry_run or options.dry_run and not options.once:parser.error('Explicit push or one-shot dry-run and valid immutable identity are required')
 if bool(options.legacy_campaign_id)!=bool(options.legacy_worker_pid and options.legacy_worker_create_time):parser.error('Legacy campaign requires PID and process birth')
 if options.legacy_campaign_id and(not re.fullmatch(r'abench-[0-9a-f]{24}',options.legacy_campaign_id)or options.legacy_worker_pid<=0 or not math.isfinite(options.legacy_worker_create_time)or options.legacy_worker_create_time<=0):parser.error('Invalid legacy worker identity')
 for name in ('OMP_NUM_THREADS','MKL_NUM_THREADS','OPENBLAS_NUM_THREADS','NUMEXPR_NUM_THREADS'):os.environ[name]='1'
 result=observe(options);print(json.dumps({k:v for k,v in result.items()if k not in {'immutable_bindings','baseline_source_hashes'}},ensure_ascii=False));return 0


if __name__=='__main__':raise SystemExit(main())
