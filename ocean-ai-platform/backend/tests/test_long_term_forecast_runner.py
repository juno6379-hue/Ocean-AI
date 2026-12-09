"""Synthetic orchestration contracts; never real-source study outcomes."""
from pathlib import Path
import copy,json,os,sys,types
import platform
import numpy as np
import pytest

from app.services import long_term_forecast_runner as runner
from app.services import long_term_forecast_study as service


def _campaign(monkeypatch,tmp_path):
    monkeypatch.setattr(service,'ROOT',tmp_path)
    policy=dict(train_start='2003-01-01 00:00:00',train_end='2016-01-01 00:00:00',
        validation_start='2016-01-01 00:00:00',validation_end='2017-01-01 00:00:00',
        test_start='2017-01-01 00:00:00',test_end='2020-01-01 00:00:00',target_support_end='2020-01-31 00:00:00')
    value=service.register_request(['DT_0001'],inventory_sha256='a'*64,preparation_policy=policy)
    return value['study_id'],service._folder(value['study_id'])


def arrays():
    origins=np.array(['2016-02-01 00:00:00','2016-02-02 00:00:00'])
    target=np.asarray(origins,dtype='datetime64[s]')[:,None]+np.array([7,14,30],dtype='timedelta64[D]')
    return dict(origin_times=origins,target_times=target.astype(str),pair_ids=np.array(['unit-1','unit-2']),
        station_ids=np.array(['DT_0001','DT_0001']),actual=np.array([[1.,2.,3.],[4.,5.,6.]]),
        prediction=np.array([[1.1,2.2,3.3],[4.1,5.2,6.3]]))


def test_full_grid_counts_deduplication_and_global_experiment_keys():
    grid=runner.experiment_grid()
    assert len(grid)==531 and len({s['experiment_key'] for s in grid})==531
    baseline=[s for s in grid if s['family'] in {'Persistence','SeasonalNaive','Harmonic'}]
    assert len(baseline)==3
    assert all(s['mode']=='LOCAL' and s['lookback_hours']==6 and s['features']=='UNIVARIATE' and s['target_mode']=='DIRECT' for s in baseline)
    assert all('DT_' not in s['experiment_key'] for s in grid)


def test_actual_comparison_reader_accepts_atomic_arrays_baseline_reuse(monkeypatch,tmp_path):
    study,folder=_campaign(monkeypatch,tmp_path)
    data=arrays();grid=runner.experiment_grid()
    baseline=next(s for s in grid if s['family']=='Persistence')
    runner._publish_views(folder,baseline,data,'b'*64,'VALIDATION')
    first=json.loads((folder/'comparisons'/'index.json').read_bytes())
    oldfiles={v['file']['name']:(folder/'comparisons'/v['file']['name']).read_bytes() for v in first['payload']['views']}
    learned=next(s for s in grid if s['family']=='Ridge' and s['features']=='MULTIVARIATE')
    data['prediction']+=.25
    runner._publish_views(folder,learned,data,'c'*64,'VALIDATION')
    catalog=service.comparison_catalog(study)
    view=next(v for v in catalog['comparison_views'] if v['features']=='MULTIVARIATE' and v['horizon_days']==7)
    assert {m['family'] for m in view['models']}=={'Persistence','Ridge'}
    assert all((folder/'comparisons'/name).read_bytes()==binary for name,binary in oldfiles.items())
    monkeypatch.setattr(service.lab,'_session',lambda lab,token:None)
    result=service.compare('unit','memory-token',study,view['view_id'],catalog['comparison_index_sha256'],
        view['file_sha256'],[m['experiment_key'] for m in view['models']])
    assert result['split']=='VALIDATION' and result['returned_rows']==2
    assert result['rows'][0]['actual']==1.
    assert set(result['rows'][0]['predictions'])=={baseline['experiment_key'],learned['experiment_key']}
    index=(folder/'comparisons'/'index.json').read_bytes()
    runner._publish_views(folder,learned,data,'c'*64,'VALIDATION')
    assert (folder/'comparisons'/'index.json').read_bytes()==index


def test_test_graph_publication_is_impossible_without_immutable_selector(monkeypatch,tmp_path):
    study,folder=_campaign(monkeypatch,tmp_path)
    with pytest.raises(ValueError,match='FROZEN_SELECTOR'):
        runner._publish_views(folder,runner.experiment_grid()[0],arrays(),'b'*64,'TEST')
    assert not (folder/'comparisons'/'index.json').exists()


