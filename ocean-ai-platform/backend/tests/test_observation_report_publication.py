"""Synthetic publication safety contracts; no operational or actual TEST reads."""
from copy import deepcopy
import csv
import json
import pytest
import numpy as np
from app.scripts import publish_observation_model_reports as publish


@pytest.fixture
def evidence(tmp_path):
    metric=dict(horizon_minutes=60,count=48,mae=.125,rmse=.25,bias=-.0625,r2=.8,skill_vs_persistence=.5)
    model=dict(model_id='Ridge-fixture',family='Ridge',status='SUCCEEDED',parameters={'alpha':1},
        test={'per_horizon':[metric]},training_summary={},artifact_sha256='a'*64)
    job=dict(job_id='channel-'+'b'*20,test_evaluated=True,source='ISOLATED_FIXTURE',station='FIXTURE',item='SALINITY',
        grain={'depth_step':None},window=dict(start='2023-01-01',train_end='2025-01-01',validation_end='2026-01-01',end='2026-07-01'),
        split_counts={'TRAIN':1000,'VALIDATION':200,'TEST':48},models=[model],selected_by_horizon={'60':'Ridge-fixture'},
        report_sha256='c'*64,comparison_sha256='d'*64)
    campaign=dict(campaign_id='abench-'+'e'*24,phase='RUNNING',status='RUNNING',protocol={},protocol_sha256='f'*64,
        environment_sha256='a'*64,plan_sha256='b'*64,total_jobs=1,completed_jobs=1,blocked_jobs=0,failed_jobs=0,
        total_candidates=1,completed_candidates=1,failed_candidates=0,jobs=[job])
    inventory=dict(inventory_sha256='a'*64,inventory_scope='SYNTHETIC_TEST_ONLY',additional_source_scopes=[],
        summary={'channels':1},study_policy={},items=[])
    path=tmp_path/('independent-actual-model-validation-'+job['job_id']+'.json')
    receipt=dict(status='PASS_ACTUAL_FULL_FROZEN_MODEL_AND_TEST_REVALIDATION',campaign_id=campaign['campaign_id'],
        job_id=job['job_id'],test_opened=True,selector_verified=True,whole_report_sha256=job['report_sha256'],checks=10,
        models=[dict(candidate_id=model['model_id'],artifact_sha256=model['artifact_sha256'])])
    return campaign,inventory,path,receipt


def test_unreviewed_metrics_cannot_be_published(evidence,tmp_path):
    campaign,inventory,_,_=evidence
    summary,rows=publish.collect(campaign,inventory,tmp_path)
    assert rows==[] and summary['validation_selected_test_metrics']==[]
    assert summary['pending_independent_review'][0]['report_sha256']==campaign['jobs'][0]['report_sha256']


@pytest.mark.parametrize('mutate',[
    lambda r:r.update(whole_report_sha256='0'*64),lambda r:r.update(selector_verified=False),
    lambda r:r.update(test_opened=False),lambda r:r['models'][0].update(artifact_sha256='0'*64)])
def test_review_is_bound_to_exact_report_and_artifact(evidence,tmp_path,mutate):
    campaign,inventory,path,receipt=evidence;mutate(receipt);path.write_text(json.dumps(receipt))
    with pytest.raises(ValueError,match='BINDING_MISMATCH'):publish.collect(campaign,inventory,tmp_path)


def test_verified_publication_has_only_aggregate_metrics_and_preserves_status_history(evidence,tmp_path):
    campaign,inventory,path,receipt=evidence;path.write_text(json.dumps(receipt))
    summary,rows=publish.collect(campaign,inventory,tmp_path)
    assert rows[0]['mae']==.125 and rows[0]['validation_selected'] is True
    assert 'predictions' not in json.dumps(rows) and 'source_refs' not in json.dumps(rows)
    repo=tmp_path/'repo';docs=repo/'docs';docs.mkdir(parents=True)
    (repo/'ocean-ai-platform/backend').mkdir(parents=True)
    (docs/'README.md').write_text('fixture');(docs/'current_status.json').write_text('{"previous_release":{"preserved":true}}')
    publish.write_publication(repo,summary,rows,inventory)
    current=json.loads((docs/'current_status.json').read_bytes())
    assert current['previous_release']=={'preserved':True}
    assert current['all_observation_model_search']['progress']['completed_jobs']==1
    assert '"predictions"' not in (docs/'48_ALL_OBSERVATION_MODEL_PROGRESS.json').read_text(encoding='utf-8')
    assert '-0.0625' in (docs/'48_ALL_OBSERVATION_MODEL_METRICS.csv').read_text(encoding='utf-8-sig')


