"""Isolated actual-Parquet loader regression; never reads the real data lake."""
import hashlib,json
from datetime import datetime
from pathlib import Path
import pytest
import pyarrow as pa
import pyarrow.parquet as pq
from fastapi import HTTPException
from app.services import prediction_lab_data as data

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()

@pytest.fixture
def files(tmp_path,monkeypatch):
 root=tmp_path/'monthly';root.mkdir();view=tmp_path/'verified';view.mkdir()
 folder=root/'GD_OBS_VBU_202607';folder.mkdir();raw=folder/'raw.parquet'
 records=[]
 def row(item,time,value,step='0',fr='0',to='0'):
  return dict(OBS_POST_ID='TEST_0001',OBS_ITEM_CODE=item,OBS_TIME='2026-07-01 '+time,OBS_VALUE=value,WATER_STEP=step,FR_DEPTH=fr,TO_DEPTH=to,QC_FLAG='uninterpreted')
 records.extend([row('CURRENT_SPEED2','00:00:00','0'),row('CURRENT_DIRECT2','00:00:00','359'),row('CURRENT_SPEED2','00:30:00','-99'),row('CURRENT_DIRECT2','00:30:00','1'),row('CURRENT_DIRECT2','00:30:00','2'),row('CURRENT_SPEED2','01:00:00','nan'),row('CURRENT_SPEED2','00:00:00','777','1',None,None),row('WATER_TEMP','00:00:00',' 21.123456789 '),row('WATER_TEMP','00:30:00','22')])
 pq.write_table(pa.Table.from_pylist(records),raw)
 coverage=[]
 for item,step,fr,to in [('CURRENT_SPEED2','0','0','0'),('CURRENT_DIRECT2','0','0','0'),('CURRENT_SPEED2','1',None,None),('WATER_TEMP','0','0','0'),('TIDE_PRES','0','0','0')]:
  coverage.append(dict(source_group='GD_OBS_VBU',station_code='TEST_0001',station_name='격리 시험',item_code=item,item_labels=item,month=datetime(2026,7,1).date(),depth_step=step,depth_from=fr,depth_to=to,first_clock=datetime(2026,7,1),last_clock=datetime(2026,7,1,1),held_rows=3,numeric_rows=2,unit_application_decision='미확정',timezone_decision='미확정',sensor_decision='미확정',qc_approval_decision='미확정'))
 cover=view/'station-item-month-validation.parquet';pq.write_table(pa.Table.from_pylist(coverage),cover)
 (view/'file-only-timeseries.duckdb').touch();(view/'lake-manifest.json').write_text('{}')
 assets=[dict(parquet_path=str(raw),source_path='deleted/GD_OBS_VBU_202607.csv',source_group='GD_OBS_VBU',parquet_sha256=sha(raw),source_sha256='a'*64)]
 monkeypatch.setattr(data.lake,'context',lambda:(view,cover))
 monkeypatch.setattr(data.lake,'monthly_assets',lambda *args:assets)
 monkeypatch.setattr(data.settings,'SHARE_MONTHLY_LAKE_ROOT',str(root))
 data._catalog.cache_clear();data.verify_file.cache_clear()
 yield dict(raw=raw,cover=cover,view=view,coverage=coverage,assets=assets)
 data._catalog.cache_clear();data.verify_file.cache_clear()

def choice(item='CURRENT_SPEED2',step='0'):
 return next(row for row in data.catalog()['choices'] if row['item']==item and row['grain']['depth_step']==step)

def test_catalog_preserves_separate_depths_and_unknown_physical_facts(files):
 packet=data.catalog(None)
 assert len(packet['choices'])==3  # two actual speed grains and one temperature grain; pressure is not tide level
 assert len({row['choice_id'] for row in packet['choices']})==3
 assert all(row['unit'] is None and row['timezone'] is None and row['approved'] is False for row in packet['choices'])
 assert choice()['paired_direction_available'] is True
 assert choice(step='1')['paired_direction_available'] is False
 packet['choices'].clear()
 assert len(data.catalog()['choices'])==3

def test_exact_depth_and_clock_pairing_never_substitutes_duplicate_direction(files):
 result=data.load_series(choice()['choice_id'],'2026-07-01T00:00:00','2026-07-01T01:00:00')
 assert [row['value'] for row in result['rows']]==[0,-99]
 assert result['rows'][0]['direction']==359
 assert result['rows'][1]['direction'] is None
 assert result['audit']['ambiguous_direction_rows']==1
 assert result['audit']['exact_paired_direction_rows']==1
 assert result['rows'][0]['source_refs'][0]['file_row_number']==0
 assert result['rows'][0]['direction_source_refs'][0]['file_row_number']==1
 assert result['selection']['end_boundary']=='EXCLUSIVE'
 other=data.load_series(choice(step='1')['choice_id'],'2026-07-01T00:00:00','2026-07-01T01:00:00')
 assert [row['value'] for row in other['rows']]==[777]

def test_source_precision_nonfinite_literal_and_month_exclusive_boundary(files):
 temperature=data.load_series(choice('WATER_TEMP')['choice_id'],'2026-07-01T00:00:00','2026-07-01T00:30:00')
 assert len(temperature['rows'])==1 and temperature['rows'][0]['value']==21.123456789
 assert temperature['rows'][0]['source_refs'][0]['value_raw']==' 21.123456789 '
 result=data.load_series(choice()['choice_id'],'2026-07-01T00:00:00','2026-08-01T00:00:00')
 assert result['rows'][-1]['value'] is None
 assert result['audit']['missing_or_nonfinite_value_rows']==1
 for start,end in [('2026-07-01T00:00:00Z','2026-07-02T00:00:00'),('2026-07-01T00:00:00','2026-08-02T00:00:00')]:
  with pytest.raises(HTTPException) as caught:data.load_series(choice()['choice_id'],start,end)
  assert caught.value.status_code==422

def test_changed_parquet_or_catalog_is_rejected_before_model_input(files):
 selected=choice()['choice_id']
 original=pq.read_table(files['raw']);pq.write_table(original.slice(1),files['raw'])
 with pytest.raises(HTTPException) as caught:data.load_series(selected,'2026-07-01T00:00:00','2026-07-02T00:00:00')
 assert caught.value.status_code==409
 files['coverage'][0]['held_rows']=100
 pq.write_table(pa.Table.from_pylist(files['coverage']),files['cover'])
 with pytest.raises(HTTPException) as caught:data.load_series(selected,'2026-07-01T00:00:00','2026-07-02T00:00:00')
 assert 'STALE_OR_UNKNOWN' in caught.value.detail

def test_source_outside_configured_lake_root_is_rejected(files,tmp_path):
 outside=tmp_path/'outside.parquet';outside.write_bytes(files['raw'].read_bytes())
 files['assets'][0]['parquet_path']=str(outside)
 with pytest.raises(HTTPException) as caught:data.load_series(choice()['choice_id'],'2026-07-01T00:00:00','2026-07-02T00:00:00')
 assert caught.value.status_code==503
