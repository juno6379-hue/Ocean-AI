"""Synthetic, isolated verification contracts; no actual observation/TEST reads."""
from copy import deepcopy
from datetime import datetime, timedelta
import gzip
import hashlib
import json
import os
from pathlib import Path

import numpy as np
import pytest

from app.scripts import verify_observation_model_reports as v
from app.services import all_observation_benchmark as b


def write(path, value):
    path.write_bytes(v.canonical(value))
    return v._sha(path)


def build(tmp_path, monkeypatch, count=1):
    evidence = tmp_path/'source-evidence';(evidence/'hourly-series').mkdir(parents=True)
    output = tmp_path/'benchmarks';receipts=tmp_path/'receipts'
    source=tmp_path/'explicit-synthetic-source.bin';source.write_bytes(b'SYNTHETIC ONLY, NOT OBSERVATIONS')
    choices=[dict(choice_id=hex(i+1)[2:].zfill(64),source='SYNTHETIC_TEST_ONLY',station='FIXTURE_'+str(i),
        item='WATER_TEMP',grain={},unit=None,clock_basis='NATIVE_UNCONFIRMED',
        representation='SCALAR',scalar_forecast_eligible=True) for i in range(count)]
    window=dict(start='2024-01-01 00:00:00',train_end='2024-02-01 00:00:00',
        validation_end='2024-03-01 00:00:00',end='2024-04-01 00:00:00')
    def load(choice,start,end,requested):
        policy=dict(cadence_fit='TRAIN_CLOCKS_ONLY',identity=dict(choice_id=choice['choice_id'],
            train_start=window['start'],train_end=window['train_end']),native_cadence_seconds=3600,
            minimum_unique_finite_clocks=1)
        policy['policy_sha256']=v.digest(policy)
        rows=[];stamp=datetime.fromisoformat(start);last=datetime.fromisoformat(end)
        while stamp<last:
            hour=int((stamp-datetime(2024,1,1)).total_seconds()/3600)
            value=float(np.sin(hour/17)+hour/3000)
            refs=[dict(file_index=0,first_parquet_row_number=hour,last_parquet_row_number=hour,matching_raw_rows=1)]
            identity=dict(choice_id=choice['choice_id'],sampling_policy_sha256=policy['policy_sha256'],
                hour_end=stamp.isoformat(),source_refs=refs,mean_value=value)
            rows.append(dict(row_id=v.digest(identity),observed_at_native=stamp.isoformat(),value=value,
                source_refs=refs,unique_finite_observations=1,matching_raw_rows=1))
            stamp+=timedelta(hours=1)
        packet=dict(choice=choice,rows=rows,files=[dict(file_index=0,path=str(source),sha256=v._sha(source))],
            selection={'start':start,'end':end},sampling_policy=policy,
            aggregation={'method':'COMPLETED_HOUR_MEAN','label':'HOUR_END'},
            source_qc_interpreted=False,source_units_approved=False,physical_sensor_validity_approved=False)
        packet['dataset_sha256']=v.digest(packet)
        path=evidence/'hourly-series'/(packet['dataset_sha256']+'.json.gz')
        path.write_bytes(gzip.compress(v.canonical(packet),mtime=0))
        packet['lineage_manifest']=dict(path=str(path),sha256=v._sha(path))
        return packet
    producer=Path(b.__file__).parents[1]/'ml/prediction_adapters.py'
    monkeypatch.setattr(b,'_environment',lambda:dict(kernel_sha256={'prediction_adapters.py':v._sha(producer)},libraries={}))
    monkeypatch.setattr(b,'_load',load)
    request=dict(purpose='IMPLEMENTATION_SMOKE_ONLY',choices=[dict(choice_id=c['choice_id'],**window) for c in choices],
        model_ids=['Persistence','Ridge'],minimum_train_months=1,minimum_validation_months=1,
        minimum_test_months=1,lookback_steps=24,horizons_minutes=[60,360,1440],origin_stride_minutes=360)
    campaign=b.create_benchmark(request,root=output,catalog={'catalog_sha256':'a'*64,'choices':choices})
    identifier=campaign['benchmark_id'];b.run_benchmark(identifier,root=output)
    plan=v._read(output/identifier/'plan.json')
    return dict(root=output,receipts=receipts,lineage=evidence/'hourly-series',id=identifier,plan=plan,
        folder=output/identifier/plan['channels'][0]['task_id'])


@pytest.fixture
def fixture(tmp_path,monkeypatch):
    return build(tmp_path,monkeypatch)


def verify(fixture, **options):
    return v.verify_campaign(fixture['id'],campaign_root=fixture['root'],receipt_root=fixture['receipts'],
                            lineage_root=fixture['lineage'],**options)


def report_rehash(fixture, report):
    state=v._read(fixture['folder']/'status.json')
    state['report_sha256']=write(fixture['folder']/'report.json',report)
    write(fixture['folder']/'status.json',state)


def context(fixture):
    folder=fixture['folder'];state=v._read(folder/'status.json')
    checker=v.Verifier(folder,fixture['plan']['channels'][0],fixture['plan'],fixture['receipts'],fixture['lineage'])
    _,_,snapshots=checker.chain(state)
    sources,_=checker.source(snapshots['pretest'],datetime(2024,3,1))
    return checker,snapshots['pretest'],sources


