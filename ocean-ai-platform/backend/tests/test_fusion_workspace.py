"""Read-only view binding fixtures; no actual scores or operating writes."""
import json
from pathlib import Path
import pytest
from app.services import fusion_workspace as w
from app.services.prediction_lab import LabError


ID='fusion-'+'a'*24


def save(path,value):
    path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(value),encoding='utf-8')


def test_reconciliation_binds_metadata_without_opening_observations(tmp_path):
    from app.services.fusion_dataset import digest
    result=dict(schema_version='fusion-readiness-reconciliation-1',station_entity_count=1,
        records=[dict(station_code='EXACT_A',source_absence_scope='RECONCILED_CATALOG_ONLY_NOT_GLOBAL_SOURCE_ABSENCE')])
    result['reconciliation_sha256']=digest(result)
    save(tmp_path/'readiness-reconciliation.json',result)
    response=w.reconciliation(data_root=tmp_path)
    assert response['station_entity_count']==1
    assert response['markers']['operational_writes']==0
    result['records'][0]['station_code']='FOREIGN'
    save(tmp_path/'readiness-reconciliation.json',result)
    with pytest.raises(LabError,match='RECONCILIATION_CHANGED'):
        w.reconciliation(data_root=tmp_path)


@pytest.fixture
def packet(tmp_path):
    folder=tmp_path/ID;folder.mkdir()
    save(folder/'selector.json',{'selection_basis':'VALIDATION_ONLY'})
    (folder/'test-predictions.npz').write_bytes(b'ISOLATED_HASH_ONLY_FIXTURE_NOT_AN_ARRAY')
    selector_sha=w.sha(folder/'selector.json');comparison_sha=w.sha(folder/'test-predictions.npz')
    analysis=dict(station_ids=['EXACT_A','EXACT_B'],horizons_minutes=[60],target_kind='SCALAR',test_reselection=False)
    payload=dict(schema_version='fusion-reliability-1',dataset_id=ID,dataset_manifest_sha256='b'*64,
        selector_sha256=selector_sha,comparison_sha256=comparison_sha,report=analysis)
    report=dict(campaign_id=ID,dataset_id=ID,dataset_manifest_sha256='b'*64,selector_sha256=selector_sha,
        comparison={'name':'test-predictions.npz','sha256':comparison_sha},metadata={'node_ids':['EXACT_A','EXACT_B'],'horizons_minutes':[60],'target_type':'SCALAR'})
    def seal():
        save(folder/'reliability.json',payload);report['reliability_sha256']=w.sha(folder/'reliability.json')
        save(folder/'report.json',report)
        save(folder/'status.json',dict(report_sha256=w.sha(folder/'report.json'),test_evaluated=True,selection_frozen=True))
    seal();return folder,payload,report,seal


def test_reliability_view_binds_the_exact_frozen_report(packet,tmp_path):
    folder,_,_,_=packet
    result=w.reliability(ID,root=tmp_path)
    assert result['report_sha256']==w.sha(folder/'report.json')
    assert result['dataset_id']==ID and result['markers']['operational_writes']==0


@pytest.mark.parametrize('field,value',[('dataset_id','fusion-'+'f'*24),('dataset_manifest_sha256','e'*64),('selector_sha256','e'*64),('comparison_sha256','e'*64)])
def test_fully_hash_consistent_foreign_dataset_or_selector_still_rejected(packet,tmp_path,field,value):
    _,payload,_,seal=packet;payload[field]=value;seal()
    with pytest.raises(LabError,match='DATASET_OR_SELECTOR_BINDING'):w.reliability(ID,root=tmp_path)


@pytest.mark.parametrize('field,value',[('station_ids',['EXACT_B','EXACT_A']),('horizons_minutes',[360]),('target_kind','VECTOR'),('test_reselection',True)])
def test_foreign_population_cannot_be_presented_as_current_confidence(packet,tmp_path,field,value):
    _,payload,_,seal=packet;payload['report'][field]=value;seal()
    with pytest.raises(LabError,match='POPULATION_BINDING'):w.reliability(ID,root=tmp_path)


def test_unfinished_or_changed_artifacts_are_not_empty_success(packet,tmp_path):
    folder,_,_,_=packet
    save(folder/'status.json',dict(report_sha256='0'*64,test_evaluated=True,selection_frozen=True))
    with pytest.raises(LabError,match='REPORT_BINDING'):w.reliability(ID,root=tmp_path)
    save(folder/'status.json',dict(test_evaluated=False,selection_frozen=False))
    with pytest.raises(LabError,match='NOT_READY'):w.reliability(ID,root=tmp_path)


@pytest.mark.parametrize('name',['selector.json','test-predictions.npz'])
def test_confidence_refuses_changed_actual_selector_or_comparison_dependency(packet,tmp_path,name):
    folder,_,_,_=packet
    with (folder/name).open('ab') as stream:stream.write(b'CHANGED')
    with pytest.raises(LabError,match='SELECTOR_CHANGED|COMPARISON_CHANGED'):w.reliability(ID,root=tmp_path)


def test_context_lists_metadata_without_fitting_or_reading_observation_arrays(tmp_path,monkeypatch):
    import app.ml.fusion as models
    from app.services import fusion_dataset
    monkeypatch.setattr(models,'available_models',lambda:[])
    monkeypatch.setattr(fusion_dataset,'prepare_dataset',lambda *a,**k:pytest.fail('GET must not prepare data'))
    m=dict(dataset_id=ID,target_type='CIRCULAR',target_components=['sin','cos'],metadata=dict(node_ids=['A','B','C'],source_ids=['S']*3,feature_ids=['sin','cos']),
        spec=dict(target_item='CURRENT_DIRECT',window={},lookback_steps=24,horizons_minutes=[60]),
        splits={'TRAIN':{'rows':100,'coverage':[{'qualified':True}]}},clock_basis='NATIVE',physical_source_approved=False)
    save(tmp_path/ID/'manifest.json',m)
    original=(tmp_path/ID/'manifest.json').read_bytes()
    result=w.context(data_root=tmp_path)
    assert len(result['datasets'])==1 and result['datasets'][0]['test_materialized'] is False
    assert result['recovery']['status']=='NOT_PREPARED' and (tmp_path/ID/'manifest.json').read_bytes()==original
    assert not list(tmp_path.rglob('*.npz'))


@pytest.mark.parametrize('bad',['../outside','fusion-'+'a'*24+'/../outside','arbitrary'])
def test_reliability_rejects_unscoped_ids(tmp_path,bad):
    with pytest.raises(LabError,match='NOT_FOUND'):w.reliability(bad,root=tmp_path)