def test_comparison_masks_cannot_change_to_make_model_look_better(monkeypatch,tmp_path):
    study,folder=_campaign(monkeypatch,tmp_path)
    grid=runner.experiment_grid();first=next(s for s in grid if s['family']=='Ridge')
    second=next(s for s in grid if s['family']=='Ridge' and s['parameters']!={"alpha":.1})
    runner._publish_views(folder,first,arrays(),'b'*64,'VALIDATION')
    changed=arrays();changed['actual'][0,0]=999
    with pytest.raises(ValueError,match='POPULATION_CHANGED'):
        runner._publish_views(folder,second,changed,'c'*64,'VALIDATION')


def test_exclusive_live_worker_lock_and_stale_owner_preservation(monkeypatch,tmp_path):
    lock=runner._acquire_lock(tmp_path)
    assert lock.read_text()==str(os.getpid())
    with pytest.raises(ValueError,match='RUNNING'):runner._acquire_lock(tmp_path)
    lock.unlink();lock.write_text('99999999')
    monkeypatch.setattr(runner,'_pid_alive',lambda pid:False)
    acquired=runner._acquire_lock(tmp_path)
    assert acquired.read_text()==str(os.getpid())
    assert len(list(tmp_path.glob('runner-stale-*.lock')))==1


def _unit_execution(monkeypatch,tmp_path,two=False,count=None):
    study,folder=_campaign(monkeypatch,tmp_path/'campaigns')
    policy=dict(train_start='2003-01-01 00:00:00',train_end='2016-01-01 00:00:00',
        validation_end='2017-01-01 00:00:00',test_origin_end='2020-01-01 00:00:00',target_tail_end='2020-01-31 00:00:00',
        min_month_coverage=.8,min_train_months=120,min_hour_samples=30)
    plan={'policy':policy};plan['plan_sha256']=runner.data.digest(plan)
    path=tmp_path/'unit-preparation.json';runner._save(path,plan)
    grid=[s for s in runner.experiment_grid() if s['family']=='Ridge' and s['mode']=='LOCAL'
        and s['features']=='UNIVARIATE' and s['lookback_hours']==6 and s['target_mode']=='DIRECT'][:count or (2 if two else 1)]
    jobs=[runner._job(plan,s,['DT_0001']) for s in grid]
    for job in jobs:job['config']['source']='UNIT_TEST_SYNTHETIC'
    p={'horizon_hours':[168,336,720],'experiment_specs':[{k:v for k,v in s.items() if k!='candidate'} for s in grid]}
    frozen=dict(jobs=jobs,experiments=grid,protocol=p,source_blocked_station_count=0,
        training_readiness={'DT_0001':{'unit_test_only':True}},source_identities={'DT_0001':{
            'station_code':'DT_0001','item_code':'TIDE_LEVEL_OTT','source_type':'OBSERVATION_EXPORT_SQL_MIN'}})
    def freeze(*args):
        service.update(study,status='READY',data_complete=True,total_jobs=len(jobs))
        return frozen
    monkeypatch.setattr(runner,'freeze_matrix',freeze)
    events=[]
    def build(plan,stations,root,spec,split):
        events.append(('OPEN',tuple(split)))
        phases=list(split);xs=[];ys=[];origins=[];targets=[];membership=[];splits={k:[] for k in ['TRAIN','VALIDATION','TEST']}
        for phase in phases:
            start={'TRAIN':'2004-01-01','VALIDATION':'2016-02-01','TEST':'2017-02-01'}[phase]
            for i in range(32):
                origin=np.datetime64(start)+np.timedelta64(i,'D');index=len(xs)
                xs.append(np.arange(6)/10+i/100);ys.append([i/100+.1,i/100+.2,i/100+.3])
                origins.append(str(origin)+' 00:00:00');targets.append((origin+np.array([7,14,30],dtype='timedelta64[D]')).astype(str))
                targets[-1]=[t+' 00:00:00' for t in targets[-1]]
                membership.append({'pair_id':phase+'-'+str(i)});splits[phase].append(index)
        count=len(xs)
        return dict(x=np.array(xs),y=np.array(ys),origin_times=origins,target_times=targets,
            station_ids=['DT_0001']*count,membership=membership,splits=splits,seasonal_x=np.array(ys),
            harmonic_times=[],harmonic_values=np.array([]),harmonic_station_ids=[])
    monkeypatch.setattr(runner,'_build',build)
    def selector(packets,protocol):
        events.append(('SELECTOR',len(packets)))
        assert all(p['split']=='VALIDATION' for p in packets)
        body={'unit_test_only':True,'test_outcomes_used':False}
        return {**body,'selector_sha256':runner.evaluation.digest(body)}
    def evaluate(packets,selector,protocol):
        events.append(('TEST_EVALUATION',len(packets)))
        assert (folder/'selector.json').exists() and all(p['split']=='TEST' for p in packets)
        return {'unit_test_only':True,'test_evaluated':True}
    monkeypatch.setattr(runner.evaluation,'freeze_validation_selection',selector)
    monkeypatch.setattr(runner.evaluation,'evaluate_test',evaluate)
    metrics=types.ModuleType('app.services.long_term_forecast_metrics')
    def publish(study_id,report,protocol):
        current=service.get(study_id)
        assert current.get('test_evaluated') is not True
        assert current['data_complete'] is True and current['completed_jobs']==current['total_jobs'] and current['failed_jobs']==0
        assert (folder/'selector.json').exists() and (folder/'report.json').exists()
        assert events[-1][0]=='TEST_EVALUATION'
        return dict(report_sha256=runner._hash(folder/'report.json'),
            selector_sha256=runner._hash(folder/'selector.json'),manifest_sha256='a'*64)
    metrics.publish_evaluation=publish
    monkeypatch.setitem(sys.modules,'app.services.long_term_forecast_metrics',metrics)
    return study,folder,path,events,jobs