def test_actual_loader_replay_arithmetic_publication_schema_and_no_fit(fixture,monkeypatch):
    from app.ml.prediction_adapters import PredictionAdapter
    monkeypatch.setattr(PredictionAdapter,'fit',lambda *_a,**_k:pytest.fail('Verifier must never fit'))
    result=verify(fixture)
    assert result['status']=='PASS' and result['new_verified_jobs']==1 and not result['failed_jobs']
    entry=result['verified_jobs'][0];receipt=v._read(entry['receipt_path'])
    assert receipt['status']==v.SUCCESS and receipt['actual_model_artifact_reloads']==8
    assert receipt['test_opened'] and receipt['selector_verified'] and receipt['model_fits']==0
    assert len(receipt['models'])==len(receipt['test_models'])==4
    assert receipt['verification_implementation']['same_frozen_adapter_loader']
    assert not receipt['verification_implementation']['original_parquet_aggregation_repeated']
    assert all(m['fresh_replay_max_absolute_difference']==0 for m in receipt['models'])


def test_completed_matching_receipt_reuse_rechecks_hashes_without_loading(fixture,monkeypatch):
    first=verify(fixture);path=Path(first['verified_jobs'][0]['receipt_path']);before=path.read_bytes()
    from app.ml.prediction_adapters import PredictionAdapter
    monkeypatch.setattr(PredictionAdapter,'load_artifact',lambda *_a,**_k:pytest.fail('Hash-bound receipt must reuse'))
    again=verify(fixture)
    assert again['new_verified_jobs']==0 and again['verified_jobs'][0]['reused'] is True
    assert path.read_bytes()==before
    artifact=next((fixture['folder']/'candidates').glob('*/model.artifact'));artifact.write_bytes(artifact.read_bytes()+b'tamper')
    failed=verify(fixture)
    assert failed['status']=='FAILED' and failed['failed_jobs'][0]['code']=='DEPENDENCY_HASH_MISMATCH'


def test_incomplete_test_is_never_opened(fixture,monkeypatch):
    status=v._read(fixture['folder']/'status.json');status.update(test_evaluated=False,selection_frozen=False)
    write(fixture['folder']/'status.json',status);original=v._read
    def guarded(path):
        assert Path(path).parent.name!='test' and Path(path).name!='report.json'
        return original(path)
    monkeypatch.setattr(v,'_read',guarded)
    result=verify(fixture)
    assert result['status']=='PASS' and not result['verified_jobs'] and result['skipped_incomplete_jobs']==1


def test_max_jobs_bounds_new_replays_not_matching_cached_receipts(tmp_path,monkeypatch):
    fixture=build(tmp_path,monkeypatch,count=2)
    first=verify(fixture,max_jobs=1)
    assert first['new_verified_jobs']==1 and first['pending_completed_jobs']==1
    second=verify(fixture,max_jobs=1)
    assert second['new_verified_jobs']==1 and second['pending_completed_jobs']==0
    assert len(second['verified_jobs'])==2 and sum(r['reused'] for r in second['verified_jobs'])==1


def test_receipt_destination_is_independent_of_authorized_source_lineage_root(fixture,tmp_path):
    other=tmp_path/'another-evidence-output'
    result=v.verify_campaign(fixture['id'],campaign_root=fixture['root'],receipt_root=other,lineage_root=fixture['lineage'])
    assert result['status']=='PASS' and Path(result['verified_jobs'][0]['receipt_path']).parent==other
    bad=v.verify_campaign(fixture['id'],campaign_root=fixture['root'],receipt_root=tmp_path/'bad',lineage_root=tmp_path/'unrelated')
    assert bad['status']=='FAILED' and bad['failed_jobs'][0]['code']=='PATH_OUTSIDE_AUTHORIZED_ROOT'


def test_self_consistent_wrong_test_metric_is_recalculated_not_trusted(fixture):
    report=v._read(fixture['folder']/'report.json');report['candidates'][0]['test']['mae']+=10
    report_rehash(fixture,report);result=verify(fixture)
    assert result['status']=='FAILED' and result['failed_jobs'][0]['code']=='METRIC_MISMATCH'
    assert not list(fixture['receipts'].glob('independent-actual-model-validation-*'))


def test_self_consistent_wrong_validation_selector_is_rejected(fixture):
    folder=fixture['folder'];selector=v._read(folder/'selector.json');report=v._read(folder/'report.json')
    old=(folder/'selector.json').stat()
    current=selector['selected_by_horizon']['60']
    selector['selected_by_horizon']['60']=next(m['candidate_id'] for m in report['candidates'] if m['candidate_id']!=current)
    report['selected_by_horizon']=deepcopy(selector['selected_by_horizon'])
    selector_sha=write(folder/'selector.json',selector);os.utime(folder/'selector.json',ns=(old.st_atime_ns,old.st_mtime_ns))
    report['selector_sha256']=selector_sha;report_rehash(fixture,report)
    state=v._read(folder/'status.json');state['selector_sha256']=selector_sha;write(folder/'status.json',state)
    result=verify(fixture)
    assert result['status']=='FAILED' and result['failed_jobs'][0]['code']=='VALIDATION_HORIZON_SELECTION_MISMATCH'


