"""Aggregate serialization boundaries; tiny synthetic values are not skill proof."""
import csv,json
from pathlib import Path
import pytest
from app.scripts import verify_fusion_expansion as v


def row(index,split='VALIDATION'):
 return dict(campaign_id='fusion-'+'a'*24,case_id='fcase-'+'b'*24,split=split,model_id=str(index),mae=1.,rmse=2.)


def proof(rows):return dict(status='PASS',schema_version=v.VERSION,metric_rows=rows,verified_models=1)


@pytest.mark.parametrize('n,expected',[(0,[(0,'')]),(1,[(1,'')]),(10000,[(10000,'')]),(10001,[(10000,'_0001'),(1,'_0002')]),(20000,[(10000,'_0001'),(10000,'_0002')])])
def test_exact_boundary_parts_manifest_and_no_missing_or_duplicate_rows(tmp_path,n,expected):
 result=v.publish(tmp_path,proof([row(i)for i in range(n)]));parts=[r for r in result['artifacts']if r['split']=='VALIDATION'];assert len(parts)==len(expected)
 ids=[]
 for descriptor,(count,suffix)in zip(parts,expected):
  assert descriptor['file']=='50_FUSION_EXPANSION_VALIDATION_METRICS'+suffix+'.csv'and descriptor['rows']==count
  path=tmp_path/'docs'/descriptor['file'];assert v.engine.sha(path)==descriptor['sha256']and path.stat().st_size==descriptor['bytes']
  with path.open(newline='',encoding='utf8')as f:current=list(csv.DictReader(f))
  assert len(current)==count;ids.extend(r['model_id']for r in current);assert b'\r\n'not in path.read_bytes()
 assert ids==[str(i)for i in range(n)]and sum(r['rows']for r in result['artifacts'])==n
 assert result['metric_rows']==n and result['maximum_rows_per_csv']==10000


def test_multipart_preserves_unlinked_historical_base_and_streams_both_splits(tmp_path):
 v.publish(tmp_path,proof([row(0)]));base=tmp_path/'docs/50_FUSION_EXPANSION_VALIDATION_METRICS.csv';before=base.read_bytes()
 rows=[row(i)for i in range(10001)]+[row(22,'TEST')];result=v.publish(tmp_path,proof(rows))
 assert base.read_bytes()==before and base.name not in {r['file']for r in result['artifacts']}
 assert next(r['rows']for r in result['artifacts']if r['split']=='TEST')==1
 assert result['independent_test_verified']and result['historical_unlinked_files_are_not_current']


def test_nonpass_and_schema_mismatch_fail_closed(tmp_path):
 with pytest.raises(ValueError,match='VERIFIED_REPLAY'):v.publish(tmp_path,dict(status='PENDING',metric_rows=[]))
 assert not(tmp_path/'docs').exists()
 baseline=v.publish(tmp_path,proof([row(1)]));path=tmp_path/'docs'/baseline['artifacts'][0]['file'];before=path.read_bytes()
 broken=row(2);broken['unexpected']='value'
 with pytest.raises(ValueError,match='SCHEMA_OR_SPLIT'):v.publish(tmp_path,proof([row(1),broken]))
 assert path.read_bytes()==before


def test_oversized_row_cannot_replace_complete_previous_file(tmp_path):
 result=v.publish(tmp_path,proof([row(0)]));path=tmp_path/'docs'/result['artifacts'][0]['file'];before=path.read_bytes();bad=row(1);bad['model_id']='x'*90_000_001
 with pytest.raises(ValueError,match='NINETY_MB'):v.publish(tmp_path,proof([bad]))
 assert path.read_bytes()==before
