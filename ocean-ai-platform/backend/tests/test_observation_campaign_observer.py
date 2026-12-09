"""Synthetic controller/Git cases: no real GitHub, observations or model fits."""
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
import hashlib
import json
import os
import subprocess
import sys
import time

import pytest

from app.scripts import observe_observation_campaign as o


CID='abench-'+'a'*24
JID='channel-'+'b'*20
REPORT='c'*64


def git(repo,*args):
    result=subprocess.run(['git',*args],cwd=repo,capture_output=True,check=True)
    return result.stdout.decode('utf8').strip()


def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value),encoding='utf8')


def progress():
    return dict(campaign_id=CID,independently_verified_test_channels={},validation_selected_test_metrics=[],
        metrics_files=[],metrics_rows=0,metrics_csv=None,monthly_metrics_files=[],monthly_metrics_rows=0,
        monthly_metrics_csv=None)


@pytest.fixture
def repo(tmp_path):
    repo=tmp_path/'repository';repo.mkdir();git(repo,'init','-b','main')
    git(repo,'config','user.name','Synthetic Observer Test');git(repo,'config','user.email','synthetic@example.invalid')
    git(repo,'config','core.autocrlf','false');git(repo,'config','commit.gpgsign','false')
    hooks=tmp_path/'empty-hooks';hooks.mkdir();git(repo,'config','core.hooksPath',str(hooks))
    (repo/'ocean-ai-platform/backend').mkdir(parents=True)
    (repo/'docs').mkdir();(repo/'docs/README.md').write_text('Synthetic fixture only',encoding='utf8')
    write(repo/o.FILES[0],progress());write(repo/o.FILES[-1],{'scope':'synthetic','unrelated':{'preserved':True}})
    for name in o.FILES[1:4]:(repo/name).write_text('model_id,mae\nsynthetic,0.0\n',encoding='utf8')
    (repo/'source.py').write_text('FROZEN = True\n',encoding='utf8')
    git(repo,'add','.');git(repo,'commit','-m','synthetic initial code and aggregate baseline')
    git(repo,'remote','add','ocean-ai',o.REMOTE_URL)
    git(repo,'remote','add','origin','https://github.com/unrelated/not-used.git')
    return repo


class NetworklessGit(o.GitPublication):
    """Real local Git/index/commits; only remote transport is a deterministic fake."""
    def __init__(self,repo):
        super().__init__(repo);self.remote_sha=self.head();self.transports=[];self.auth_fail=False
        self.bad_after_push=False;self.before_commit=None
    def call(self,args,**kwargs):
        if args[0]=='ls-remote':
            self.transports.append(list(args));return self.remote_sha+'\trefs/heads/main\n'
        if 'push' in args:
            self.transports.append(list(args))
            assert args[-2:]==['ocean-ai','HEAD:main'] and not any('force' in v or v.startswith('+') for v in args)
            if self.auth_fail:raise o.ObserverError('GIT_AUTHENTICATION_UNAVAILABLE')
            self.remote_sha='f'*40 if self.bad_after_push else self.head()
            return 'synthetic remote transport success\n'
        if args[0]=='commit' and self.before_commit is not None:self.before_commit()
        return super().call(args,**kwargs)