@pytest.mark.parametrize('change,code',[
    ('early_feature','FEATURE_PRECEDES_FROZEN_TRAIN_START'),
    ('old_season','SEASONAL_NOT_MOST_RECENT_EXACT_CAUSAL_PERIOD')])
def test_independent_feature_and_exact_seasonal_chronology(fixture,change,code):
    checker,snapshot,sources=context(fixture);name='TRAIN' if change=='early_feature' else 'VALIDATION'
    descriptor=snapshot['splits'][name];path=fixture['folder']/'pretest'/descriptor['membership']['name']
    membership=v._read(path)
    if change=='early_feature':membership['rows'][0]['feature_times'][0]='2023-12-31 23:00:00'
    else:
        clock=datetime.fromisoformat(membership['rows'][0]['seasonal_times'][0])-timedelta(days=1)
        membership['rows'][0]['seasonal_times'][0]=clock.isoformat(sep=' ')
    membership['membership_sha256']=v.digest(membership['rows']);write(path,membership)
    with pytest.raises(v.VerificationError,match=code):checker.split(name,snapshot,sources)


def test_performance_cherry_picked_common_origin_subset_is_rejected(fixture):
    checker,snapshot,sources=context(fixture);descriptor=snapshot['splits']['TRAIN'];directory=fixture['folder']/'pretest'
    path=directory/descriptor['arrays']['name']
    with np.load(path,allow_pickle=False) as saved:arrays={k:saved[k][1:] for k in saved.files}
    np.savez_compressed(path,**arrays);descriptor['arrays']['sha256']=v._sha(path);descriptor['rows']-=1
    membership_path=directory/descriptor['membership']['name'];membership=v._read(membership_path)
    membership['rows']=membership['rows'][1:];membership['membership_sha256']=v.digest(membership['rows']);write(membership_path,membership)
    with pytest.raises(v.VerificationError,match='COMMON_ELIGIBLE_ORIGIN_POPULATION_MISMATCH'):
        checker.split('TRAIN',snapshot,sources)


def test_wrong_existing_receipt_cannot_be_silently_replaced(fixture):
    first=verify(fixture);path=Path(first['verified_jobs'][0]['receipt_path']);receipt=v._read(path)
    receipt['models'][0]['artifact_sha256']='0'*64;write(path,receipt)
    failed=verify(fixture)
    assert failed['status']=='FAILED' and failed['failed_jobs'][0]['code']=='EXISTING_RECEIPT_MODEL_BINDING_MISMATCH'
    assert v._read(path)['models'][0]['artifact_sha256']=='0'*64


def test_non_scalar_cannot_be_certified_as_scalar_even_with_matching_model_files(fixture):
    checker=v.Verifier(fixture['folder'],deepcopy(fixture['plan']['channels'][0]),fixture['plan'],
                       fixture['receipts'],fixture['lineage'])
    checker.channel['choice'].update(representation='CIRCULAR_DEGREES',scalar_forecast_eligible=False)
    with pytest.raises(v.VerificationError,match='SCALAR_SOURCE_CONTRACT_REQUIRED'):
        checker.chain(v._read(fixture['folder']/'status.json'))


def test_kernel_lease_busy_and_released_without_deleting_canonical_lock(tmp_path):
    cid='abench-'+'a'*24
    with v._lease(tmp_path,cid):
        with pytest.raises(v.VerificationBusy,match='VERIFIER_LEASE_BUSY'):
            with v._lease(tmp_path,cid):pytest.fail('Double lease')
    assert (tmp_path/('.verify-'+cid+'.lock')).exists()
    with v._lease(tmp_path,cid):pass


def test_cli_failure_is_nonzero_and_has_bounded_diagnostic(fixture,capsys):
    report=v._read(fixture['folder']/'report.json');report['candidates'][0]['test']['bias']+=2;report_rehash(fixture,report)
    code=v.main(['--campaign',fixture['id'],'--campaign-root',str(fixture['root']),
        '--receipt-root',str(fixture['receipts']),'--lineage-root',str(fixture['lineage']),'--max-jobs','1'])
    assert code==1 and json.loads(capsys.readouterr().out)['status']=='FAILED'
    diagnostic=next(fixture['receipts'].glob('verification-diagnostic-*.json'))
    assert set(v._read(diagnostic))=={'status','campaign_id','job_id','code'}
    assert not list(fixture['receipts'].glob('*.tmp'))


@pytest.mark.parametrize('identifier,budget',[('../escape',1),('abench-'+'a'*24,True),('abench-'+'a'*24,0)])
def test_invalid_scope_and_budget_fail_before_writes(tmp_path,identifier,budget):
    with pytest.raises(v.VerificationError):v.verify_campaign(identifier,receipt_root=tmp_path/'absent',max_jobs=budget)
    assert not (tmp_path/'absent').exists()