def test_end_to_end_worker_opens_test_only_after_finished_validation_and_selector(monkeypatch,tmp_path):
    study,folder,path,events,jobs=_unit_execution(monkeypatch,tmp_path)
    value=runner.run_campaign(study,path,tmp_path)
    assert value['status']=='SUCCEEDED' and value['test_evaluated'] is True
    assert events==[('OPEN',('TRAIN','VALIDATION')),('SELECTOR',3),('OPEN',('TEST',)),('TEST_EVALUATION',3)]
    catalog=service.comparison_catalog(study)
    assert {v['split'] for v in catalog['comparison_views']}=={'VALIDATION','TEST'}
    receipt=json.loads((folder/'jobs'/jobs[0]['job_id']/'status.json').read_bytes())
    assert receipt['fresh_checkpoint_reload_verified'] is True
    assert receipt['test_opened_after_selector_sha256']==runner._hash(folder/'selector.json')


def test_one_fit_failure_does_not_stop_other_job_or_open_test(monkeypatch,tmp_path):
    study,folder,path,events,jobs=_unit_execution(monkeypatch,tmp_path,two=True)
    actual=runner.run_candidate_job
    def fit(job,*args,**kwargs):
        if job['job_id']==jobs[0]['job_id']:raise ValueError('UNIT_TEST_EXPLICIT_FAILURE')
        return actual(job,*args,**kwargs)
    monkeypatch.setattr(runner,'run_candidate_job',fit)
    value=runner.run_campaign(study,path,tmp_path)
    assert value['status']=='PARTIAL' and value['completed_jobs']==1 and value['failed_jobs']==1
    assert value['test_evaluated'] is False and not (folder/'selector.json').exists()
    assert all(event==('OPEN',('TRAIN','VALIDATION')) for event in events)


def test_batch_limit_preserves_pending_and_keeps_test_closed(monkeypatch,tmp_path):
    study,folder,path,events,jobs=_unit_execution(monkeypatch,tmp_path,two=True)
    value=runner.run_campaign(study,path,tmp_path,max_jobs=1)
    assert value['status']=='RUNNING' and value['completed_jobs']==1 and value['job_counts']['PENDING']==1
    assert not (folder/'selector.json').exists()
    assert events==[('OPEN',('TRAIN','VALIDATION'))]