def test_empty_new_campaign_never_links_previous_campaign_scores(evidence,tmp_path):
    campaign,inventory,_,_=evidence;campaign=deepcopy(campaign);campaign['jobs']=[];campaign['completed_jobs']=0
    summary,rows=publish.collect(campaign,inventory,tmp_path)
    repo=tmp_path/'repo';docs=repo/'docs';docs.mkdir(parents=True)
    (repo/'ocean-ai-platform/backend').mkdir(parents=True)
    (docs/'README.md').write_text('fixture');(docs/'current_status.json').write_text('{}')
    old=docs/'48_ALL_OBSERVATION_MODEL_METRICS.csv';old.write_text('previous verified campaign')
    publish.write_publication(repo,summary,rows,inventory)
    assert summary['metrics_csv'] is None and old.read_text()=='previous verified campaign'
    assert not summary['validation_selected_test_metrics']
    assert summary['metrics_files']==summary['monthly_metrics_files']==[]


def test_large_publications_partition_all_rows_preserve_history_and_hash_committable_lf(evidence,tmp_path,monkeypatch):
    campaign,inventory,path,receipt=evidence;path.write_text(json.dumps(receipt))
    summary,rows=publish.collect(campaign,inventory,tmp_path)
    repo=tmp_path/'repo';docs=repo/'docs';docs.mkdir(parents=True)
    (repo/'ocean-ai-platform/backend').mkdir(parents=True)
    (docs/'README.md').write_text('fixture');(docs/'current_status.json').write_text('{}')
    old=docs/'48_ALL_OBSERVATION_MODEL_METRICS.csv';old.write_text('previous verified checkpoint')
    monkeypatch.setattr(publish,'MAX_CSV_ROWS',2)
    values=[dict(rows[0],fixture_id=i) for i in range(5)]
    publish.write_publication(repo,summary,values,inventory,calendar=values)
    assert summary['metrics_csv'] is summary['monthly_metrics_csv'] is None
    assert old.read_text()=='previous verified checkpoint'
    for key in ['metrics_files','monthly_metrics_files']:
        parts=summary[key];assert [r['rows'] for r in parts]==[2,2,1]
        restored=[]
        for record in parts:
            p=docs/record['name'];assert publish.sha(p)==record['sha256']
            assert b'\r\n' not in p.read_bytes()
            with p.open(encoding='utf-8-sig',newline='') as stream:restored.extend(csv.DictReader(stream))
        assert [int(r['fixture_id']) for r in restored]==list(range(5))


def test_publication_refuses_linked_csv_output(tmp_path):
    # Exercise the explicit refusal without requiring Windows symlink privileges.
    from unittest.mock import patch
    with patch('pathlib.Path.is_symlink',return_value=True):
        with pytest.raises(ValueError,match='REPARSE_REJECTED'):
            publish.write_csv_parts(tmp_path,'48_ALL_OBSERVATION_MODEL_METRICS.csv',[{'mae':1}])


@pytest.mark.parametrize('name',['../outside.csv','C:/outside.csv','arbitrary.csv'])
def test_csv_partition_cannot_choose_an_unrelated_output(tmp_path,name):
    with pytest.raises(ValueError,match='BASENAME_INVALID'):
        publish.write_csv_parts(tmp_path,name,[{'mae':1}])


