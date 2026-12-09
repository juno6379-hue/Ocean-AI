"""Bounded actual-file inputs for development forecasts; no operational authority.

The exact source/channel/depth and native clock remain part of every dataset.
No cadence, unit, datum, time zone or physical sensor approval is inferred.
"""
from collections import Counter,defaultdict
from datetime import datetime
from functools import lru_cache
from pathlib import Path
import hashlib,json,math,re
from fastapi import HTTPException
from app.core.config import settings
from app.services import lake_browser as lake
from app.api.routes_foundation import inside,verify_file

SOURCES=('GD_OBS_ST_MONTHLY','GR_OBS_ST','GD_OBS_BU','GD_OBS_VBU')
DEPTH_KEYS=('depth_step','depth_from','depth_to')
MONTH=re.compile(r'^20\d{2}-(?:0[1-9]|1[0-2])$')
CLOCK=re.compile(r'^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?$')

def _canonical(value):return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode('utf8')
def _digest(value):return hashlib.sha256(_canonical(value)).hexdigest()
def _hash(path):
 with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()
def _iso(value):return value.isoformat() if hasattr(value,'isoformat') else str(value).replace(' ','T')
def _kind(item):
 if re.fullmatch(r'TIDE_LEVEL_(?:VEGA(?:_2)?|LASER(?:_1)?|MIROS|WLS)',item):return 'TIDE'
 if item in ('WATER_TEMP','WATER_TEMP2'):return 'WATER_TEMP'
 if item in ('CURRENT_SPEED','CURRENT_SPEED2'):return 'CURRENT'
 return None
def _identity(row):return tuple(row[k] for k in ('source_group','station_code',*DEPTH_KEYS))

@lru_cache(maxsize=8)
def _catalog(view_text,coverage_mtime,coverage_size,month):
 view=Path(view_text);coverage=view/'station-item-month-validation.parquet'
 coverage_sha=_hash(coverage)
 with lake.connection() as c:
  c.read_parquet(str(coverage)).create_view('lab_coverage')
  months=[str(row[0])[:7] for row in c.execute('SELECT DISTINCT month FROM lab_coverage ORDER BY month').fetchall()]
  rows=lake.records(c.execute('SELECT * FROM lab_coverage WHERE cast(month AS VARCHAR)=? ORDER BY source_group,station_code,item_code,depth_step,depth_from,depth_to',[month+'-01']))
 directions={(_identity(row),row['item_code']) for row in rows if row['item_code'] in ('CURRENT_DIRECT','CURRENT_DIRECT2')}
 choices=[];seen=set()
 for row in rows:
  kind=_kind(row['item_code'])
  if not kind or row['source_group'] not in SOURCES or not row['first_clock'] or not row['last_clock']:continue
  identity={'snapshot':view.name,'coverage_sha256':coverage_sha,'source':row['source_group'],'station':row['station_code'],'item':row['item_code'],'month':month,'grain':{k:row[k] for k in DEPTH_KEYS}}
  key=_digest(identity)
  if key in seen:raise HTTPException(409,'PREDICTION_CHANNEL_IDENTITY_AMBIGUOUS')
  seen.add(key)
  direction='CURRENT_DIRECT2' if row['item_code']=='CURRENT_SPEED2' else 'CURRENT_DIRECT'
  paired=kind=='CURRENT' and (_identity(row),direction) in directions
  choices.append(dict(identity,choice_id=key,kind=kind,station_name=row['station_name'] or row['station_code'],item_label=row['item_labels'] or row['item_code'],held_rows=row['held_rows'],numeric_rows=row['numeric_rows'],
       available_start=_iso(row['first_clock']),available_end=_iso(row['last_clock']),
       unit=None,timezone=None,datum=None,physical_sensor_id=None,clock_basis='NATIVE_SOURCE_CLOCK_UNVERIFIED_TIMEZONE',
       source_qc_interpreted=False,approved=False,production_eligible=False,representation='SCALAR',
       paired_direction_item=direction if paired else None,paired_direction_available=paired,direction_unit=None,direction_convention=None,coordinate_frame=None,
       metadata_state={'unit':row['unit_application_decision'],'timezone':row['timezone_decision'],'sensor':row['sensor_decision'],'qc':row['qc_approval_decision']},
       limitations=['원문 숫자 단위의 개발 실험','시간대·단위/배율·기준면·물리 센서 유효기간 미승인']+(['유향 단위·방위·to/from 미확정, 물리 U/V로 간주하지 않음'] if kind=='CURRENT' else [])))
 # Prefer direct station source and a well-covered channel; never merge sensors.
 priority={'GR_OBS_ST':0,'GD_OBS_BU':1,'GD_OBS_VBU':2,'GD_OBS_ST_MONTHLY':3}
 choices.sort(key=lambda row:(row['kind'],priority[row['source']],row['station']!='DT_0001',row['station'],row['item'],_canonical(row['grain'])))
 payload=dict(schema_version='prediction-lab-catalog-1',snapshot=view.name,coverage_sha256=coverage_sha,month=month,months=months,choices=choices,
     data_mode='ACTUAL',development_only=True,operational_writes=0,source_root_disclosed=False)
 payload['catalog_sha256']=_digest(payload)
 return payload