def publication(repo,campaign_id,*,dry_run=False,shards=False):
    assert campaign_id==CID
    if dry_run:return dict(reports={JID:REPORT},metric_rows=1,monthly_rows=1,documented=False)
    summary=progress();summary['independently_verified_test_channels']={JID:{'sha256':'d'*64}}
    summary['validation_selected_test_metrics']=[{'job_id':JID,'report_sha256':REPORT,'mae':.125}]
    for prefix,kind in [('metrics','MODEL'),('monthly_metrics','MONTHLY')]:
        entries=[]
        for index in range(1,3 if shards else 2):
            name=f'48_ALL_OBSERVATION_{kind}_METRICS'+(f'_{index:04}' if shards else '')+'.csv'
            binary=f'model_id,mae\nsynthetic-{index},0.125\n'.encode()
            (repo/'docs'/name).write_bytes(binary)
            entries.append({'name':name,'rows':1,'sha256':hashlib.sha256(binary).hexdigest()})
        summary[prefix+'_files']=entries;summary[prefix+'_rows']=len(entries)
        summary[prefix+'_csv']=entries[0]['name'] if len(entries)==1 else None
    write(repo/o.FILES[0],summary)
    (repo/o.FILES[3]).write_text('model_id,mae\nsynthetic-inventory,0.125\n',encoding='utf8')
    current=json.loads((repo/o.FILES[-1]).read_bytes());current.update(as_of='synthetic-clock',scope='aggregate-only',all_observation_model_search=summary)
    write(repo/o.FILES[-1],current)
    return dict(reports={JID:REPORT},metric_rows=1,monthly_rows=1,documented=True)


def options(repo,**extra):
    return SimpleNamespace(campaign_id=CID,worker_pid=12345,worker_create_time=1234.5,repo=repo,
        interval_seconds=1,push=extra.get('push',True),once=extra.get('once',True),dry_run=extra.get('dry_run',False))


def snapshot(tmp_path,*,complete=False,done=True):
    folder=tmp_path/'private-campaign';folder.mkdir(exist_ok=True)
    value={'worker_pid':12345,'status':'PARTIAL' if complete else 'RUNNING',
        'phase':'COMPLETE' if complete else 'TRAIN_VALIDATION','plan_sha256':'1'*64,
        '_observer_environment_sha256':'2'*64,'tasks':([{'task_id':JID,'test_evaluated':True,
        'selection_frozen':True,'report_sha256':REPORT}] if done else [])}
    return folder,value


def run(repo,tmp_path,*,controller=None,opts=None,publisher=None,verifier=None,complete=False,done=True):
    controller=controller or NetworklessGit(repo)
    return o.observe(opts or options(repo),snapshot_reader=lambda _:snapshot(tmp_path,complete=complete,done=done),
        worker_reader=lambda *_:'FINISHED' if complete else 'RUNNING',
        verifier=verifier or (lambda _:dict(status='PASS',failed_jobs=[],verified_jobs=[{'job_id':JID,'report_sha256':REPORT}],pending_completed_jobs=0)),
        publisher=publisher or publication,git_factory=lambda _:controller,state_directory=tmp_path/'control')


def test_new_completed_report_verified_published_and_exact_paths_pushed(repo,tmp_path):
    old=git(repo,'rev-parse','HEAD');controller=NetworklessGit(repo);events=[]
    def verify(_):events.append('verify');return {'status':'PASS','failed_jobs':[]}
    def publish(*args,**kwargs):events.append('publish');return publication(*args,**kwargs)
    state=run(repo,tmp_path,controller=controller,verifier=verify,publisher=publish)
    assert events==['verify','publish'] and state['status']=='PUBLISHED_AND_PUSHED'
    assert state['remote_verified_head']==git(repo,'rev-parse','HEAD')!=old
    assert set(git(repo,'diff-tree','--no-commit-id','--name-only','-r','HEAD').splitlines())==set(o.FILES)
    assert git(repo,'status','--porcelain')==''
    command=next(args for args in controller.transports if 'push' in args)
    assert 'credential.username=juno6379-hue' in command and 'http.version=HTTP/1.1' in command


def test_new_untracked_shards_are_only_staged_when_manifest_matches(repo,tmp_path):
    controller=NetworklessGit(repo)
    state=run(repo,tmp_path,controller=controller,publisher=lambda *a,**k:publication(*a,**k,shards=True))
    assert state['status']=='PUBLISHED_AND_PUSHED'
    changed=set(git(repo,'diff-tree','--no-commit-id','--name-only','-r','HEAD').splitlines())
    shards={f'docs/48_ALL_OBSERVATION_{kind}_METRICS_{i:04}.csv' for kind in ['MODEL','MONTHLY'] for i in [1,2]}
    assert shards<=changed and changed<=set(o.FILES)|shards
    assert git(repo,'status','--porcelain')==''