def test_source_ready_local_pipeline_never_freezes_pooled_universe_or_test(monkeypatch,tmp_path):
    study,folder,path,events,jobs=_unit_execution(monkeypatch,tmp_path)
    plan=json.loads(path.read_bytes())
    readiness=dict(complete=False,plan_sha256=plan['plan_sha256'],stations=[{
        'station_code':'DT_0001','readiness_status':'READY','item_code':'TIDE_LEVEL_OTT'}])
    runner._save(tmp_path/'all-station-readiness.json',readiness)
    monkeypatch.setattr(runner,'_preflight',lambda *args:({'unit_test_only':True},[]))
    monkeypatch.setattr(runner,'freeze_matrix',lambda *args:pytest.fail('Global source universe cannot be frozen early'))
    value=runner.run_campaign(study,path,tmp_path,max_jobs=1,local_pipeline=True)
    assert value['status']=='PREPARING_DATA' and value['completed_jobs']==1
    assert value['total_jobs'] is None and value['selection_frozen'] is False and value['test_evaluated'] is False
    assert value['current_job']['scope']=='LOCAL'
    assert not (folder/'selector.json').exists()
    assert not (folder/'execution-matrix.json').exists()
    assert all(e==('OPEN',('TRAIN','VALIDATION')) for e in events)


def test_resume_environment_guard_preserves_kernel_and_library_versions(tmp_path):
    base=Path(runner.__file__).resolve().parents[2]
    relative='app/ml/long_term_forecasters.py'
    receipt=dict(schema_version='long-term-execution-environment-1',python_version=platform.python_version(),
        kernel_sources=[dict(relative=relative,sha256=runner._hash(base/relative))],libraries=[])
    runner._save(tmp_path/'execution-environment.json',receipt)
    runner._verify_execution_environment(tmp_path)
    receipt['kernel_sources'][0]['sha256']='0'*64
    runner._save(tmp_path/'execution-environment.json',receipt)
    with pytest.raises(ValueError,match='KERNEL_VERSION_DRIFT'):runner._verify_execution_environment(tmp_path)
    receipt['kernel_sources']=[];receipt['libraries']=[{'package':'numpy','version':'different'}]
    runner._save(tmp_path/'execution-environment.json',receipt)
    with pytest.raises(ValueError,match='LIBRARY_VERSION_DRIFT'):runner._verify_execution_environment(tmp_path)


def test_family_coverage_priority_changes_only_order_not_job_id_or_scientific_grid():
    plan={'plan_sha256':'a'*64,'policy':dict(train_start='2003-01-01 00:00:00',train_end='2016-01-01 00:00:00',validation_end='2017-01-01 00:00:00')}
    sources={'DT_0001':{'source_sha256s':['b'*64]},'DT_0003':{'source_sha256s':['c'*64]}}
    grid=runner.experiment_grid();jobs=runner._scheduled_local_jobs(plan,sources,grid)
    assert len(jobs)==534 and len({job['job_id'] for _,job in jobs})==534
    assert [spec['family'] for spec,_ in jobs[:12]]==service.FAMILIES
    assert all(job['stations']==['DT_0001'] for _,job in jobs[:12])
    assert all(spec['features']=='UNIVARIATE' and spec['lookback_hours']==6 and spec['target_mode']=='DIRECT' for spec,_ in jobs[:12])
    assert next(spec for spec,_ in jobs[:12] if spec['family']=='Ridge')['parameters']=={'alpha':1.}
    expected={runner._job(plan,s,[code],{code:sources[code]})['job_id'] for s in grid if s['mode']=='LOCAL' for code in sources}
    assert {job['job_id'] for _,job in jobs}==expected


def test_control_request_stops_after_committed_job_with_no_test_or_epoch_loss(monkeypatch,tmp_path):
    study,folder,path,events,jobs=_unit_execution(monkeypatch,tmp_path)
    plan=json.loads(path.read_bytes());runner._save(tmp_path/'all-station-readiness.json',dict(complete=False,
        plan_sha256=plan['plan_sha256'],stations=[dict(station_code='DT_0001',readiness_status='READY')]))
    monkeypatch.setattr(runner,'_preflight',lambda *args:({'unit_test_only':True},[]))
    actual=runner.run_candidate_job
    def request_after_fit(*args,**kwargs):
        result=actual(*args,**kwargs)
        runner.request_stop(study)
        return result
    monkeypatch.setattr(runner,'run_candidate_job',request_after_fit)
    value=runner.run_campaign(study,path,tmp_path,local_pipeline=True)
    assert value['phase']=='CONTROLLED_STOP_PENDING_RESUME'
    statuses=[json.loads(p.read_bytes()) for p in (folder/'jobs').glob('*/status.json')]
    assert len(statuses)==1 and statuses[0]['status']=='SUCCEEDED'
    assert 'validation_axes' in statuses[0] and statuses[0]['fresh_checkpoint_reload_verified'] is True
    assert not (folder/'selector.json').exists() and not (folder/'runner-control.json').exists()
    assert len(list(folder.glob('runner-control-ack-*.json')))==1


