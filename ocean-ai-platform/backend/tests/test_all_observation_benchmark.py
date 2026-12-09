"""Explicit synthetic protocol cases; these are not actual-source performance."""
from datetime import datetime, timedelta
import hashlib
import json

import numpy as np
import pytest

from app.services import all_observation_benchmark as b


def choice():
    return dict(choice_id='synthetic-water-temp',source='SYNTHETIC_TEST_ONLY',station='TEST_ONLY',
        item='WATER_TEMP',grain={},unit=None,clock_basis='NATIVE_UNCONFIRMED',
        representation='SCALAR',scalar_forecast_eligible=True)


def request():
    return dict(purpose='IMPLEMENTATION_SMOKE_ONLY',choices=[dict(choice_id=choice()['choice_id'],
        start='2024-01-01 00:00:00',train_end='2024-02-01 00:00:00',
        validation_end='2024-03-01 00:00:00',end='2024-04-01 00:00:00')],
        model_ids=['Persistence','Ridge'],minimum_train_months=1,minimum_validation_months=1,
        minimum_test_months=1,lookback_steps=24,horizons_minutes=[60,360,1440],origin_stride_minutes=360)


def catalog():
    return dict(catalog_sha256='a'*64,choices=[choice()])


def packet(source, start='2024-01-01 00:00:00',end='2024-04-01 00:00:00', *, test_delta=0):
    start,end=datetime.fromisoformat(start),datetime.fromisoformat(end)
    epoch=datetime(2024,1,1)
    rows=[]
    stamp=start
    while stamp<end:
        hour=int((stamp-epoch).total_seconds()/3600)
        value=float(np.sin(hour/17)+hour/3000+(test_delta if stamp>=datetime(2024,3,1) else 0))
        rows.append(dict(row_id='synthetic-'+str(hour),observed_at_native=stamp.isoformat(sep=' '),value=value))
        stamp+=timedelta(hours=1)
    return dict(choice=choice(),files=[dict(path=str(source),sha256=hashlib.sha256(source.read_bytes()).hexdigest())],
        rows=rows,sampling_policy={'cadence_basis':'SYNTHETIC_TRAIN_ONLY'},dataset_sha256='d'*64)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    source=tmp_path/'synthetic-hourly.txt';source.write_text('EXPLICIT SYNTHETIC PROTOCOL TEST, NOT ACTUAL OBSERVATIONS')
    loads=[]
    def load(c,start,end,window):
        loads.append((start,end))
        if datetime.fromisoformat(end)>datetime(2024,3,1):
            # The immutable selector and every successful candidate must exist first.
            folders=list(tmp_path.glob('output/abench-*/channel-*'))
            assert len(folders)==1 and (folders[0]/'selector.json').is_file()
            selector=json.loads((folders[0]/'selector.json').read_bytes())
            assert selector['selection_basis']=='VALIDATION_ONLY' and selector['test_used'] is False
        return packet(source,start,end)
    monkeypatch.setattr(b,'_load',load)
    root=tmp_path/'output'
    campaign=b.create_benchmark(request(),root=root,catalog=catalog())
    return source,root,campaign['benchmark_id'],loads


def test_real_ridge_lifecycle_selector_gate_and_exact_chart_metrics(setup):
    source,root,cid,loads=setup
    state=b.run_benchmark(cid,root=root)
    public=b.get_campaign(cid,root=root)
    assert state['status']=='SUCCEEDED' and public['completed_jobs']==1
    assert public['total_candidates']==4 and public['completed_candidates']==4
    assert len(loads)==2 and loads[0][1]=='2024-03-01 00:00:00'
    job=public['jobs'][0]
    assert job['split_counts']['TRAIN']>60 and job['split_counts']['VALIDATION']>30
    assert set(job['selected_by_horizon'])=={'60','360','1440'}
    models=[model['model_id'] for model in job['models']]
    chart=b.compare(cid,job['job_id'],job['report_sha256'],models,6,limit=17,root=root)
    full=b.compare(cid,job['job_id'],job['report_sha256'],models,6,limit=2000,root=root)
    assert chart['returned_rows']==17 and chart['total_rows']==full['returned_rows']
    assert chart['metrics']==full['metrics']
    assert chart['metrics_scope']=='ENTIRE_FIXED_SPLIT_POPULATION_NOT_DISPLAY_PAGE'
    assert chart['item']=='WATER_TEMP' and chart['unit'] is None and chart['grain']=={}
    for row in full['rows']:
        assert datetime.fromisoformat(row['target_time'])-datetime.fromisoformat(row['origin_time'])==timedelta(hours=6)
    for model in models:
        actual=np.array([row['actual'] for row in full['rows']])
        predicted=np.array([row['predictions'][model] for row in full['rows']])
        metric=next(value for value in full['metrics'] if value['model_id']==model)
        assert metric['mae']==pytest.approx(np.abs(predicted-actual).mean())
    public_text=json.dumps(public)
    assert str(source) not in public_text and 'token' not in public_text.lower()
    assert b.list_campaigns(root=root)['campaigns'][0]['campaign_id']==cid