@pytest.mark.parametrize('staged',[False,True])
def test_foreign_worktree_or_staged_changes_block_before_verification(repo,tmp_path,staged):
    (repo/'source.py').write_text('USER_EDIT = True\n')
    if staged:git(repo,'add','source.py')
    controller=NetworklessGit(repo);before=git(repo,'rev-parse','HEAD')
    with pytest.raises(o.ObserverError,match='DIRTY_OR_STAGED'):
        run(repo,tmp_path,controller=controller,verifier=lambda _:pytest.fail('Dirty source must block publication'))
    assert git(repo,'rev-parse','HEAD')==before and not controller.transports


def test_bad_remote_and_unpushed_source_baseline_cannot_publish(repo,tmp_path):
    git(repo,'remote','set-url','--push','ocean-ai','https://github.com/unrelated/not-used.git')
    controller=NetworklessGit(repo)
    with pytest.raises(o.ObserverError,match='REMOTE_NOT_EXACT'):
        run(repo,tmp_path,controller=controller)
    assert not controller.transports


def test_source_must_already_be_on_remote_before_observer_push(repo,tmp_path):
    controller=NetworklessGit(repo);controller.remote_sha='a'*40
    with pytest.raises(o.ObserverError,match='INITIAL_CODE_NOT_PUSHED'):
        run(repo,tmp_path,controller=controller)
    assert not any('push' in args for args in controller.transports)


def test_authentication_failure_records_safe_code_and_keeps_training_untouched(repo,tmp_path):
    controller=NetworklessGit(repo);controller.auth_fail=True
    with pytest.raises(o.ObserverError,match='AUTHENTICATION_UNAVAILABLE'):
        run(repo,tmp_path,controller=controller)
    value=json.loads((tmp_path/'control/state.json').read_bytes())
    assert value['error_code']=='GIT_AUTHENTICATION_UNAVAILABLE' and value['training_process_modified'] is False
    env=controller.environment()
    assert env['GIT_TERMINAL_PROMPT']=='0' and env['GCM_INTERACTIVE']=='Never'
    assert 'token' not in json.dumps(value).lower()


def test_remote_sha_is_verified_after_non_force_push(repo,tmp_path):
    controller=NetworklessGit(repo);controller.bad_after_push=True
    with pytest.raises(o.ObserverError,match='REMOTE_SHA_VERIFICATION_FAILED'):
        run(repo,tmp_path,controller=controller)


def test_concurrently_staged_foreign_source_is_never_in_commit_or_push(repo,tmp_path):
    controller=NetworklessGit(repo);original=git(repo,'show','HEAD:source.py')
    def concurrent_stage():
        (repo/'source.py').write_text('CONCURRENT_USER_EDIT = True\n');git(repo,'add','source.py')
    controller.before_commit=concurrent_stage
    with pytest.raises(o.ObserverError,match='DIRTY_OR_STAGED'):
        run(repo,tmp_path,controller=controller)
    assert git(repo,'show','HEAD:source.py')==original
    assert git(repo,'diff','--cached','--name-only')=='source.py'
    assert not any('push' in args for args in controller.transports)


@pytest.mark.parametrize('key,value',[('note','ghp_'+'a'*32),('note','D:/private/weights.bin'),
    ('api_key','explicit-synthetic'),('predictions',[1,2,3])])
def test_new_publication_credentials_paths_or_raw_rows_fail_closed(repo,tmp_path,key,value):
    def invalid(*a,**k):
        result=publication(*a,**k);p=repo/o.FILES[0];v=json.loads(p.read_bytes());v[key]=value;write(p,v);return result
    controller=NetworklessGit(repo)
    with pytest.raises(o.ObserverError):run(repo,tmp_path,controller=controller,publisher=invalid)
    assert not any('push' in args for args in controller.transports)