def test_source_completion_at_job_boundary_returns_to_final_matrix_without_new_fit(monkeypatch,tmp_path):
    study,folder,path,events,jobs=_unit_execution(monkeypatch,tmp_path)
    plan=json.loads(path.read_bytes());latest=dict(complete=True,plan_sha256=plan['plan_sha256'],
        stations=[dict(station_code='DT_0001',readiness_status='READY')])
    runner._save(tmp_path/'all-station-readiness.json',latest)
    changed,at=runner._refresh_source_at_boundary(study,plan,tmp_path,{'DT_0001'},0,force=True)
    assert changed is True
    value=service.get(study)
    assert value['data_complete'] is True and value['phase']=='SOURCE_PREPARATION_COMPLETE_READY_FOR_GLOBAL_FREEZE'
    assert events==[] and not (folder/'selector.json').exists()


def test_new_ready_station_at_boundary_refreshes_source_scope_within_30s(monkeypatch,tmp_path):
    study,folder,path,events,jobs=_unit_execution(monkeypatch,tmp_path)
    plan=json.loads(path.read_bytes());latest=dict(complete=False,plan_sha256=plan['plan_sha256'],
        stations=[dict(station_code='DT_0001',readiness_status='READY')])
    runner._save(tmp_path/'all-station-readiness.json',latest)
    monkeypatch.setattr(runner.time,'monotonic',lambda:20.)
    changed,at=runner._refresh_source_at_boundary(study,plan,tmp_path,set(),1.)
    assert changed is False and at==1.
    monkeypatch.setattr(runner.time,'monotonic',lambda:31.)
    changed,at=runner._refresh_source_at_boundary(study,plan,tmp_path,set(),1.)
    assert changed is True and at==31.
    assert service.get(study)['phase']=='SOURCE_POPULATION_EXPANDED_RETURN_TO_CONTROL_LOOP'


def test_duplicate_code_diagnostic_is_frozen_without_merging_or_physical_independence_claim(tmp_path):
    folder=tmp_path/'campaign';folder.mkdir();root=tmp_path/'source';root.mkdir()
    diagnostic=dict(scope='TRAIN_CLOCKS_ONLY_NO_FORECAST_OR_TEST_METRICS',source_codes=['DT_0009','DT_0091'],
        physical_identity_conclusion='NOT_ESTABLISHED;NO_CODE_MERGE_OR_STUDY_POLICY_CHANGE')
    file=root/'potential-duplicate-series-diagnostic.json';runner._save(file,diagnostic)
    identity=runner._population_identity(folder,root,['DT_0009','DT_0091'])
    assert identity['source_code_entities']==2 and identity['physical_independence']=='UNVERIFIED'
    assert identity['macro_weight_basis']=='EQUAL_SOURCE_CODE_WEIGHT_NOT_INDEPENDENT_PHYSICAL_SITE'
    assert identity['code_merge_performed'] is False
    runner._verify_population_identity({'population_identity':identity},root)
    file.write_bytes(file.read_bytes()+b' ')
    with pytest.raises(ValueError,match='DIAGNOSTIC_CHANGED'):
        runner._verify_population_identity({'population_identity':identity},root)


def test_known_potential_duplicate_codes_require_train_only_evidence_before_pooling(tmp_path):
    folder=tmp_path/'campaign';folder.mkdir()
    with pytest.raises(ValueError,match='DIAGNOSTIC_REQUIRED'):
        runner._population_identity(folder,tmp_path,['DT_0009','DT_0091'])
    runner._save(tmp_path/'potential-duplicate-series-diagnostic.json',{'scope':'TEST_METRICS','source_codes':['DT_0009','DT_0091']})
    with pytest.raises(ValueError,match='TRAIN_ONLY'):
        runner._population_identity(folder,tmp_path,['DT_0009','DT_0091'])


