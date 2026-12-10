"""Verify new TEST completions and publish only approved aggregate documents.

The observer never fits a model, changes a training worker, or commits raw rows,
weights, capabilities, configuration or verification files. Git publication is
opt-in, noninteractive, exact-path and non-force. All control state stays in the
private campaign directory, outside the repository.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import csv
from datetime import datetime, timezone
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import subprocess
import time

import psutil

from app.core.atomic_io import replace_with_retry
from app.core.publication_io import read_bytes as read_publication_bytes


VERSION = 'observation-campaign-observer-1'
REMOTE = 'ocean-ai'
REMOTE_URL = 'https://github.com/juno6379-hue/Ocean-AI.git'
FILES = (
    'docs/48_ALL_OBSERVATION_MODEL_PROGRESS.json',
    'docs/48_ALL_OBSERVATION_MODEL_METRICS.csv',
    'docs/48_ALL_OBSERVATION_MONTHLY_METRICS.csv',
    'docs/48_ALL_OBSERVATION_ITEM_INVENTORY.csv',
    'docs/current_status.json',
)
_ID = re.compile(r'abench-[0-9a-f]{24}')
_SHA = re.compile(r'[0-9a-f]{40}')
_HASH = re.compile(r'[0-9a-f]{64}')
_SHARD = re.compile(r'48_ALL_OBSERVATION_(MODEL|MONTHLY)_METRICS_[0-9]{4}\.csv')
_SECRET_VALUE = re.compile(r'(?:\bsk-[A-Za-z0-9_-]{16,}|\bgh[pousr]_[A-Za-z0-9]{16,}|\bgithub_pat_[A-Za-z0-9_]{16,}|\bprediction-lab-[A-Za-z0-9_-]{16,})')
_LOCAL_PATH = re.compile(r'(?<![A-Za-z0-9])(?:[A-Za-z]:[\\/]|file://|\\\\[^\\])')


class ObserverError(RuntimeError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def read(path):
    return json.loads(read_publication_bytes(path))


def save(path, value):
    path = Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    binary = json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode('utf8')
    temp = path.with_name(path.name+f'.{os.getpid()}.{time.time_ns()}.tmp')
    temp.write_bytes(binary);replace_with_retry(temp,path)


def _alive(pid, created):
    try:
        process = psutil.Process(pid)
        if abs(process.create_time()-created) > .001:
            return 'REUSED',None
        if not process.is_running() or process.status()==psutil.STATUS_ZOMBIE:
            return 'STOPPED',None
        return 'RUNNING',process
    except psutil.NoSuchProcess:
        return 'STOPPED',None
    except psutil.AccessDenied:
        raise ObserverError('PROCESS_IDENTITY_NOT_READABLE') from None


def check_worker(campaign_id, pid, created, snapshot):
    if snapshot.get('worker_pid')!=pid:
        raise ObserverError('WORKER_STATUS_IDENTITY_CHANGED')
    state,process = _alive(pid,created)
    complete = snapshot.get('phase')=='COMPLETE' and snapshot.get('status') in {'SUCCEEDED','PARTIAL'}
    if state=='REUSED':
        raise ObserverError('WORKER_PID_REUSED')
    if state=='STOPPED':
        if complete:
            return 'FINISHED'
        raise ObserverError('WORKER_STOPPED_BEFORE_COMPLETION')
    args = process.cmdline()
    if ('app.scripts.run_all_observation_benchmark' not in args or '--campaign-id' not in args
        or args.index('--campaign-id')+1>=len(args) or args[args.index('--campaign-id')+1]!=campaign_id):
        raise ObserverError('WORKER_COMMAND_SCOPE_MISMATCH')
    return 'FINISHED' if complete else 'RUNNING'


def campaign_snapshot(campaign_id):
    from app.services import all_observation_benchmark as benchmark
    folder = benchmark._folder(campaign_id)
    value = read(folder/'status.json')
    if value.get('benchmark_id')!=campaign_id or digest(folder/'plan.json')!=value.get('plan_sha256'):
        raise ObserverError('CAMPAIGN_PLAN_BINDING_CHANGED')
    plan = read(folder/'plan.json')
    if digest(folder/'environment.json')!=plan.get('environment_sha256'):
        raise ObserverError('CAMPAIGN_ENVIRONMENT_BINDING_CHANGED')
    value['_observer_environment_sha256'] = plan['environment_sha256']
    return folder,value


def completed_reports(snapshot):
    result = {}
    for job in snapshot.get('tasks',[]):
        if not job.get('test_evaluated'):
            continue
        if not job.get('selection_frozen') or not _HASH.fullmatch(str(job.get('report_sha256'))):
            raise ObserverError('COMPLETED_TEST_WITHOUT_FROZEN_BINDING')
        result[job['task_id']] = job['report_sha256']
    return result


def verify(campaign_id):
    from app.scripts.verify_observation_model_reports import verify_campaign
    return verify_campaign(campaign_id,max_jobs=1)


def publish(repo, campaign_id, *, dry_run=False):
    from app.scripts import publish_observation_model_reports as publication
    from app.services import all_observation_benchmark as benchmark,all_observation_data as data
    campaign = benchmark.get_campaign(campaign_id)
    inventory = data.public_catalog()
    if campaign['catalog_sha256']!=inventory['inventory_sha256']:
        raise ObserverError('PUBLICATION_INVENTORY_BINDING_CHANGED')
    publication.attach_training_bounds(campaign)
    summary,rows = publication.collect(campaign,inventory,data.ROOT)
    calendar = publication.calendar_rows(campaign,summary)
    if not dry_run:
        publication.write_publication(repo,summary,rows,inventory,calendar)
    verified = summary['independently_verified_test_channels']
    return dict(reports={job['job_id']:job['report_sha256'] for job in campaign['jobs']
                         if job['job_id'] in verified},metric_rows=len(rows),monthly_rows=len(calendar),
                documented=not dry_run)


def _sensitive(value):
    if isinstance(value,dict):
        for key,item in value.items():
            normalized = str(key).lower().replace('-','_')
            if normalized in {'token','lab_token','password','authorization','access_token','refresh_token','capability','secret'} or normalized.endswith('api_key'):
                raise ObserverError('SENSITIVE_KEY_IN_PUBLICATION')
            if normalized in {'predictions','source_rows','raw_rows','x_train','y_train','actual'} and isinstance(item,(list,dict)):
                raise ObserverError('RAW_VALUES_IN_PUBLICATION')
            if normalized.endswith('_json') and isinstance(item,str):
                _sensitive(json.loads(item))
            else:
                _sensitive(item)
    elif isinstance(value,list):
        for item in value:_sensitive(item)
    elif isinstance(value,str):
        if _SECRET_VALUE.search(value):raise ObserverError('SECRET_VALUE_IN_PUBLICATION')
        if _LOCAL_PATH.search(value):raise ObserverError('LOCAL_PATH_IN_PUBLICATION')


def allowed_files(repo):
    """Only the fixed aggregates and strictly bound publisher CSV manifest parts."""
    repo = Path(repo);summary = read(repo/FILES[0]);result = set(FILES)
    seen = set()
    for prefix,kind in [('metrics','MODEL'),('monthly_metrics','MONTHLY')]:
        manifest = summary.get(prefix+'_files')
        if manifest is None:continue  # Previous root publication before sharding.
        if not isinstance(manifest,list):raise ObserverError('CSV_MANIFEST_INVALID')
        # Once the producer declares active parts, an unlinked old base CSV is
        # historical and cannot be modified without a current manifest binding.
        result.discard('docs/48_ALL_OBSERVATION_'+kind+'_METRICS.csv')
        total = 0
        for index,part in enumerate(manifest,1):
            if not isinstance(part,dict) or set(part)!={'name','rows','sha256'}:
                raise ObserverError('CSV_MANIFEST_INVALID')
            name = part['name'];match = _SHARD.fullmatch(str(name))
            base = '48_ALL_OBSERVATION_'+kind+'_METRICS.csv'
            if (name!=base and (not match or match.group(1)!=kind)) or name in seen:
                raise ObserverError('CSV_MANIFEST_NAME_INVALID')
            expected = base if len(manifest)==1 else base.removesuffix('.csv')+f'_{index:04}.csv'
            if name!=expected:raise ObserverError('CSV_MANIFEST_NAME_INVALID')
            if type(part['rows']) is not int or not 0<part['rows']<=10000 or not _HASH.fullmatch(str(part['sha256'])):
                raise ObserverError('CSV_MANIFEST_BINDING_INVALID')
            seen.add(name);path = repo/'docs'/name
            if (not path.is_file() or path.is_symlink() or getattr(path,'is_junction',lambda:False)()
                or path.resolve().parent!=(repo/'docs').resolve() or digest(path)!=part['sha256']):
                raise ObserverError('CSV_MANIFEST_FILE_CHANGED')
            with path.open(encoding='utf-8-sig',newline='') as stream:
                count = sum(1 for _ in csv.DictReader(stream))
            if count!=part['rows']:raise ObserverError('CSV_MANIFEST_ROW_COUNT_CHANGED')
            total += count;result.add('docs/'+name)
        if summary.get(prefix+'_rows')!=total:raise ObserverError('CSV_MANIFEST_TOTAL_CHANGED')
        expected_csv = manifest[0]['name'] if len(manifest)==1 else None
        if summary.get(prefix+'_csv')!=expected_csv:raise ObserverError('CSV_MANIFEST_BASE_LINK_CHANGED')
    return result


def public_bytes(repo, paths):
    result = {}
    allowed = allowed_files(repo)
    for name in paths:
        if name not in allowed:
            raise ObserverError('PUBLICATION_PATH_NOT_ALLOWED')
        path = Path(repo)/name
        if not path.is_file() or path.is_symlink() or getattr(path,'is_junction',lambda:False)():
            raise ObserverError('PUBLICATION_FILE_MISSING_OR_REPARSE')
        if path.resolve().parent != (Path(repo)/'docs').resolve():
            raise ObserverError('PUBLICATION_PATH_ESCAPES_DOCS')
        binary = path.read_bytes()
        if len(binary)>90_000_000:
            raise ObserverError('PUBLICATION_FILE_EXCEEDS_OBSERVER_SIZE_BOUND')
        if name.endswith('.json'):
            value = json.loads(binary)
            _sensitive(value.get('all_observation_model_search',{}) if name.endswith('current_status.json') else value)
        else:
            reader = csv.DictReader(io.StringIO(binary.decode('utf-8-sig')))
            if set(reader.fieldnames or []) & {'actual','prediction','predictions','value_raw','obs_value','token','password'}:
                raise ObserverError('RAW_VALUES_IN_PUBLICATION')
            for row in reader:_sensitive(row)
        result[name] = binary
    return result


class GitPublication:
    """Exact remote and branch baseline, without modifying source or user index."""
    def __init__(self,repo):
        self.repo = Path(repo).resolve()
        self.expected_head = None
        self.branch = None
        self.baseline_head = None
        self.remote_head = None

    @staticmethod
    def environment():
        return dict(os.environ,GIT_TERMINAL_PROMPT='0',GCM_INTERACTIVE='Never',
                    GCM_GUI_PROMPT='false',GCM_MODAL_PROMPT='false',GIT_ASKPASS='',SSH_ASKPASS='')

    def call(self,args,*,allowed=(0,),binary=None):
        operation = 'push' if 'push' in args else args[0]
        try:
            response = subprocess.run(['git',*args],cwd=self.repo,env=self.environment(),input=binary,
                stdin=subprocess.DEVNULL if binary is None else None,capture_output=True,
                timeout=30,check=False)
        except subprocess.TimeoutExpired:
            raise ObserverError('GIT_'+operation.upper().replace('-','_')+'_TIMEOUT') from None
        if response.returncode not in allowed:
            # Git/credential-helper text can contain credentials. Store a code,
            # never stdout/stderr or full exception text in observer logs.
            error = response.stderr.decode('utf8',errors='replace').lower()
            if any(v in error for v in ('authentication','terminal prompts disabled','could not read username','credential')):
                raise ObserverError('GIT_AUTHENTICATION_UNAVAILABLE')
            raise ObserverError('GIT_'+operation.upper().replace('-','_')+'_FAILED')
        return response.stdout.decode('utf8',errors='strict')

    def head(self):
        value = self.call(['rev-parse','--verify','HEAD']).strip()
        if not _SHA.fullmatch(value):raise ObserverError('GIT_HEAD_INVALID')
        return value

    def identity(self):
        top = Path(self.call(['rev-parse','--show-toplevel']).strip()).resolve()
        if os.path.normcase(str(top))!=os.path.normcase(str(self.repo)):
            raise ObserverError('GIT_REPOSITORY_ROOT_MISMATCH')
        if not (self.repo/'docs/README.md').is_file() or not (self.repo/'ocean-ai-platform/backend').is_dir():
            raise ObserverError('EXPECTED_OCEAN_AI_REPOSITORY')
        if (self.repo/'docs').is_symlink() or getattr(self.repo/'docs','is_junction',lambda:False)():
            raise ObserverError('DOCS_REPARSE_REJECTED')
        branch = self.call(['symbolic-ref','--quiet','--short','HEAD']).strip()
        if not branch:raise ObserverError('DETACHED_HEAD_NOT_ALLOWED')
        urls = [self.call(['remote','get-url',*extra,'--all',REMOTE]).strip().splitlines() for extra in ([],['--push'])]
        if any(value not in ([REMOTE_URL],[REMOTE_URL.removesuffix('.git')]) for value in urls):
            raise ObserverError('GIT_REMOTE_NOT_EXACT_OCEAN_AI')
        return branch,self.head()

    def changes(self):
        values = self.call(['status','--porcelain=v1','-z','--untracked-files=all']).split('\0')
        result = {}
        for value in values:
            if not value:continue
            if len(value)<4 or value[2]!=' ':raise ObserverError('GIT_STATUS_FORMAT_INVALID')
            result[value[3:]] = value[:2]
        return result

    def clean(self):
        if self.changes():raise ObserverError('GIT_DIRTY_OR_STAGED_REVIEW_REQUIRED')

    def noninteractive(self):
        signing = self.call(['config','--bool','commit.gpgSign'],allowed=(0,1)).strip()
        if signing=='true':raise ObserverError('GIT_SIGNING_REQUIRES_MANUAL_PUBLICATION')
        hook = self.call(['config','--get','core.hooksPath'],allowed=(0,1)).strip()
        hooks = Path(hook) if hook else Path(self.call(['rev-parse','--git-path','hooks']).strip())
        if not hooks.is_absolute():hooks = self.repo/hooks
        for name in ('pre-commit','prepare-commit-msg','commit-msg','post-commit','pre-push'):
            if (hooks/name).exists():raise ObserverError('GIT_ACTIVE_HOOK_REQUIRES_MANUAL_PUBLICATION')

    def remote(self):
        lines = self.call(['ls-remote','--exit-code','--refs',REMOTE,'refs/heads/main']).strip().splitlines()
        if len(lines)!=1:
            raise ObserverError('GIT_REMOTE_MAIN_INVALID')
        parts = lines[0].split()
        if len(parts)!=2 or parts[1]!='refs/heads/main' or not _SHA.fullmatch(parts[0]):
            raise ObserverError('GIT_REMOTE_MAIN_INVALID')
        return parts[0]

    def start(self,*,push,expected_head=None,branch=None):
        actual_branch,actual_head = self.identity()
        if expected_head is not None and actual_head!=expected_head:raise ObserverError('GIT_HEAD_BASELINE_CHANGED')
        if branch is not None and actual_branch!=branch:raise ObserverError('GIT_BRANCH_BASELINE_CHANGED')
        self.expected_head = actual_head;self.baseline_head = actual_head;self.branch = actual_branch
        if push:
            self.clean();self.noninteractive();self.remote_head = self.remote()
            if self.remote_head!=actual_head:raise ObserverError('GIT_INITIAL_CODE_NOT_PUSHED_OR_REMOTE_CHANGED')
        return actual_head

    def guard(self,*,clean=False,push=False):
        branch,head = self.identity()
        if branch!=self.branch:raise ObserverError('GIT_BRANCH_BASELINE_CHANGED')
        if head!=self.expected_head:raise ObserverError('GIT_HEAD_BASELINE_CHANGED')
        if clean:self.clean()
        if push:
            self.noninteractive()
            if self.remote()!=self.expected_head:raise ObserverError('GIT_REMOTE_BASELINE_CHANGED')

    def seed(self,campaign_id):
        raw = self.call(['show','HEAD:'+FILES[0]],allowed=(0,128))
        if not raw:return {}
        value = json.loads(raw)
        if value.get('campaign_id')!=campaign_id:return {}
        verified = value.get('independently_verified_test_channels',{})
        result = {}
        for job in verified:
            hashes = {row['report_sha256'] for row in value.get('validation_selected_test_metrics',[]) if row['job_id']==job}
            if len(hashes)!=1 or not _HASH.fullmatch(next(iter(hashes))):
                raise ObserverError('TRACKED_PUBLICATION_BINDING_INVALID')
            result[job] = next(iter(hashes))
        return result

    def current_status_delta(self):
        old = json.loads(self.call(['show','HEAD:docs/current_status.json']))
        current = read(self.repo/'docs/current_status.json')
        allowed = {'as_of','scope','all_observation_model_search'}
        if {k:v for k,v in old.items() if k not in allowed}!={k:v for k,v in current.items() if k not in allowed}:
            raise ObserverError('CURRENT_STATUS_UNRELATED_DELTA')
        for key in allowed:
            if key in current:_sensitive(current[key])

    def commit_push(self,campaign_id,verified_count):
        self.guard(push=True)
        changes = self.changes()
        if not changes:return None
        allowed = allowed_files(self.repo)
        if set(changes)-allowed:raise ObserverError('GIT_FOREIGN_CHANGES_REVIEW_REQUIRED')
        if any(value not in {' M','??'} for value in changes.values()):raise ObserverError('GIT_STAGED_OR_NONMODIFICATION_REVIEW_REQUIRED')
        new = [name for name,value in changes.items() if value=='??']
        if any(name in FILES for name in new):raise ObserverError('FIXED_PUBLICATION_NOT_TRACKED_IN_BASELINE')
        paths = sorted(changes)
        self.current_status_delta()
        content = public_bytes(self.repo,paths)
        expected = {name:self.call(['hash-object','--stdin','--path='+name],binary=value).strip() for name,value in content.items()}
        self.guard(push=True)
        if any((self.repo/name).read_bytes()!=value for name,value in content.items()):
            raise ObserverError('GENERATED_PUBLICATION_CHANGED')
        if new:self.call(['add','--',*sorted(new)])
        parent = self.expected_head
        # --only names the exact aggregate paths and cannot accidentally include
        # another process's concurrently staged source changes.
        self.call(['commit','--only','-m',f'docs: update verified observation results {campaign_id} ({verified_count} channels)','--',*paths])
        head = self.head();self.expected_head = head
        parents = self.call(['rev-list','--parents','-n','1','HEAD']).strip().split()
        if parents!=[head,parent]:raise ObserverError('GIT_COMMIT_PARENT_CHANGED')
        changed = set(filter(None,self.call(['diff-tree','--no-commit-id','--name-only','-z','-r','HEAD']).split('\0')))
        if changed!=set(paths):raise ObserverError('GIT_COMMIT_PATHS_CHANGED')
        for name,blob in expected.items():
            if self.call(['rev-parse','HEAD:'+name]).strip()!=blob:raise ObserverError('GIT_COMMIT_CONTENT_CHANGED')
        self.clean()
        if self.remote()!=parent:raise ObserverError('GIT_REMOTE_CHANGED_BEFORE_PUSH')
        self.call(['-c','credential.username=juno6379-hue','-c','http.version=HTTP/1.1',
                   'push','--porcelain',REMOTE,'HEAD:main'])
        self.remote_head = self.remote()
        if self.remote_head!=head:raise ObserverError('GIT_REMOTE_SHA_VERIFICATION_FAILED')
        return head


@contextmanager
def observer_lock(directory):
    directory.mkdir(parents=True,exist_ok=True);path = directory/'observer.lock'
    identity = dict(pid=os.getpid(),create_time=psutil.Process().create_time())
    # The OS holds the lock for this descriptor's lifetime and releases it on
    # process death. No stale-file rename/delete can steal a newly claimed lock.
    stream = path.open('a+b')
    if path.stat().st_size==0:stream.write(b'\0');stream.flush()
    stream.seek(0)
    try:
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
    except (OSError,BlockingIOError):
        stream.close()
        raise ObserverError('OBSERVER_ALREADY_RUNNING') from None
    try:
        save(directory/'observer-owner.json',dict(identity,started_at=now()))
        yield
    finally:
        try:save(directory/'observer-owner.json',dict(identity,stopped_at=now()))
        finally:
            if os.name=='nt':
                stream.seek(0);msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
            else:fcntl.flock(stream.fileno(),fcntl.LOCK_UN)
            stream.close()


def observe(options,*,snapshot_reader=None,worker_reader=None,verifier=None,publisher=None,
            git_factory=None,sleeper=None,state_directory=None,max_cycles=None):
    snapshot_reader = snapshot_reader or campaign_snapshot;worker_reader = worker_reader or check_worker
    verifier = verifier or verify;publisher = publisher or publish;sleeper = sleeper or time.sleep
    git = (git_factory or GitPublication)(options.repo)
    folder,snapshot = snapshot_reader(options.campaign_id)
    directory = Path(state_directory or folder/'observer')
    if directory.resolve().is_relative_to(Path(options.repo).resolve()):
        raise ObserverError('OBSERVER_STATE_MUST_STAY_OUTSIDE_GIT')
    directory.mkdir(parents=True,exist_ok=True)
    state_path = directory/('dry-run-'+str(time.time_ns())+'.json' if options.dry_run else 'state.json')
    state = read(state_path) if state_path.exists() else dict(schema_version=VERSION,campaign_id=options.campaign_id,
        worker_pid=options.worker_pid,worker_create_time=options.worker_create_time,created_at=now(),documented_reports={},
        plan_sha256=snapshot['plan_sha256'],environment_sha256=snapshot['_observer_environment_sha256'],state_file=state_path.name)
    if state.get('campaign_id')!=options.campaign_id or state.get('worker_pid')!=options.worker_pid or state.get('worker_create_time')!=options.worker_create_time:
        raise ObserverError('OBSERVER_STATE_IDENTITY_CHANGED')
    with observer_lock(directory):
        try:
            worker_reader(options.campaign_id,options.worker_pid,options.worker_create_time,snapshot)
            git.start(push=options.push,expected_head=state.get('expected_head'),branch=state.get('branch'))
            state.update(baseline_head=state.get('baseline_head',git.baseline_head),expected_head=git.expected_head,branch=git.branch)
            if not state['documented_reports']:
                state['documented_reports'] = git.seed(options.campaign_id)
            cycles = 0
            while True:
                folder,snapshot = snapshot_reader(options.campaign_id)
                if snapshot.get('plan_sha256')!=state['plan_sha256'] or snapshot.get('_observer_environment_sha256')!=state['environment_sha256']:
                    raise ObserverError('OBSERVER_FROZEN_DEPENDENCIES_CHANGED')
                worker = worker_reader(options.campaign_id,options.worker_pid,options.worker_create_time,snapshot)
                completed = completed_reports(snapshot)
                if any(completed.get(key)!=value for key,value in state['documented_reports'].items()):
                    raise ObserverError('PUBLISHED_REPORT_CHANGED_OR_REMOVED')
                new = set(completed)-set(state['documented_reports'])
                final = worker=='FINISHED'
                state.update(status='OBSERVING',updated_at=now(),completed_reports=len(completed),pending_reports=len(new),worker_state=worker)
                if new or final:
                    git.guard(clean=not options.dry_run,push=options.push)
                    try:
                        proof = verifier(options.campaign_id)
                    except Exception as error:
                        if getattr(error,'code',None)!='VERIFIER_LEASE_BUSY':raise
                        state.update(status='WAITING_FOR_INDEPENDENT_VERIFIER_LOCK',updated_at=now())
                        save(state_path,state);cycles+=1
                        if options.once or (max_cycles is not None and cycles>=max_cycles):return state
                        sleeper(options.interval_seconds)
                        continue
                    if proof.get('status')!='PASS' or proof.get('failed_jobs'):
                        raise ObserverError('INDEPENDENT_MODEL_VERIFICATION_FAILED')
                    outcome = publisher(options.repo,options.campaign_id,dry_run=options.dry_run)
                    reports = outcome['reports']
                    # The producer remains active while independent replay and
                    # aggregation run. Permit appended completions, never a
                    # removed/replaced completed report or changed dependency.
                    _,latest = snapshot_reader(options.campaign_id)
                    if latest.get('plan_sha256')!=state['plan_sha256'] or latest.get('_observer_environment_sha256')!=state['environment_sha256']:
                        raise ObserverError('OBSERVER_FROZEN_DEPENDENCIES_CHANGED')
                    worker = worker_reader(options.campaign_id,options.worker_pid,options.worker_create_time,latest)
                    latest_completed = completed_reports(latest)
                    if any(latest_completed.get(key)!=value for key,value in completed.items()):
                        raise ObserverError('COMPLETED_REPORT_CHANGED_DURING_VERIFICATION')
                    completed = latest_completed;final = worker=='FINISHED'
                    state.update(completed_reports=len(completed),worker_state=worker)
                    if any(completed.get(key)!=value for key,value in reports.items()):
                        raise ObserverError('PUBLISHER_REPORT_BINDING_CHANGED')
                    if new and not (set(reports)-set(state['documented_reports'])):
                        raise ObserverError('VERIFIER_NO_FORWARD_PROGRESS')
                    state.update(verified_reports=len(reports),metric_rows=outcome['metric_rows'],monthly_rows=outcome['monthly_rows'])
                    if options.dry_run:
                        state.update(status='DRY_RUN_VERIFIED_NO_REPOSITORY_OR_GIT_WRITES',would_document_reports=reports)
                    else:
                        git.current_status_delta()
                        public_bytes(options.repo,allowed_files(options.repo))
                        if options.push:
                            commit = git.commit_push(options.campaign_id,len(reports))
                            state.update(last_commit=commit or state.get('last_commit'),remote_verified_head=git.remote_head)
                        state['documented_reports'] = reports
                        state.update(status='PUBLISHED_AND_PUSHED' if options.push else 'DOCUMENTED_LOCALLY_NO_GIT')
                    state.update(expected_head=git.expected_head,last_publication_at=now())
                    new = set(completed)-set(reports)
                    state['pending_reports'] = len(new)
                save(state_path,state)
                cycles += 1
                if final and not new:
                    state.update(status='COMPLETE_FINAL_PUBLICATION',finished_at=now());save(state_path,state)
                    return state
                if options.once or (max_cycles is not None and cycles>=max_cycles):
                    return state
                sleeper(options.interval_seconds)
        except Exception as error:
            state.update(status='BLOCKED_OBSERVER_TRAINING_UNCHANGED',error_code=error.code if isinstance(error,ObserverError) else 'OBSERVER_'+type(error).__name__.upper(),
                         expected_head=git.expected_head,updated_at=now(),training_process_modified=False)
            state['error_context']={'exception_type':type(error).__name__,'errno':getattr(error,'errno',None),'winerror':getattr(error,'winerror',None)}
            save(state_path,state)
            if isinstance(error,ObserverError):raise
            raise ObserverError(state['error_code']) from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--campaign-id',required=True)
    parser.add_argument('--worker-pid',required=True,type=int)
    parser.add_argument('--worker-create-time',required=True,type=float)
    parser.add_argument('--repo',required=True,type=Path)
    parser.add_argument('--interval-seconds',required=True,type=float)
    parser.add_argument('--push',action='store_true')
    parser.add_argument('--once',action='store_true')
    parser.add_argument('--dry-run',action='store_true')
    options = parser.parse_args()
    if (not _ID.fullmatch(options.campaign_id) or options.worker_pid<=0 or not math.isfinite(options.worker_create_time)
        or options.worker_create_time<=0 or not math.isfinite(options.interval_seconds) or not 1<=options.interval_seconds<=3600
        or options.dry_run and (options.push or not options.once)):
        parser.error('Invalid scoped observer identity/interval or dry-run flags; dry-run requires --once and forbids --push.')
    for name in ('OMP_NUM_THREADS','MKL_NUM_THREADS','OPENBLAS_NUM_THREADS','NUMEXPR_NUM_THREADS'):os.environ[name]='1'
    from app.core.atomic_io import install_os_replace_retry
    install_os_replace_retry()
    try:
        value = observe(options)
        print(json.dumps({key:value.get(key) for key in ('status','campaign_id','completed_reports','verified_reports','last_commit','remote_verified_head','state_file')},sort_keys=True))
    except Exception as error:
        code = error.code if isinstance(error,ObserverError) else 'OBSERVER_'+type(error).__name__.upper()
        print(json.dumps(dict(status='BLOCKED_OBSERVER_TRAINING_UNCHANGED',code=code)),flush=True)
        raise SystemExit(1) from None


if __name__=='__main__':main()