def test_current_status_unrelated_top_level_delta_is_not_committed(repo,tmp_path):
    def invalid(*a,**k):
        result=publication(*a,**k);p=repo/o.FILES[-1];v=json.loads(p.read_bytes());v['unrelated']={'password':'synthetic'};write(p,v);return result
    with pytest.raises(o.ObserverError,match='CURRENT_STATUS_UNRELATED_DELTA'):
        run(repo,tmp_path,publisher=invalid)


@pytest.mark.parametrize('mutation,code',[('hash','CSV_MANIFEST_FILE_CHANGED'),('rows','CSV_MANIFEST_ROW_COUNT_CHANGED'),
    ('name','CSV_MANIFEST_NAME_INVALID')])
def test_shard_manifest_hash_rows_and_filename_are_bound(repo,tmp_path,mutation,code):
    publication(repo,CID,shards=True)
    p=repo/o.FILES[0];v=json.loads(p.read_bytes())
    if mutation=='hash':v['metrics_files'][0]['sha256']='f'*64
    if mutation=='rows':v['metrics_files'][0]['rows']=2
    if mutation=='name':v['metrics_files'][0]['name']='../../private-weights.csv'
    write(p,v)
    with pytest.raises(o.ObserverError,match=code):o.allowed_files(repo)


def test_invalid_independent_verification_prevents_publisher_and_git(repo,tmp_path):
    with pytest.raises(o.ObserverError,match='INDEPENDENT_MODEL_VERIFICATION_FAILED'):
        run(repo,tmp_path,verifier=lambda _:{'status':'FAILED','failed_jobs':[{'code':'EXPLICIT_SYNTHETIC_ERROR'}]},
            publisher=lambda *_a,**_k:pytest.fail('Failed proof must stop publication'))


def test_no_new_test_report_does_not_read_targets_or_write_docs(repo,tmp_path):
    before=git(repo,'rev-parse','HEAD')
    state=run(repo,tmp_path,done=False,verifier=lambda _:pytest.fail('No new TEST means no verification'),
        publisher=lambda *_a,**_k:pytest.fail('No new TEST means no publication'))
    assert state['status']=='OBSERVING' and git(repo,'rev-parse','HEAD')==before


def test_once_dry_run_allows_existing_dirty_worktree_without_repo_or_git_changes(repo,tmp_path):
    (repo/'source.py').write_text('EXPLICIT_USER_PENDING_EDIT = True\n')
    before={p.relative_to(repo).as_posix():p.read_bytes() for p in repo.rglob('*') if p.is_file() and '.git' not in p.parts}
    head=git(repo,'rev-parse','HEAD');controller=NetworklessGit(repo)
    result=run(repo,tmp_path,controller=controller,opts=options(repo,push=False,dry_run=True))
    assert result['status']=='DRY_RUN_VERIFIED_NO_REPOSITORY_OR_GIT_WRITES'
    assert {p.relative_to(repo).as_posix():p.read_bytes() for p in repo.rglob('*') if p.is_file() and '.git' not in p.parts}==before
    assert git(repo,'rev-parse','HEAD')==head and not controller.transports


def test_normal_worker_completion_publishes_final_snapshot_and_exits(repo,tmp_path):
    state=run(repo,tmp_path,complete=True)
    assert state['status']=='COMPLETE_FINAL_PUBLICATION'


def test_worker_pid_reuse_and_unexpected_exit_are_fail_closed(monkeypatch):
    snapshot={'worker_pid':42,'phase':'TRAIN_VALIDATION','status':'RUNNING'}
    monkeypatch.setattr(o,'_alive',lambda *_:('REUSED',None))
    with pytest.raises(o.ObserverError,match='WORKER_PID_REUSED'):o.check_worker(CID,42,1.,snapshot)
    monkeypatch.setattr(o,'_alive',lambda *_:('STOPPED',None))
    with pytest.raises(o.ObserverError,match='STOPPED_BEFORE_COMPLETION'):o.check_worker(CID,42,1.,snapshot)
    assert o.check_worker(CID,42,1.,dict(snapshot,phase='COMPLETE',status='PARTIAL'))=='FINISHED'


