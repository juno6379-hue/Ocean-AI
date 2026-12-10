"""Observer control and Git boundaries; no network, training or real Git writes."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import csv,hashlib,json
import pytest
from app.scripts import observe_fusion_expansion as o
from app.scripts import verify_fusion_expansion as v


@pytest.fixture
def repo(tmp_path):
 root=tmp_path/'repo';(root/'docs').mkdir(parents=True);eid='fexp-'+'e'*24
 proof=dict(status='PASS',expansion_id=eid,test_opened=False,metric_rows=[dict(campaign_id='fusion-'+'a'*24,case_id='fcase-'+'b'*24,split='VALIDATION',model_id='P',mae=1.,rmse=2.)])
 v.publish(root,proof)
 progress=dict(schema_version='fusion-expansion-public-progress-1',expansion_id=eid,as_of='BASE',evidence=dict(catalog_sha256='f'*64),preparation=dict(numeric_ready_train_validation=1))
 o.save(root/'docs/50_FUSION_EXPANSION_PROGRESS.json',progress)
 o.save(root/'docs/current_status.json',dict(preserve={'unchanged':[1,2]},fusion_expansion_progress=dict(sha256=o.sha(root/'docs/50_FUSION_EXPANSION_PROGRESS.json'),catalog_sha256='f'*64)))
 return root


class FakeGit(o.GitPublication):
 instances=[]
 def __init__(self,repo,include_legacy=False):
  super().__init__(repo,include_legacy);self.current='a'*40;self.remote_current=self.current;self.dirty={};self.commands=[];self.commits=0;self.pushes=0;self.blobs={};self.committed=[];self.__class__.instances.append(self)
 def start(self,**kwargs):self.expected_head=self.current;self.branch='codex/test';self.baseline_head=self.current;self.old_status=o.read(self.repo/'docs/current_status.json');return self.current
 def guard(self,*,clean=False,push=False):
  if clean and self.dirty:raise o.Error('GIT_DIRTY_OR_STAGED_REVIEW_REQUIRED')
 def changes(self):return dict(self.dirty)
 def head(self):return self.current
 def remote(self):return self.remote_current
 def clean(self):
  if self.dirty:raise o.Error('GIT_DIRTY_OR_STAGED_REVIEW_REQUIRED')
 def call(self,args,*,allowed=(0,),binary=None):
  self.commands.append(list(args))
  if args[0]=='show':return json.dumps(self.old_status)
  if args[0]=='hash-object':
   name=args[-1].split('=',1)[1];self.blobs[name]=hashlib.sha1(binary).hexdigest();return self.blobs[name]
  if args[0]=='commit':self.commits+=1;self.current='b'*40;self.committed=list(self.dirty);self.dirty={};return ''
  if args[0]=='rev-list':return self.current+' '+'a'*40
  if args[0]=='diff-tree':return '\0'.join(self.committed)+'\0'
  if args[0]=='rev-parse':return self.blobs[args[1].split(':',1)[1]]
  if 'push'in args:self.pushes+=1;self.remote_current=self.current;return ''
  return ''


def options(repo,tmp_path,*,dry=True):
 return SimpleNamespace(repo=repo,root=tmp_path/'private',data_root=tmp_path/'data',expansion_id='fexp-'+'e'*24,expected_head='a'*40,legacy_campaign_id=None,legacy_worker_pid=None,legacy_worker_create_time=None,push=not dry,dry_run=dry,once=False,interval_seconds=1,handoff_receipt=None,handoff_sha256=None)


def snap(signature='S',immutable=None,final=False):
 return dict(signature=signature,immutable=immutable or{'data:C':'a'*64},plan_sha256='p'*64,environment_sha256='q'*64,expected_metric_rows=1,final=final)


def test_manifest_shards_exact_hash_rows_split_and_historical_base(repo):
 assert len(o.allowed_files(repo))==5
 rows=[dict(campaign_id='fusion-'+'a'*24,case_id='fcase-'+'b'*24,split='VALIDATION',model_id=str(i),mae=1,rmse=2)for i in range(10001)]
 v.publish(repo,dict(status='PASS',expansion_id='fexp-'+'e'*24,test_opened=False,metric_rows=rows))
 allowed=o.allowed_files(repo)
 assert 'docs/50_FUSION_EXPANSION_VALIDATION_METRICS.csv'not in allowed and 'docs/50_FUSION_EXPANSION_VALIDATION_METRICS_0002.csv'in allowed
 part=repo/'docs/50_FUSION_EXPANSION_VALIDATION_METRICS_0002.csv';part.write_text(part.read_text()+'tampered')
 with pytest.raises(o.Error,match='CSV_FILE_CHANGED'):o.allowed_files(repo)


def test_privacy_and_manifest_cross_split_tamper(repo):
 with pytest.raises(o.Error,match='RAW_MODEL'):o._sensitive({'coefficients':[1,2]})
 with pytest.raises(o.Error,match='LOCAL_PATH'):o._sensitive({'note':'D:/private/source.parquet'})
 path=repo/'docs/50_FUSION_EXPANSION_REPLAY.json';value=o.read(path);value['artifacts'][0]['file']='50_FUSION_EXPANSION_TEST_METRICS.csv';o.save(path,value)
 with pytest.raises(o.Error,match='MANIFEST_NAME'):o.allowed_files(repo)


def test_git_refuses_foreign_or_staged_changes_before_any_commit(repo):
 git=FakeGit(repo);git.expected_head=git.current
 git.dirty={'app/services/private.py':' M'}
 with pytest.raises(o.Error,match='FOREIGN'):git.commit_push('scope',1)
 git.dirty={'docs/50_FUSION_EXPANSION_PROGRESS.json':'M '}
 with pytest.raises(o.Error,match='STAGED'):git.commit_push('scope',1)
 assert git.commits==git.pushes==0


def test_current_status_only_own_key_and_nonforce_exact_paths(repo):
 git=FakeGit(repo);git.expected_head=git.current;git.old_status=o.read(repo/'docs/current_status.json')
 value=deepcopy(git.old_status);value['preserve']['unchanged']=[99];o.save(repo/'docs/current_status.json',value)
 with pytest.raises(o.Error,match='UNRELATED_DELTA'):git.current_status_delta()
 o.save(repo/'docs/current_status.json',git.old_status)
 git.dirty={'docs/50_FUSION_EXPANSION_PROGRESS.json':' M'};head=git.commit_push('scope',1)
 assert head=='b'*40 and git.commits==git.pushes==1
 commit=next(c for c in git.commands if c[0]=='commit');push=next(c for c in git.commands if 'push'in c)
 assert '--only'in commit and commit[-1]=='docs/50_FUSION_EXPANSION_PROGRESS.json'
 assert '--force'not in push and '-f'not in push and push[-2:]==['ocean-ai','HEAD:main']


def test_timestamp_only_snapshot_does_not_reverify_or_commit(repo,tmp_path):
 count=[];opts=options(repo,tmp_path)
 def publisher(_):count.append(1);return dict(verified_model_split_evaluations=1,pending_campaigns=0)
 r=o.observe(opts,reader=lambda _:snap(),publisher=publisher,git_factory=FakeGit,sleeper=lambda _:None,source_reader=lambda:{'source':'FIXED'},max_cycles=2,handoff_checker=lambda _:None)
 assert len(count)==1 and r['status']=='OBSERVING'and FakeGit.instances[-1].commits==0


def test_timestamp_only_public_files_are_restored_without_commit(repo,tmp_path):
 opts=options(repo,tmp_path,dry=False);before={p.name:p.read_bytes()for p in(repo/'docs').glob('*.json')}
 def publisher(_):
  path=repo/'docs/50_FUSION_EXPANSION_PROGRESS.json';value=o.read(path);value['as_of']='LATER';o.save(path,value)
  cs=o.read(repo/'docs/current_status.json');cs['fusion_expansion_progress']['sha256']=o.sha(path);o.save(repo/'docs/current_status.json',cs)
  return dict(verified_model_split_evaluations=1,pending_campaigns=0,expected_public_hashes={'docs/'+path.name:o.sha(path)})
 r=o.observe(opts,reader=lambda _:snap(),publisher=publisher,git_factory=FakeGit,source_reader=lambda:{'source':'FIXED'},max_cycles=1,handoff_checker=lambda _:None)
 assert r['status']=='NO_SEMANTIC_PUBLICATION_CHANGE'and FakeGit.instances[-1].commits==0
 assert all(p.read_bytes()==before[p.name]for p in(repo/'docs').glob('*.json'))


def test_changed_immutable_history_stops_before_repository_publication(repo,tmp_path):
 opts=options(repo,tmp_path);count=[0];published=[]
 def reader(_):
  count[0]+=1;return snap('S'if count[0]<3 else'T',{'data:C':'a'*64 if count[0]<3 else'b'*64})
 with pytest.raises(o.Error,match='HISTORY_CHANGED'):
  o.observe(opts,reader=reader,publisher=lambda _:published.append(1)or dict(verified_model_split_evaluations=1,pending_campaigns=0),git_factory=FakeGit,sleeper=lambda _:None,source_reader=lambda:{'source':'FIXED'},max_cycles=2,handoff_checker=lambda _:None)
 assert len(published)==1 and FakeGit.instances[-1].commits==0


def test_source_baseline_change_and_checker_failure_are_private_codes(repo,tmp_path):
 opts=options(repo,tmp_path);calls=[0]
 def sources():calls[0]+=1;return {'source':'A'if calls[0]==1 else'B'}
 with pytest.raises(o.Error,match='SOURCE_BASELINE'):o.observe(opts,reader=lambda _:snap(),publisher=lambda _:pytest.fail('Do not publish changed code'),git_factory=FakeGit,source_reader=sources,max_cycles=1,handoff_checker=lambda _:None)
 # A separate private dry-run state may record error type, never exception text.
 with pytest.raises(o.Error,match='OBSERVER_VALUEERROR'):
  o.observe(opts,reader=lambda _:snap(),publisher=lambda _:(_ for _ in ()).throw(ValueError('private cap D:/secret')),git_factory=FakeGit,source_reader=lambda:{'source':'A'},max_cycles=1,handoff_checker=lambda _:None)
 for path in(opts.root/opts.expansion_id/'unified-observer').glob('dry-run-*.json'):assert b'private cap'not in path.read_bytes()


def test_handoff_is_explicit_private_hash_bound_and_old_writer_must_stop(repo,tmp_path,monkeypatch):
 opts=options(repo,tmp_path);path=tmp_path/'handoff.json';value=dict(schema_version='fusion-expansion-observer-handoff-1',expansion_id=opts.expansion_id,expected_head=opts.expected_head,authorized=True,legacy_campaign_id=None,previous_observer=dict(pid=42,create_time=1.))
 backup=tmp_path/'old-observer-state.json';backup.write_bytes(b'{"status":"STOPPED_OLD_FAILURE_PRESERVED"}');value['previous_observer'].update(backup_path=str(backup),backup_sha256=o.sha(backup),original_state_sha256=o.sha(backup))
 o.save(path,value);opts.handoff_receipt=path;opts.handoff_sha256=o.sha(path)
 monkeypatch.setattr(o.legacy,'_alive',lambda *a:('RUNNING',None))
 with pytest.raises(o.Error,match='STILL_RUNNING'):o._handoff(opts)
 monkeypatch.setattr(o.legacy,'_alive',lambda *a:('STOPPED',None));assert o._handoff(opts)['authorized']
 path.write_text('{}')
 with pytest.raises(o.Error,match='HASH_CHANGED'):o._handoff(opts)


def test_os_lease_rejects_second_live_owner(tmp_path):
 with o.legacy.observer_lock(tmp_path):
  with pytest.raises(o.Error,match='ALREADY_RUNNING'):
   with o.legacy.observer_lock(tmp_path):pass


def test_self_consistent_public_tamper_after_trusted_result_is_blocked(repo,tmp_path):
 opts=options(repo,tmp_path,dry=False)
 def publisher(_):
  path=repo/'docs/50_FUSION_EXPANSION_PROGRESS.json';expected=o.sha(path);value=o.read(path);value['preparation']['numeric_ready_train_validation']=999;o.save(path,value)
  return dict(verified_model_split_evaluations=1,pending_campaigns=0,expected_public_hashes={'docs/'+path.name:expected})
 with pytest.raises(o.Error,match='PUBLICATION_BYTES_CHANGED'):
  o.observe(opts,reader=lambda _:snap(),publisher=publisher,git_factory=FakeGit,source_reader=lambda:{'source':'FIXED'},max_cycles=1,handoff_checker=lambda _:None)
 assert FakeGit.instances[-1].commits==0


def test_checker_never_opens_a_new_test_gate_and_preserves_optional_legacy_scope(repo,tmp_path,monkeypatch):
 opts=options(repo,tmp_path);opts.legacy_campaign_id='abench-'+'a'*24;calls=[]
 monkeypatch.setattr(v,'verify_expansion',lambda *a,**k:calls.append(('expansion',k))or dict(status='PASS',test_opened=False,verified_model_split_evaluations=3,pending_campaigns=0,metric_rows=[]))
 monkeypatch.setattr(o.legacy,'verify',lambda cid:calls.append(('legacy',cid))or dict(status='PASS',failed_jobs=0))
 monkeypatch.setattr(v,'publish',lambda *a,**k:pytest.fail('Dry-run must not publish'))
 result=o.publish_cycle(opts);assert result['legacy_verified']and calls[0][1]==dict(root=opts.root)


def test_optional_legacy_updates_own_summary_without_regressing_project_scope(repo,tmp_path,monkeypatch):
 opts=options(repo,tmp_path,dry=False);opts.legacy_campaign_id='abench-'+'a'*24
 path=repo/'docs/current_status.json';original=o.read(path);original.update(as_of='PROJECT_DATE',scope='CURRENT_DOCS50_SCOPE');o.save(path,original)
 monkeypatch.setattr(v,'verify_expansion',lambda *a,**k:dict(status='PASS',expansion_id=opts.expansion_id,test_opened=False,verified_model_split_evaluations=0,pending_campaigns=0,metric_rows=[]))
 monkeypatch.setattr(o.legacy,'verify',lambda *a:dict(status='PASS',failed_jobs=0))
 def old_writer(*a,**k):
  value=o.read(path);value.update(as_of='LEGACY_DATE',scope='OLD_DOCS48_SCOPE',all_observation_model_search=dict(verified=1));o.save(path,value)
 monkeypatch.setattr(o.legacy,'publish',old_writer)
 monkeypatch.setattr(o.progress,'publish_progress',lambda **k:dict(descriptor=dict(sha256=o.sha(repo/'docs/50_FUSION_EXPANSION_PROGRESS.json'))))
 o.publish_cycle(opts);updated=o.read(path)
 assert updated['as_of']=='PROJECT_DATE'and updated['scope']=='CURRENT_DOCS50_SCOPE'and updated['all_observation_model_search']=={'verified':1}


def test_low_memory_waits_without_publication_then_recovers_same_scope(repo,tmp_path,monkeypatch):
 opts=options(repo,tmp_path);memory=[1,10*1024**3];calls=[];before={p.name:p.read_bytes()for p in(repo/'docs').iterdir()}
 monkeypatch.setattr(o.psutil,'virtual_memory',lambda:SimpleNamespace(available=memory[0]))
 def sleeper(_):
  assert not calls and all(p.read_bytes()==before[p.name]for p in(repo/'docs').iterdir());memory.pop(0)
 def publisher(_):calls.append(1);return dict(verified_model_split_evaluations=1,pending_campaigns=0)
 r=o.observe(opts,reader=lambda _:snap(),publisher=publisher,git_factory=FakeGit,sleeper=sleeper,source_reader=lambda:{'source':'FIXED'},max_cycles=2,handoff_checker=lambda _:None)
 assert len(calls)==1 and r['status']=='DRY_RUN_NO_REPOSITORY_OR_GIT_WRITES'and FakeGit.instances[-1].commits==0


def test_one_shot_low_memory_retains_wait_state_not_blocked(repo,tmp_path,monkeypatch):
 opts=options(repo,tmp_path);opts.once=True;monkeypatch.setattr(o.psutil,'virtual_memory',lambda:SimpleNamespace(available=1))
 r=o.observe(opts,reader=lambda _:snap(),publisher=lambda _:pytest.fail('Do not verify or publish below memory limit'),git_factory=FakeGit,source_reader=lambda:{'source':'FIXED'},handoff_checker=lambda _:None)
 assert r['status']=='WAITING_AVAILABLE_MEMORY_FOR_INDEPENDENT_REPLAY'and 'error_code'not in r


def test_completed_workers_still_wait_for_legacy_verification_backlog(repo,tmp_path):
 opts=options(repo,tmp_path);calls=[]
 def publisher(_):calls.append(1);return dict(verified_model_split_evaluations=1,pending_campaigns=0,pending_legacy_jobs=1)
 r=o.observe(opts,reader=lambda _:snap(final=True),publisher=publisher,git_factory=FakeGit,source_reader=lambda:{'source':'FIXED'},max_cycles=1,handoff_checker=lambda _:None)
 assert r['status']!='COMPLETE_FINAL_VERIFIED_PUBLICATION'


def test_temporary_verifier_lease_recovers_without_repository_mutation(repo,tmp_path):
 opts=options(repo,tmp_path);calls=[];before={p.name:p.read_bytes()for p in(repo/'docs').iterdir()}
 def publisher(_):
  calls.append(1)
  if len(calls)==1:raise o.Error('VERIFIER_LEASE_BUSY')
  return dict(verified_model_split_evaluations=1,pending_campaigns=0)
 r=o.observe(opts,reader=lambda _:snap(),publisher=publisher,git_factory=FakeGit,sleeper=lambda _:None,source_reader=lambda:{'source':'FIXED'},max_cycles=2,handoff_checker=lambda _:None)
 assert len(calls)==2 and r['status']=='DRY_RUN_NO_REPOSITORY_OR_GIT_WRITES'
 assert all(p.read_bytes()==before[p.name]for p in(repo/'docs').iterdir())


def test_nopush_mutating_continuous_call_is_rejected(repo,tmp_path):
 opts=options(repo,tmp_path);opts.dry_run=False;opts.push=False
 with pytest.raises(o.Error,match='NO_PUSH_CONTINUOUS'):o.observe(opts,handoff_checker=lambda _:None)