def test_pause_then_resume_does_not_retrain_completed_artifacts(setup,monkeypatch):
    _,root,cid,loads=setup
    b.run_benchmark(cid,root=root,max_fits=1)
    public=b.get_campaign(cid,root=root)
    assert public['status']=='PAUSED' and public['completed_candidates']==1
    assert len(loads)==1 and not public['test_evaluated']
    model_file=next((root/cid).glob('channel-*/candidates/*/model.artifact'))
    binary=model_file.read_bytes();mtime=model_file.stat().st_mtime_ns
    from app.ml.prediction_adapters import PredictionAdapter
    original=PredictionAdapter.fit
    def fit(self,*args,**kwargs):
        assert self.model_id!='Persistence', 'A completed baseline must be resumed, not refitted'
        return original(self,*args,**kwargs)
    monkeypatch.setattr(PredictionAdapter,'fit',fit)
    b.run_benchmark(cid,root=root,max_fits=1)
    assert model_file.read_bytes()==binary and model_file.stat().st_mtime_ns==mtime
    # Resume budget counts new fits, rather than consuming budget for resumed candidates.
    assert b.get_campaign(cid,root=root)['completed_candidates']==2


def test_test_values_cannot_influence_selector_or_train_scaler(setup,monkeypatch):
    source,root,cid,_=setup
    b.run_benchmark(cid,root=root)
    public=b.get_campaign(cid,root=root);task=public['jobs'][0]['job_id']
    selector=(root/cid/task/'selector.json').read_bytes()
    from app.ml.prediction_adapters import PredictionAdapter
    model=next(model for model in public['jobs'][0]['models'] if model['family']=='Ridge')
    loaded=PredictionAdapter.load_artifact(root/cid/task/'candidates'/model['model_id']/'model.artifact',expected_sha256=model['artifact_sha256'])
    snapshot=np.load(root/cid/task/'pretest'/'train.npz',allow_pickle=False)
    np.testing.assert_array_equal(loaded.x_mean,snapshot['x'].mean(axis=0))
    altered=packet(source,'2024-02-29 00:00:00','2024-04-01 00:00:00',test_delta=100000)
    plan=json.loads((root/cid/'plan.json').read_bytes())
    tests,_=b.build_split(altered,plan['channels'][0],plan['protocol'],('TEST',),cadence_seconds=3600)
    assert tests['TEST']['y'].mean()>99900
    assert (root/cid/task/'selector.json').read_bytes()==selector
    assert loaded.y_mean.max()<10


def test_validation_graph_before_test_and_test_gate(setup):
    _,root,cid,_=setup
    b.run_benchmark(cid,root=root,max_fits=1)
    job=b.get_campaign(cid,root=root)['jobs'][0]
    result=b.compare(cid,job['job_id'],job['validation_snapshot_sha256'],None,1,split='VALIDATION',root=root)
    assert result['split']=='VALIDATION' and result['returned_rows']>30
    assert result['selected_model_id'] is None
    assert result['selection_basis']=='VALIDATION_NOT_FROZEN'
    with pytest.raises(b.BenchmarkError,match='TEST_NOT_READY'):
        b.compare(cid,job['job_id'],'0'*64,None,1,root=root)


@pytest.mark.parametrize('representation',['DIRECTION','VECTOR','GRID','PROFILE','NON_OBSERVATION'])
def test_non_scalar_never_runs_numeric_mae(setup,monkeypatch,representation):
    _,root,cid,_=setup
    # Create another frozen plan; never modify an existing plan's source semantics.
    other=catalog();other['choices'][0]['representation']=representation
    other['choices'][0]['scalar_forecast_eligible']=False
    created=b.create_benchmark(request(),root=root,catalog=other)
    monkeypatch.setattr(b,'_load',lambda *_:pytest.fail('Non-scalar source must not be loaded for scalar scoring'))
    b.run_benchmark(created['benchmark_id'],root=root)
    public=b.get_campaign(created['benchmark_id'],root=root)
    assert public['status']=='PARTIAL' and public['jobs'][0]['status']=='BLOCKED'
    assert not public['jobs'][0]['test_evaluated']


