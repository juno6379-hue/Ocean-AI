"""Publication integrity fixtures; no reported values represent real training."""
import csv
import json
import pytest
from app.scripts import publish_fusion_model_reports as p


ID='fusion-'+'a'*24


def test_candidate_wall_time_is_not_reported_as_epoch_training_time():
    model=dict(elapsed_seconds=100,training_summary={'node_summaries':[
        {'training_summary':{'fit_seconds':20,'training_wall_seconds':12}},
        {'training_summary':{'fit_seconds':30,'training_wall_seconds':18}}]})
    assert p.training_times(model)==dict(candidate_elapsed_seconds=100,fit_call_seconds_sum=50,
        epoch_training_wall_seconds_sum=30)
    model['training_summary']['node_summaries'][1]['training_summary'].pop('training_wall_seconds')
    assert p.training_times(model)['epoch_training_wall_seconds_sum']is None


def save(path,value):
    path.write_text(json.dumps(value),encoding='utf-8')


def review_packet(tmp_path):
    c=dict(campaign_id=ID,report_sha256='b'*64,total_candidates=2)
    report=dict(models=[dict(artifacts=[{'sha256':'c'*64},{'sha256':'c'*64}]),dict(artifacts=[{'sha256':'d'*64}])])
    receipt=dict(status='PASS',campaign_id=ID,report_sha256='b'*64,selector_verified=True,
        metrics_verified=True,test_not_used_in_fit=True,model_count=2,planned_candidate_count=2,
        artifact_count=3,actual_fresh_reloads=3,artifact_sha256s=['c'*64,'c'*64,'d'*64])
    path=tmp_path/('independent-fusion-campaign-'+ID+'.json');save(path,receipt)
    return c,report,receipt,path


def test_missing_review_is_not_an_approval(tmp_path):
    assert p.reviewed(dict(campaign_id=ID),tmp_path) is None


def test_confidence_review_binds_the_exact_report_reliability_and_completed_contrasts(tmp_path):
    c={'campaign_id':ID,'report_sha256':'a'*64}
    assert p.reviewed_confidence(c,tmp_path,'b'*64)is None
    proof=dict(status='PASS',campaign_id=ID,report_sha256='a'*64,reliability_sha256='b'*64,
        stratified_verified=True,confidence_verified=True,contrasts_verified=True,
        contrast_result_sha256='c'*64,contrast_rows=576)
    path=tmp_path/('independent-fusion-confidence-http-'+ID+'.json');save(path,proof)
    assert p.reviewed_confidence(c,tmp_path,'b'*64)['contrast_rows']==576
    for key,value in [('report_sha256','f'*64),('reliability_sha256','f'*64),('confidence_verified',False),('contrasts_verified',False)]:
        changed={**proof,key:value};save(path,changed)
        with pytest.raises(ValueError,match='CONFIDENCE_REVIEW_BINDING'):p.reviewed_confidence(c,tmp_path,'b'*64)


@pytest.mark.parametrize('field,value',[
    ('report_sha256','f'*64),('test_not_used_in_fit',False),('status','PENDING'),
    ('model_count',1),('planned_candidate_count',3),('artifact_count',2),
    ('actual_fresh_reloads',2),('artifact_sha256s',['c'*64,'d'*64])])
def test_review_requires_exact_report_and_every_local_or_pooled_artifact(tmp_path,field,value):
    c,report,receipt,path=review_packet(tmp_path);receipt[field]=value;save(path,receipt)
    with pytest.raises(ValueError,match='REVIEW_'):p.reviewed(c,tmp_path,report)


def test_review_preserves_duplicate_model_artifact_digests(tmp_path):
    c,report,_,path=review_packet(tmp_path)
    assert p.reviewed(c,tmp_path,report)['sha256']==p.sha(path)


def test_unreviewed_closed_test_never_exports_scores(tmp_path,monkeypatch):
    save(tmp_path/'environment.json',{'python':'fixture','source_sha256':{}})
    c=dict(campaign_id=ID,test_evaluated=True,status='SUCCEEDED',dataset={},report_sha256='b'*64,
        environment_sha256=p.sha(tmp_path/'environment.json'))
    monkeypatch.setattr(p.benchmark,'list_campaigns',lambda **kw:{'campaigns':[c]})
    monkeypatch.setattr(p.benchmark,'get_campaign',lambda *a,**kw:c)
    monkeypatch.setattr(p.benchmark,'folder',lambda *a,**kw:tmp_path)
    monkeypatch.setattr(p.workspace,'reliability',lambda *a,**kw:pytest.fail('unreviewed TEST opened'))
    summary,models,stratified,confidence=p.collect(root=tmp_path,evidence=tmp_path)
    assert not models and not stratified and not confidence
    assert summary['independently_verified_campaigns']==0
    assert summary['cases'][0]['review_status']=='INDEPENDENT_REVIEW_PENDING_SCORES_NOT_PUBLISHED'


def test_mixed_scalar_circular_vector_columns_and_deterministic_shards(tmp_path,monkeypatch):
    monkeypatch.setattr(p,'MAX_ROWS',2)
    rows=[{'station':'S','bias':1},{'station':'D','circular_bias':2},{'station':'V','component_bias':[1,2]}]
    parts=p.csv_parts(tmp_path,'49_FUSION_MODEL_METRICS',rows)
    assert [r['rows'] for r in parts]==[2,1]
    for part in parts:
        path=tmp_path/part['name'];assert part['sha256']==p.sha(path)
        raw=path.read_bytes();assert raw.startswith(b'\xef\xbb\xbf') and b'\r\n' not in raw
        with path.open(encoding='utf-8-sig',newline='')as f:
            reader=csv.DictReader(f);assert reader.fieldnames==['station','bias','circular_bias','component_bias']
            assert len(list(reader))==part['rows']
    assert p.csv_parts(tmp_path,'49_FUSION_MODEL_METRICS',rows)==parts
    with pytest.raises(ValueError,match='FILENAME_INVALID'):p.csv_parts(tmp_path,'../secret',rows)


def test_publishing_preserves_old_campaign_history_and_operating_state(tmp_path,monkeypatch):
    (tmp_path/'ocean-ai-platform/backend').mkdir(parents=True);docs=tmp_path/'docs';docs.mkdir()
    (docs/'README.md').write_text('Ocean AI',encoding='utf-8')
    original=dict(legacy_long_running_campaign={'report_sha256':'e'*64},operational_registry_models=0)
    save(docs/'current_status.json',original)
    summary=dict(requested_campaigns=0,independently_verified_campaigns=0,as_of='fixture',cases=[])
    monkeypatch.setattr(p,'collect',lambda **kw:(summary,[],[],[]))
    result=p.publish(tmp_path,evidence=tmp_path/'empty-evidence')
    current=p.read(docs/'current_status.json')
    assert all(current[k]==v for k,v in original.items())
    assert current['fusion_typed_spatial_comparison']==result
    assert not list(docs.glob('*.csv'))
