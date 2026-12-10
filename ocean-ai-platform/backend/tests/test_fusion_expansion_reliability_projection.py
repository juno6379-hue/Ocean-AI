"""Synthetic immutable proof chains; never open observation arrays or fit."""
import copy
import hashlib
import json
from pathlib import Path

import pytest

from app.services import fusion_expansion_workspace as view
from app.services.prediction_lab import LabError, markers


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()


@pytest.fixture
def chain(tmp_path, monkeypatch):
    cid='fusion-'+'1'*24
    folder=tmp_path/cid;folder.mkdir()
    public=dict(campaign_id=cid,stage='CLASSICAL',case_id='fcase-'+'2'*24,expansion_id='fexp-'+'3'*24,
                test_evaluated=True,selection_frozen=True,dataset=dict(dataset_id='fdata-'+'4'*24,manifest_sha256='a'*64))
    selector=dict(case_id=public['case_id'],stage='CLASSICAL',dataset_id=public['dataset']['dataset_id'],
                  dataset_manifest_sha256='a'*64,selection_basis='VALIDATION_ONLY',all_candidates_closed=True,test_used=False)
    axis=folder/'test-axes.npz';axis.write_bytes(b'SYNTHETIC_HASH_CHAIN_BYTES_NOT_OBSERVATIONS')
    comparison=dict(name=axis.name,sha256=hashlib.sha256(axis.read_bytes()).hexdigest(),bytes=axis.stat().st_size,model_files=[])
    payload=dict(schema_version='fusion-reliability-1',dataset_id=public['dataset']['dataset_id'],dataset_manifest_sha256='a'*64,
                 selector_sha256=digest(selector),comparison_sha256=digest(comparison),report=dict(schema_version='SYNTHETIC_CONTRACT_ONLY'),markers=markers())
    report=dict(schema_version='fusion-expansion-report-1',campaign_id=cid,stage='CLASSICAL',dataset_id=public['dataset']['dataset_id'],dataset_manifest_sha256='a'*64,
                selector_sha256=digest(selector),comparison=comparison,comparison_sha256=digest(comparison),reliability_sha256=digest(payload))

    def save(name,value):
        binary=json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
        (folder/name).write_bytes(binary)
        return hashlib.sha256(binary).hexdigest()

    def bind():
        report['selector_sha256']=save('selector.json',selector)
        payload['selector_sha256']=report['selector_sha256']
        report['comparison_sha256']=digest(report['comparison']);payload['comparison_sha256']=report['comparison_sha256']
        report['reliability_sha256']=save('reliability.json',payload)
        public.update(report_sha256=save('report.json',report),comparison_sha256=report['comparison_sha256'],reliability_sha256=report['reliability_sha256'])

    bind();monkeypatch.setattr(view,'get_campaign',lambda *args,**kwargs:copy.deepcopy(public))
    return dict(root=tmp_path,folder=folder,cid=cid,public=public,selector=selector,report=report,payload=payload,bind=bind)


def test_verified_reader_returns_exact_stage_and_file_chain_without_private_paths(chain):
    got=view.get_reliability(chain['cid'],root=chain['root'])
    assert got['stage']=='CLASSICAL'and got['scope_version']=='ALL_CHANNELS_V2'
    assert got['case_id']==chain['public']['case_id']
    assert got['reliability_sha256']==chain['report']['reliability_sha256']
    assert str(chain['root'])not in json.dumps(got)


@pytest.mark.parametrize('name,code',[
    ('report.json','REPORT_CHANGED'),('selector.json','SELECTOR_CHANGED'),
    ('test-axes.npz','COMPARISON_CHANGED'),('reliability.json','RELIABILITY_CHANGED'),
])
def test_file_byte_tampering_is_rejected(chain,name,code):
    with(chain['folder']/name).open('ab')as stream:stream.write(b'TAMPERED')
    with pytest.raises(LabError,match=code):view.get_reliability(chain['cid'],root=chain['root'])


@pytest.mark.parametrize('kind', ['report-stage','selector-case','selector-used-test','payload-dataset','comparison-path','private-path'])
def test_self_consistent_hashes_cannot_connect_wrong_context(chain,kind):
    if kind=='report-stage':chain['report']['stage']='DEEP'
    elif kind=='selector-case':chain['selector']['case_id']='fcase-'+'9'*24
    elif kind=='selector-used-test':chain['selector']['test_used']=True
    elif kind=='payload-dataset':chain['payload']['dataset_id']='fdata-'+'9'*24
    elif kind=='comparison-path':chain['report']['comparison']['name']='../test-axes.npz'
    elif kind=='private-path':chain['payload']['report']['path']='D:/private/local/observation-path'
    chain['bind']()
    with pytest.raises(LabError):view.get_reliability(chain['cid'],root=chain['root'])


def test_unopened_test_is_rejected_before_artifact_access(chain):
    chain['public']['test_evaluated']=False
    for p in chain['folder'].iterdir():p.unlink()
    with pytest.raises(LabError,match='FUSION_TEST_NOT_READY'):view.get_reliability(chain['cid'],root=chain['root'])


def test_missing_hash_cannot_bypass_artifact_verification(chain):
    chain['public']['report_sha256']=None
    with pytest.raises(LabError,match='HASH_BINDING_INVALID'):view.get_reliability(chain['cid'],root=chain['root'])