def test_build_split_preserves_conflicts_gaps_and_exact_boundaries(setup):
    source,root,cid,_=setup
    plan=json.loads((root/cid/'plan.json').read_bytes());channel=plan['channels'][0]
    p=packet(source,end='2024-03-01 00:00:00')
    duplicate=dict(p['rows'][200],row_id='synthetic-conflict',value=999)
    p['rows'].append(duplicate)
    p['rows']=[r for r in p['rows'] if r['row_id']!='synthetic-600']
    parts,meta=b.build_split(p,channel,plan['protocol'],('TRAIN','VALIDATION'))
    assert meta['exclusions']['conflicting_duplicate_clock']==2
    assert meta['exclusions']['missing_exact_clock_or_causal_seasonal']>0
    for split,data in parts.items():
        boundary=channel['window']['train_end' if split=='TRAIN' else 'validation_end']
        for row in data['membership']:
            assert max(row['feature_times'])<=row['origin_time']
            assert max(row['seasonal_times'])<=row['origin_time']
            assert max(row['target_times'])<boundary


def test_preselection_test_values_rejected_even_if_not_used(setup):
    source,root,cid,_=setup
    plan=json.loads((root/cid/'plan.json').read_bytes())
    with pytest.raises(b.BenchmarkError,match='PRESELECTION_PACKET_CONTAINS_TEST_VALUES'):
        b.build_split(packet(source),plan['channels'][0],plan['protocol'],('TRAIN','VALIDATION'))


def test_cadence_is_fit_on_train_clocks_only(setup):
    source,root,cid,_=setup
    plan=json.loads((root/cid/'plan.json').read_bytes())
    p=packet(source,end='2024-03-01 00:00:00')
    # Dense validation-only clocks must not alter training's one-hour grid.
    for i in range(4000):
        p['rows'].append(dict(row_id='synthetic-val-minute-'+str(i),value=.3,
            observed_at_native=(datetime(2024,2,1)+timedelta(minutes=i)).isoformat(sep=' ')))
    _,meta=b.build_split(p,plan['channels'][0],plan['protocol'],('TRAIN','VALIDATION'))
    assert meta['cadence_seconds']==3600


def test_coverage_minimum_blocks_before_any_fit(setup,monkeypatch):
    _,root,cid,_=setup
    req=request();req['minimum_train_months']=12
    other=b.create_benchmark(req,root=root,catalog=catalog())['benchmark_id']
    from app.ml.prediction_adapters import PredictionAdapter
    monkeypatch.setattr(PredictionAdapter,'fit',lambda *_:pytest.fail('Insufficient history must block before fitting'))
    b.run_benchmark(other,root=root)
    job=b.get_campaign(other,root=root)['jobs'][0]
    assert job['status']=='BLOCKED' and job['reason']=='INSUFFICIENT_TRAIN_QUALIFIED_MONTHS'


def test_stale_report_artifact_and_environment_rejected(setup,monkeypatch):
    _,root,cid,_=setup
    b.run_benchmark(cid,root=root,max_fits=1)
    model_file=next((root/cid).glob('channel-*/candidates/*/model.artifact'))
    model_file.write_bytes(model_file.read_bytes()+b'tamper')
    b.run_benchmark(cid,root=root)
    # Failed replay must not count as success or silently retrain the same job.
    assert not b.get_campaign(cid,root=root)['test_evaluated']
    original=b._environment
    monkeypatch.setattr(b,'_environment',lambda:{**original(),'unexpected_kernel':'tamper'})
    with pytest.raises(b.BenchmarkError,match='EXECUTION_ENVIRONMENT_CHANGED'):
        b.run_benchmark(cid,root=root)


@pytest.mark.parametrize('field,value',[('epochs',301),('lookback_steps',169),('seed',True),
    ('horizons_minutes',[1440,60]),('origin_stride_minutes',0),('purpose','TEN_YEAR_COMPLETE')])
def test_invalid_protocol_is_not_written(tmp_path,field,value):
    req=request();req[field]=value
    with pytest.raises(b.BenchmarkError):
        b.create_benchmark(req,root=tmp_path/'never-created',catalog=catalog())
    assert not (tmp_path/'never-created').exists()