def catalog(month='2026-07'):
 month=month or '2026-07'
 if not isinstance(month,str) or not MONTH.fullmatch(month):raise HTTPException(422,'PREDICTION_MONTH_INVALID')
 view,path=lake.context();stat=path.stat()
 # Return a copy: API/client callers cannot mutate the server's choice registry.
 return json.loads(json.dumps(_catalog(str(view),stat.st_mtime_ns,stat.st_size,month),ensure_ascii=False))

def _stamp(value):
 if not isinstance(value,str) or not CLOCK.fullmatch(value):raise HTTPException(422,'EXPLICIT_NATIVE_CLOCK_WITHOUT_OFFSET_REQUIRED')
 try:return datetime.fromisoformat(value)
 except ValueError:raise HTTPException(422,'PREDICTION_NATIVE_CLOCK_INVALID')

def _safe_path(path,root):
 raw=Path(path).absolute();resolved=inside(root,raw)
 for parent in (raw,*raw.parents):
  if parent.is_symlink() or getattr(parent,'is_junction',lambda:False)():raise HTTPException(409,'PREDICTION_SOURCE_REPARSE_REJECTED')
 return resolved

def _asset_paths(choice):
 view,_=lake.context()
 if view.name!=choice['snapshot']:raise HTTPException(409,'PREDICTION_SOURCE_SNAPSHOT_CHANGED')
 catalog_path=view/'file-only-timeseries.duckdb'
 assets=[a for a in lake.monthly_assets(str(catalog_path),catalog_path.stat().st_mtime_ns) if a['source_group']==choice['source'] and choice['month'].replace('-','') in Path(a['source_path']).name]
 if not assets:raise HTTPException(404,'PREDICTION_SOURCE_FILE_UNAVAILABLE')
 root=Path(settings.INTEGRATED_LAKE_ROOT if choice['source']=='GD_OBS_ST_MONTHLY' else settings.SHARE_MONTHLY_LAKE_ROOT)
 files=[];seen=set()
 manifest=view/'lake-manifest.json';manifest_sha=_hash(manifest)
 for asset in assets:
  path=_safe_path(asset['parquet_path'],root)
  if str(path).casefold() in seen:raise HTTPException(409,'PREDICTION_SOURCE_FILE_DUPLICATED')
  seen.add(str(path).casefold());stat=path.stat()
  verify_file(str(path),stat.st_mtime_ns,stat.st_size,asset['parquet_sha256'])
  files.append(dict(path=str(path),sha256=asset['parquet_sha256'],bytes=stat.st_size,mtime_ns=stat.st_mtime_ns,
      source_sha256=asset['source_sha256'],manifest_path=str(manifest),manifest_sha256=manifest_sha))
 return files

def _number(value):
 if value is None or isinstance(value,bool) or isinstance(value,str) and not value.strip():return None
 try:number=float(value)
 except (TypeError,ValueError):return None
 return number if math.isfinite(number) else None

def _normalize(c,paths,source):
 c.read_parquet(paths,hive_partitioning=False,filename=True,file_row_number=True,union_by_name=True).create_view('lab_raw')
 columns={row[0] for row in c.execute('describe lab_raw').fetchall()}
 if source=='GD_OBS_ST_MONTHLY':
  select='station_raw station_code,item_raw item_code,time_raw observed_at_native,value_raw,qc_raw source_qc_raw,NULL::VARCHAR depth_step,NULL::VARCHAR depth_from,NULL::VARCHAR depth_to'
  extra=" WHERE record_class='OBSERVATION_SHAPED_UNVALIDATED'"
 else:
  def col(name):return '"'+name+'"' if name in columns else 'NULL::VARCHAR'
  if 'FROM_DEPTH' in columns and 'FR_DEPTH' in columns:raise HTTPException(409,'PREDICTION_DEPTH_ALIAS_CONFLICT')
  depth_from='FROM_DEPTH' if 'FROM_DEPTH' in columns else 'FR_DEPTH'
  select='OBS_POST_ID station_code,OBS_ITEM_CODE item_code,OBS_TIME observed_at_native,OBS_VALUE value_raw,'+','.join(col(n)+' '+alias for n,alias in [('QC_FLAG','source_qc_raw'),('WATER_STEP','depth_step'),(depth_from,'depth_from'),('TO_DEPTH','depth_to')])
  extra=''
 c.execute('CREATE VIEW lab_normalized AS SELECT '+select+',filename,file_row_number FROM lab_raw'+extra)