def test_worker_command_must_bind_same_campaign(monkeypatch):
    process=SimpleNamespace(cmdline=lambda:['python','-m','app.scripts.run_all_observation_benchmark','--campaign-id','abench-'+'f'*24])
    monkeypatch.setattr(o,'_alive',lambda *_:('RUNNING',process))
    with pytest.raises(o.ObserverError,match='COMMAND_SCOPE_MISMATCH'):
        o.check_worker(CID,42,1.,{'worker_pid':42,'phase':'TRAIN_VALIDATION','status':'RUNNING'})


def test_os_lease_blocks_second_owner_and_releases_after_normal_exit(tmp_path):
    with o.observer_lock(tmp_path):
        with pytest.raises(o.ObserverError,match='OBSERVER_ALREADY_RUNNING'):
            with o.observer_lock(tmp_path):pass
    with o.observer_lock(tmp_path):pass
    assert (tmp_path/'observer.lock').exists()


def test_os_lease_releases_on_process_death_without_stale_rename(tmp_path):
    script="from pathlib import Path;import time;from app.scripts.observe_observation_campaign import observer_lock;\nwith observer_lock(Path(__import__('sys').argv[1])):\n print('LOCKED',flush=True);time.sleep(20)"
    process=subprocess.Popen([sys.executable,'-c',script,str(tmp_path)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    try:
        assert process.stdout.readline().strip()=='LOCKED'
        with pytest.raises(o.ObserverError,match='OBSERVER_ALREADY_RUNNING'):
            with o.observer_lock(tmp_path):pass
        # Windows venv launchers can delegate to a separate real Python PID.
        # Terminate only this fixture's recorded lock owner, never a model PID.
        owner=json.loads((tmp_path/'observer-owner.json').read_bytes())
        actual=o.psutil.Process(owner['pid'])
        assert abs(actual.create_time()-owner['create_time'])<.001 and 'observer_lock' in ' '.join(actual.cmdline())
        actual.terminate();actual.wait(timeout=5);process.wait(timeout=5)
        with o.observer_lock(tmp_path):pass
    finally:
        if process.poll() is None:process.terminate();process.wait(timeout=5)


def test_frozen_plan_change_and_republished_report_change_are_rejected(repo,tmp_path):
    folder,value=snapshot(tmp_path);calls=[]
    def reader(_):
        calls.append(1);return folder,dict(value,plan_sha256='9'*64) if len(calls)>1 else value
    controller=NetworklessGit(repo)
    with pytest.raises(o.ObserverError,match='FROZEN_DEPENDENCIES_CHANGED'):
        o.observe(options(repo),snapshot_reader=reader,worker_reader=lambda *_:'RUNNING',git_factory=lambda _:controller,
            state_directory=tmp_path/'control',verifier=lambda _:pytest.fail('Plan drift must precede verification'))


def test_two_simultaneous_stale_file_starters_cannot_both_enter(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    lock=tmp_path/'observer.lock';lock.write_bytes(b'explicit stale diagnostic bytes')
    inode=lock.stat().st_ino;start=tmp_path/'go';release=tmp_path/'release'
    script="""from pathlib import Path
import sys,time
from app.scripts.observe_observation_campaign import observer_lock,ObserverError
folder=Path(sys.argv[1])
while not (folder/'go').exists():time.sleep(.01)
try:
 with observer_lock(folder):
  print('ACQUIRED',flush=True)
  while not (folder/'release').exists():time.sleep(.01)
except ObserverError:print('BLOCKED',flush=True)
"""
    children=[subprocess.Popen([sys.executable,'-c',script,str(tmp_path)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) for _ in range(2)]
    try:
        start.write_text('start')
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures=[pool.submit(child.stdout.readline) for child in children]
            lines=[future.result(timeout=10).strip() for future in futures]
        assert sorted(lines)==['ACQUIRED','BLOCKED'] and lock.stat().st_ino==inode
    finally:
        release.write_text('release')
        for child in children:
            try:child.wait(timeout=5)
            except subprocess.TimeoutExpired:child.terminate();child.wait(timeout=5)


def test_unlinked_historical_base_csv_cannot_be_changed_under_shard_allowlist(repo,tmp_path):
    publication(repo,CID,shards=True)
    allowed=o.allowed_files(repo)
    assert 'docs/48_ALL_OBSERVATION_MODEL_METRICS.csv' not in allowed
    assert 'docs/48_ALL_OBSERVATION_MONTHLY_METRICS.csv' not in allowed
    with pytest.raises(o.ObserverError,match='PUBLICATION_PATH_NOT_ALLOWED'):
        o.public_bytes(repo,['docs/48_ALL_OBSERVATION_MODEL_METRICS.csv'])


def test_existing_tracked_publication_seeds_report_and_avoids_duplicate_commit(repo,tmp_path):
    publication(repo,CID);git(repo,'add','.');git(repo,'commit','-m','synthetic already verified publication')
    head=git(repo,'rev-parse','HEAD')
    result=run(repo,tmp_path,verifier=lambda _:pytest.fail('Tracked verified report must not be re-published'))
    assert result['documented_reports']=={JID:REPORT} and git(repo,'rev-parse','HEAD')==head


def test_verifier_os_lease_busy_retries_without_publication_or_git(repo,tmp_path):
    class Busy(Exception):code='VERIFIER_LEASE_BUSY'
    controller=NetworklessGit(repo);calls=[];sleeps=[]
    def verifier(_):
        calls.append('verify')
        if len(calls)==1:raise Busy()
        return {'status':'PASS','failed_jobs':[]}
    state=o.observe(options(repo,once=False),snapshot_reader=lambda _:snapshot(tmp_path),worker_reader=lambda *_:'RUNNING',
        git_factory=lambda _:controller,state_directory=tmp_path/'control',verifier=verifier,publisher=publication,
        sleeper=lambda seconds:sleeps.append(seconds),max_cycles=2)
    assert len(calls)==2 and sleeps==[1] and state['status']=='PUBLISHED_AND_PUSHED'
    assert len([args for args in controller.transports if 'push' in args])==1


def test_changed_branch_or_head_before_publication_never_pushes(repo,tmp_path):
    controller=NetworklessGit(repo);controller.start(push=True)
    git(repo,'switch','-c','codex/synthetic-different-branch')
    with pytest.raises(o.ObserverError,match='BRANCH_BASELINE_CHANGED'):controller.guard(push=True)
    assert not any('push' in args for args in controller.transports)


@pytest.mark.parametrize('mutate_existing',[False,True])
def test_new_completion_during_verification_is_append_only(repo,tmp_path,mutate_existing):
    folder,s=snapshot(tmp_path);second='channel-'+'d'*20;other_report='e'*64
    def verifier(_):
        if mutate_existing:s['tasks'][0]['report_sha256']='f'*64
        else:s['tasks'].append({'task_id':second,'selection_frozen':True,'test_evaluated':True,'report_sha256':other_report})
        return {'status':'PASS','failed_jobs':[]}
    def publisher(*_a,**_k):
        return {'reports':{JID:REPORT,second:other_report},'metric_rows':2,'monthly_rows':2}
    call=lambda:o.observe(options(repo,push=False,dry_run=True),snapshot_reader=lambda _:(folder,s),
        worker_reader=lambda *_:'RUNNING',verifier=verifier,publisher=publisher,
        git_factory=NetworklessGit,state_directory=tmp_path/'control')
    if mutate_existing:
        with pytest.raises(o.ObserverError,match='COMPLETED_REPORT_CHANGED_DURING_VERIFICATION'):call()
    else:
        result=call()
        assert result['completed_reports']==2 and result['verified_reports']==2 and result['pending_reports']==0