def test_exact_source_hash_checked_before_fitting(setup,monkeypatch):
    source,root,cid,_=setup
    p=packet(source,end='2024-03-01 00:00:00')
    source.write_text('changed')
    monkeypatch.setattr(b,'_load',lambda *_:p)
    b.run_benchmark(cid,root=root)
    assert b.get_campaign(cid,root=root)['jobs'][0]['reason']=='SOURCE_FILE_CHANGED'


def test_failed_family_preserved_and_other_candidates_use_identical_population(setup):
    _,root,_,_=setup
    req=request();req['model_ids']=['Persistence','Ridge','HistGradientBoosting']
    req['parameters']={'HistGradientBoosting':{'max_iter':0}}
    cid=b.create_benchmark(req,root=root,catalog=catalog())['benchmark_id']
    b.run_benchmark(cid,root=root)
    job=b.get_campaign(cid,root=root)['jobs'][0]
    assert job['status']=='PARTIAL' and job['test_evaluated']
    failed=[model for model in job['models'] if model['status']=='FAILED']
    assert len(failed)==1 and failed[0]['family']=='HistGradientBoosting'
    folder=root/cid/job['job_id']
    report=json.loads((folder/'report.json').read_bytes())
    assert len({model['validation_membership_sha256'] for model in report['candidates']})==1
    assert len({model['test']['count'] for model in report['candidates']})==1
    selector=json.loads((folder/'selector.json').read_bytes())
    assert selector['blocked'][0]['family']=='HistGradientBoosting'
    assert all(value!='HistGradientBoosting' for value in selector['selected_by_horizon'].values())


@pytest.mark.parametrize('horizon,split,expected_error',[(2,'TEST','HORIZON_NOT_IN_FROZEN_PROTOCOL'),
    (True,'TEST','HORIZON_INVALID'),(1,'TRAIN','COMPARISON_SPLIT_INVALID')])
def test_chart_scope_cannot_be_changed_after_training(setup,horizon,split,expected_error):
    _,root,cid,_=setup
    b.run_benchmark(cid,root=root)
    job=b.get_campaign(cid,root=root)['jobs'][0]
    with pytest.raises(b.BenchmarkError,match=expected_error):
        b.compare(cid,job['job_id'],job['report_sha256'],None,horizon,split=split,root=root)


def test_stale_test_receipt_and_corrupt_comparison_rejected(setup):
    _,root,cid,_=setup
    b.run_benchmark(cid,root=root)
    job=b.get_campaign(cid,root=root)['jobs'][0]
    with pytest.raises(b.BenchmarkError,match='REPORT_REVISION_STALE'):
        b.compare(cid,job['job_id'],'e'*64,None,1,root=root)
    file=root/cid/job['job_id']/'test-predictions.npz'
    file.write_bytes(file.read_bytes()+b'changed')
    with pytest.raises(b.BenchmarkError,match='COMPARISON_HASH_CHANGED'):
        b.compare(cid,job['job_id'],job['report_sha256'],None,1,root=root)