def _prefit_fixture(monkeypatch,tmp_path):
    study,folder,path,events,jobs=_unit_execution(monkeypatch,tmp_path,count=3)
    candidate=jobs[2];spec={'lookback_hours':6,'features':'UNIVARIATE'}
    design=runner._build({},['DT_0001'],tmp_path,spec,('TRAIN','VALIDATION'))
    train=runner._subset(design,'TRAIN');val=runner._subset(design,'VALIDATION')
    status=runner.run_candidate_job(candidate,train,val,folder/'jobs')
    directory=folder/'jobs'/candidate['job_id']
    with np.load(directory/'validation-predictions.npz',allow_pickle=False) as saved:predicted=saved['prediction'].copy()
    status.update(validation_axes=runner._write_predictions(directory/'validation-axes.npz',val,predicted),
        train_target_max_time=max(map(str,train['target_times'].reshape(-1))))
    runner._save(directory/'status.json',status);events.clear()
    return study,folder,path,events,jobs,status


def test_global_progress_counts_committed_tail_jobs_before_their_loop_position(monkeypatch,tmp_path):
    study,folder,path,events,jobs,status=_prefit_fixture(monkeypatch,tmp_path)
    result=runner.run_campaign(study,path,tmp_path,max_jobs=1)
    assert result['completed_jobs']==2 and result['job_counts']['PENDING']==1
    assert result['selection_frozen'] is False and not (folder/'selector.json').exists()


def test_staged_prefit_adoption_checks_frozen_job_and_preserves_array_bytes(monkeypatch,tmp_path):
    study,folder,path,events,jobs,status=_prefit_fixture(monkeypatch,tmp_path)
    directory=folder/'jobs'/jobs[2]['job_id'];arrayfile=directory/status['validation_axes']['name']
    original=arrayfile.read_bytes();verified,values=runner._verify_committed_fit(directory,jobs[2])
    assert verified['artifact']==status['artifact'] and arrayfile.read_bytes()==original
    changed=copy.deepcopy(jobs[2]);changed['config']['source_snapshot_sha256']='0'*64
    with pytest.raises(ValueError,match='FROZEN_SPECIFICATION'):
        runner._verify_committed_fit(directory,changed)
    artifact=Path(status['artifact']['path']);manifest=json.loads(artifact.read_bytes())
    manifest['config']['source_snapshot_sha256']='0'*64;runner._save(artifact,manifest)
    status['artifact']['sha256']=runner._hash(artifact);runner._save(directory/'status.json',status)
    with pytest.raises(ValueError,match='SOURCE_OR_INPUT_CONFIG_CHANGED'):
        runner._verify_committed_fit(directory,jobs[2])


def test_parent_adopts_staged_curve_only_after_actual_validation_axis_and_replay(monkeypatch,tmp_path):
    study,folder,path,events,jobs,status=_prefit_fixture(monkeypatch,tmp_path)
    job=jobs[2];directory=folder/'jobs'/job['job_id'];plan=json.loads(path.read_bytes())
    experiment=next(s for s in runner.experiment_grid() if s['experiment_key']==job['experiment_key'])
    frozen=dict(matrix_sha256='f'*64,jobs=[job],experiments=[experiment],training_readiness={'DT_0001':{'unit_test_only':True}})
    proof=dict(binding=dict(job_id=job['job_id'],job_sha256=runner.data.digest(job),matrix_sha256='f'*64,
        preparation_plan_sha256=plan['plan_sha256'],source_snapshot_sha256=job['config']['source_snapshot_sha256']),
        numerical_settings_changed=False,artifact_bytes_changed=False,test_opened=False,index_or_selector_written=False,
        private_relocation_fresh_replay_verified=True,original_artifact_sha256=status['artifact']['sha256'],
        validation_axes_sha256=status['validation_axes']['sha256'])
    runner._save(directory/'prefit-publication.json',proof)
    before={p.name:p.read_bytes() for p in directory.iterdir() if p.is_file()}
    adopted=runner._adopt_staged_prefits(folder,frozen,plan,tmp_path)
    assert adopted==[job['job_id']]
    assert all((directory/name).read_bytes()==binary for name,binary in before.items())
    catalog=service.comparison_catalog(study)
    assert len(catalog['comparison_views'])==3 and all(v['split']=='VALIDATION' for v in catalog['comparison_views'])
    receipt=json.loads((folder/'prefit-adoptions'/(job['job_id']+'.json')).read_bytes())
    assert receipt['parent_fresh_replay_verified'] and receipt['actual_validation_source_axes_exact']
    assert runner._adopt_staged_prefits(folder,frozen,plan,tmp_path)==[]