def load_series(choice_id,start,end,max_rows=80000):
 first,last=_stamp(start),_stamp(end)
 if first>=last:raise HTTPException(422,'PREDICTION_WINDOW_ORDER_INVALID')
 next_month=(first.replace(year=first.year+1,month=1,day=1,hour=0,minute=0,second=0,microsecond=0) if first.month==12 else first.replace(month=first.month+1,day=1,hour=0,minute=0,second=0,microsecond=0))
 if last>next_month:raise HTTPException(422,'PREDICTION_CHOICE_IS_ONE_EXPLICIT_MONTH')
 if type(max_rows) is not int or not 100<=max_rows<=80000:raise HTTPException(422,'PREDICTION_ROW_BOUND_INVALID')
 registry=catalog(first.strftime('%Y-%m'));choice=next((row for row in registry['choices'] if row['choice_id']==choice_id),None)
 if not choice:raise HTTPException(409,'PREDICTION_CHOICE_STALE_OR_UNKNOWN')
 files=_asset_paths(choice);paths=[row['path'] for row in files]
 items=[choice['item']]+([choice['paired_direction_item']] if choice.get('paired_direction_item') else [])
 with lake.connection() as c:
  _normalize(c,paths,choice['source'])
  where='station_code=? AND item_code IN ('+','.join('?' for _ in items)+') AND try_cast(observed_at_native AS TIMESTAMP)>=?::TIMESTAMP AND try_cast(observed_at_native AS TIMESTAMP)<?::TIMESTAMP AND regexp_full_match(CAST(observed_at_native AS VARCHAR),?)'
  args=[choice['station'],*items,first.isoformat(),last.isoformat(),CLOCK.pattern]
  for depth in DEPTH_KEYS:where+=' AND '+depth+' IS NOT DISTINCT FROM ?';args.append(choice['grain'][depth])
  rows=lake.records(c.execute('SELECT * FROM lab_normalized WHERE '+where+' ORDER BY try_cast(observed_at_native AS TIMESTAMP),filename,file_row_number LIMIT ?',args+[max_rows*len(items)+1]))
 if len(rows)>max_rows*len(items):raise HTTPException(422,'PREDICTION_ROW_BOUND_EXCEEDED_SELECT_SHORTER_WINDOW')
 by_path={str(Path(row['path']).resolve()):row for row in files}
 def ref(row):
  f=by_path[str(Path(row['filename']).resolve())]
  return dict(sha256=f['sha256'],source_sha256=f['source_sha256'],locator='file_row_number='+str(row['file_row_number'])+';column='+('value_raw' if choice['source']=='GD_OBS_ST_MONTHLY' else 'OBS_VALUE'),file_row_number=row['file_row_number'],file=f['path'],station_literal=row['station_code'],item_literal=row['item_code'],value_raw=row['value_raw'],source_qc_raw=row['source_qc_raw'],grain={k:row[k] for k in DEPTH_KEYS})
 directions=defaultdict(list)
 for row in rows:
  if row['item_code']!=choice['item']:directions[_iso(row['observed_at_native'])].append(row)
 result=[];audit=Counter()
 for row in rows:
  if row['item_code']!=choice['item']:continue
  stamp=_iso(row['observed_at_native']);reference=ref(row);value=_number(row['value_raw'])
  entry=dict(row_id=_digest({'source':choice['source'],'sha256':reference['sha256'],'locator':reference['locator']}),observed_at_native=stamp,value=value,source_refs=[reference])
  audit['selected_rows']+=1
  if value is None:audit['missing_or_nonfinite_value_rows']+=1
  if choice['kind']=='CURRENT':
   entry.update(speed=value,direction=None,direction_source_refs=[])
   matches=directions.get(stamp,[])
   if len(matches)==1:
    entry['direction']=_number(matches[0]['value_raw']);entry['direction_source_refs']=[ref(matches[0])]
    if entry['direction'] is not None:audit['exact_paired_direction_rows']+=1
   elif matches:audit['ambiguous_direction_rows']+=1
   else:audit['missing_direction_rows']+=1
  result.append(entry)
 if len(result)>max_rows:raise HTTPException(422,'PREDICTION_ROW_BOUND_EXCEEDED_SELECT_SHORTER_WINDOW')
 if not result:raise HTTPException(404,'PREDICTION_SELECTED_WINDOW_EMPTY')
 for f in files:
  path=Path(f['path']);stat=path.stat()
  if stat.st_size!=f['bytes'] or stat.st_mtime_ns!=f['mtime_ns']:raise HTTPException(409,'PREDICTION_SOURCE_CHANGED_DURING_READ')
 if _hash(Path(files[0]['manifest_path']))!=files[0]['manifest_sha256']:raise HTTPException(409,'PREDICTION_SOURCE_MANIFEST_CHANGED')
 if catalog(first.strftime('%Y-%m'))['catalog_sha256']!=registry['catalog_sha256']:raise HTTPException(409,'PREDICTION_CATALOG_CHANGED_DURING_READ')
 return dict(choice=choice,files=files,rows=result,catalog_sha256=registry['catalog_sha256'],selection={'start':first.isoformat(),'end':last.isoformat(),'end_boundary':'EXCLUSIVE'},audit=dict(audit),
       development_only=True,approved=False,production_eligible=False,operational_writes=0)