def test_completed_hour_month_coverage_uses_original_bin_not_end_label():
    # Synthetic edge: Jan has exactly half its hourly bins, the last ends Feb1.
    start=datetime(2024,1,1);end=datetime(2024,2,1)
    hours=int((end-start).total_seconds()/3600)
    labels=[end-timedelta(hours=index) for index in range(hours//2)]
    clean={stamp:{'value':1,'row_ids':['synthetic']} for stamp in labels}
    bins=b._month_coverage(clean,start,end,3600,.5,bin_span_seconds=3600)
    points=b._month_coverage(clean,start,end,3600,.5)
    assert bins[0]['finite_unique_rows']==hours//2 and bins[0]['qualified']
    assert points[0]['finite_unique_rows']==hours//2-1 and not points[0]['qualified']


def test_disk_reserve_pauses_without_fitting_or_consuming_test(setup,monkeypatch):
    from types import SimpleNamespace
    _,root,cid,loads=setup
    monkeypatch.setattr(b.shutil,'disk_usage',lambda *_:SimpleNamespace(free=100))
    b.run_benchmark(cid,root=root)
    job=b.get_campaign(cid,root=root)['jobs'][0]
    assert job['status']=='PAUSED' and job['phase']=='RESOURCE_PAUSED'
    assert not job['selection_frozen'] and not job['test_evaluated'] and len(loads)==1


def test_actual_packets_require_verified_hourly_lineage_manifest(tmp_path):
    with pytest.raises(b.BenchmarkError,match='HOURLY_LINEAGE_MANIFEST_REQUIRED'):
        b._lineage({'choice':{'source':'ACTUAL_SOURCE'}})
    path=tmp_path/'synthetic-lineage.gz';path.write_bytes(b'explicit synthetic manifest')
    descriptor=dict(path=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    assert b._lineage({'lineage_manifest':descriptor})==descriptor
    path.write_bytes(b'tamper')
    with pytest.raises(b.BenchmarkError,match='HOURLY_LINEAGE_MANIFEST_CHANGED'):
        b._lineage({'lineage_manifest':descriptor})


def test_inventory_period_absence_is_blocked_in_initial_queue_without_raw_reads(tmp_path,monkeypatch):
    cat=catalog();cat['choices'][0]['months']=['2024-01']
    created=b.create_benchmark(request(),root=tmp_path,catalog=cat)
    public=b.get_campaign(created['benchmark_id'],root=tmp_path)
    job=public['jobs'][0]
    assert public['blocked_jobs']==1 and job['status']=='BLOCKED'
    assert job['reason']=='CATALOG_INSUFFICIENT_VALIDATION_MONTHS_REQUIRES_SEPARATE_PROTOCOL'
    assert all(model['status']=='BLOCKED' for model in job['models'])
    monkeypatch.setattr(b,'_load',lambda *_:pytest.fail('Metadata absence should not consume raw data'))
    b.run_benchmark(created['benchmark_id'],root=tmp_path)
    assert b.get_campaign(created['benchmark_id'],root=tmp_path)['status']=='PARTIAL'


def test_all_eighteen_available_family_presets_run_without_scalar_semantic_aliases(setup):
    from app.ml.prediction_adapters import available_models
    _,root,_,_=setup
    req=request();req['epochs']=50
    req['model_ids']=[row['id'] for row in available_models() if row['task']=='FORECASTING' and row['status']=='AVAILABLE']
    cid=b.create_benchmark(req,root=root,catalog=catalog())['benchmark_id']
    b.run_benchmark(cid,root=root)
    public=b.get_campaign(cid,root=root)
    assert public['completed_jobs']==1
    job=public['jobs'][0]
    failed=[row for row in job['models'] if row['status']!='SUCCEEDED']
    assert not failed, failed
    assert len({row['family'] for row in job['models']})==len(req['model_ids'])
    assert public['trained_candidates']==sum(row['family'] not in b._BASELINES for row in job['models'])
    for model in job['models']:
        manifest=root/cid/job['job_id']/'candidates'/model['model_id']/'model.artifact'
        import zipfile
        with zipfile.ZipFile(manifest) as envelope:
            metadata=json.loads(envelope.read('metadata.json'))
        assert metadata['config']['feature_names']==['WATER_TEMP']
        assert metadata['config']['target_feature_name']=='WATER_TEMP'
        assert metadata['config']['training_profile']=='SEASONAL_STUDY_V1'
        assert metadata['fit_summary']['preprocessing_fit'].startswith('TRAIN_ONLY')


def test_periodically_missing_hour_bins_are_not_compressed_into_coarser_lags(setup):
    source,root,cid,_=setup
    plan=json.loads((root/cid/'plan.json').read_bytes())
    p=packet(source,end='2024-03-01 00:00:00')
    p['aggregation']={'method':'COMPLETED_HOUR_MEAN','label':'HOUR_END'}
    p['rows']=[row for i,row in enumerate(p['rows']) if i%2==0]
    protocol=dict(plan['protocol'],horizons_minutes=[120,360,1440],minimum_month_fraction=.49)
    with pytest.raises(b.BenchmarkError,match='INSUFFICIENT_TRAIN_COMMON_ORIGINS'):
        b.build_split(p,plan['channels'][0],protocol,('TRAIN','VALIDATION'))


def test_source_cache_reuses_only_identical_path_stat_size_and_expected_sha(tmp_path,monkeypatch):
    path=tmp_path/'explicit-synthetic-cache.txt';path.write_bytes(b'original')
    sha=hashlib.sha256(path.read_bytes()).hexdigest();calls=[]
    original=b._hash
    def counted(p):
        calls.append(str(p));return original(p)
    monkeypatch.setattr(b,'_hash',counted)
    p={'files':[{'path':str(path),'sha256':sha}]}
    b._sources(p);b._sources(p)
    assert calls==[str(path)]
    path.write_bytes(b'changed-size')
    with pytest.raises(b.BenchmarkError,match='SOURCE_FILE_CHANGED'):
        b._sources(p)
    assert len(calls)==2