@pytest.mark.parametrize('alter',['selection','metric','coverage','comparison'])
def test_changed_mutable_cache_cannot_substitute_for_the_frozen_report(evidence,tmp_path,monkeypatch,alter):
    campaign,_,_,_=evidence;job=campaign['jobs'][0]
    folder=tmp_path/campaign['campaign_id']/job['job_id'];folder.mkdir(parents=True)
    report=dict(choice={key:job.get(key) for key in ('choice_id','source','station','item','grain','unit','clock_basis','representation')},
        window=job['window'],selected_by_horizon=deepcopy(job['selected_by_horizon']),split_counts=job['split_counts'],
        split_coverage={'TRAIN':[{'qualified':True}]},comparison={'sha256':job['comparison_sha256']},
        candidates=[dict(candidate_id=job['models'][0]['model_id'],public_projection=deepcopy(job['models'][0]))])
    job['split_coverage']=deepcopy(report['split_coverage'])
    path=folder/'report.json';path.write_text(json.dumps(report));job['report_sha256']=publish.sha(path)
    monkeypatch.setattr(publish.benchmark,'_public_model',lambda row:row['public_projection'])
    if alter=='selection':job['selected_by_horizon']['60']='FOREIGN'
    elif alter=='metric':job['models'][0]['test']['per_horizon'][0]['mae']=999
    elif alter=='coverage':job['split_coverage']['TRAIN'][0]['qualified']=False
    else:job['comparison_sha256']='0'*64
    with pytest.raises(ValueError,match='CACHED_REPORT_'):publish.attach_training_bounds(campaign,tmp_path)


def test_monthly_statistics_preserve_null_undefined_metrics():
    value=publish.monthly_metrics(np.array([4.,4.]),np.array([4.,4.]),np.array([4.,4.]))
    assert value['r2'] is None and value['skill_vs_persistence'] is None
    assert value['mae']==value['rmse']==value['bias']==0.


@pytest.mark.parametrize('previous,expected',[(47,48),(49,49),(50,50)])
def test_background_scalar_publication_preserves_newer_fusion_scope_and_results(evidence,tmp_path,previous,expected):
    campaign,inventory,path,receipt=evidence;path.write_text(json.dumps(receipt))
    summary,rows=publish.collect(campaign,inventory,tmp_path)
    repo=tmp_path/'repo';docs=repo/'docs';docs.mkdir(parents=True)
    (repo/'ocean-ai-platform/backend').mkdir(parents=True)
    (docs/'README.md').write_text('fixture')
    fusion={'independently_verified_campaigns':5,'report_sha256':'a'*64}
    (docs/'current_status.json').write_text(json.dumps(dict(
        scope=f'repository docs/01 through docs/{previous} plus operations recovery appendix85',
        fusion_typed_spatial_comparison=fusion)))
    publish.write_publication(repo,summary,rows,inventory)
    current=json.loads((docs/'current_status.json').read_bytes())
    assert f'through docs/{expected}'in current['scope']
    assert current['fusion_typed_spatial_comparison']==fusion


def test_months_use_target_time_common_population_and_never_reselect_on_test(evidence,tmp_path):
    campaign,_,_,_=evidence;job=campaign['jobs'][0]
    folder=tmp_path/campaign['campaign_id']/job['job_id'];folder.mkdir(parents=True)
    actual=np.array([[1.],[3.],[4.],[8.]])
    baseline=actual+np.array([[2.],[2.],[4.],[4.]])
    ridge=actual+np.array([[1.],[-1.],[2.],[-2.]])
    predictions=np.stack([baseline,ridge],axis=1)
    targets=np.array([['2026-01-31 22:00:00'],['2026-01-31 23:00:00'],['2026-02-01 00:00:00'],['2026-02-01 01:00:00']])
    path=folder/'test-predictions.npz';np.savez_compressed(path,actual=actual,predictions=predictions,target_times=targets)
    report=dict(comparison={'name':path.name,'sha256':publish.sha(path)},protocol={'horizons_minutes':[60]},
        split_counts={'TEST':4},candidates=[dict(candidate_id='P',family='Persistence'),dict(candidate_id='R',family='Ridge')])
    (folder/'report.json').write_text(json.dumps(report));job['report_sha256']=publish.sha(folder/'report.json')
    job['selected_by_horizon']={'60':'P'}
    rows=publish.calendar_rows(campaign,{'independently_verified_test_channels':{job['job_id']:{}}},tmp_path)
    assert len(rows)==4 and {row['period'] for row in rows}=={'2026-01','2026-02'}
    r=[row for row in rows if row['family']=='Ridge'];assert [row['samples'] for row in r]==[2,2]
    assert [row['rmse'] for row in r]==[1,2] and all(row['bias']==0 and row['r2']==0 and row['skill_vs_persistence']==.5 for row in r)
    assert all(not row['validation_selected'] and not row['month_specific_selection'] for row in r)
