"""Private, bounded legacy-source preparation. Never fits or scores a model.

Raw timestamps stay naive. Completed-hour means are derived targets, not instant
sea levels. A repeated item/site code is not approval of sensor continuity.
"""
from __future__ import annotations
from collections import defaultdict
from datetime import datetime,timedelta,timezone
from pathlib import Path
import hashlib,json,math,re,secrets,time
import numpy as np

VERSION='long-term-forecast-data-2'
PRODUCER_MODULE_SHA256_AT_IMPORT=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
BASE=datetime(2000,1,1)
TIDES=['TIDE_LEVEL_VEGA','TIDE_LEVEL_VEGA_2','TIDE_LEVEL_MIROS','TIDE_LEVEL_LASER','TIDE_LEVEL_LASER_1','TIDE_LEVEL_OTT','TIDE_LEVEL_WLS']
MEASURES=TIDES+['AIR_PRES','WIND_SPEED','WIND_DIRECT']
COLUMNS=[2,5,8,11,14,17,20,41,32,35]
PRIORITY=['TIDE_LEVEL_OTT','TIDE_LEVEL_VEGA','TIDE_LEVEL_MIROS','TIDE_LEVEL_LASER','TIDE_LEVEL_LASER_1','TIDE_LEVEL_WLS','TIDE_LEVEL_VEGA_2']
LOOKBACKS=[6,12,24,48,72,168]
HORIZON_HOURS=[168,336,720]

def canonical(value):return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode('utf8')
def digest(value):return hashlib.sha256(canonical(value)).hexdigest()
def now():return datetime.now(timezone.utc).isoformat()
def _native(value):
 result=datetime.fromisoformat(value)
 if result.tzinfo is not None:raise ValueError('NATIVE_CLOCK_OFFSET_FORBIDDEN')
 return result
def _serial(value):return int((_native(value)-BASE).total_seconds()/3600)
def _clock(value):return (BASE+timedelta(hours=int(value))).isoformat(sep=' ')
def _safe(path,root):
 path=Path(path).absolute();root=Path(root).absolute()
 if not path.resolve().is_relative_to(root.resolve()):raise ValueError('SOURCE_OR_OUTPUT_PATH_ESCAPE')
 for parent in [path,*path.parents]:
  if parent.is_symlink() or getattr(parent,'is_junction',lambda:False)():raise ValueError('SOURCE_OR_OUTPUT_REPARSE_REJECTED')
 return path
def _hash(path):
 with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()
def _save(path,value,immutable=False):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);binary=canonical(value)
 if immutable and path.exists():
  if path.read_bytes()!=binary:raise ValueError('PREPARATION_IMMUTABLE_CONTENT_CHANGED')
 else:
  temp=path.with_name(path.name+'.tmp');temp.write_bytes(binary);temp.replace(path)
 return dict(path=str(path),sha256=hashlib.sha256(binary).hexdigest(),bytes=len(binary))
def _year(entry):
 match=re.search(r'(\d{4})\d{4}-\d{8}-',Path(entry['relative']).name)
 return int(match.group(1)) if match else None
def _family(entry):
 text=entry['relative']
 return 'LEGACY_RAW_TIDE_SQL_EXPORT' if '조위관측소' in text else 'LEGACY_RAW_SCIENCE_STATION' if '해양과학기지' in text else 'LEGACY_RAW_BUOY' if '해양관측부이' in text else 'SOURCE_SCHEMA_NOT_CLASSIFIED'


def freeze_preparation(output_root,inventory,*,source_root,wind_direction_evidence=None,ie_audit=None,min_hour_samples=30,min_month_coverage=.8,min_train_months=120,train_start='2003-01-01 00:00:00',train_end='2016-01-01 00:00:00',validation_end='2017-01-01 00:00:00',test_origin_end='2020-01-01 00:00:00',target_tail_end='2020-01-31 00:00:00',memory_budget_bytes=1200000000):
 dates=[_native(t) for t in (train_start,train_end,validation_end,test_origin_end,target_tail_end)]
 if not all(a<b for a,b in zip(dates,dates[1:])) or dates[1]<dates[0].replace(year=dates[0].year+10):raise ValueError('AT_LEAST_TEN_YEAR_CHRONOLOGICAL_PLAN_REQUIRED')
 if type(min_hour_samples) is not int or not 1<=min_hour_samples<=3600 or type(min_train_months) is not int or min_train_months<120 or not .5<=min_month_coverage<=1:raise ValueError('INVALID_PREDECLARED_COVERAGE_POLICY')
 stations=sorted(set(inventory['station_codes']))
 if len(stations)!=len(inventory['station_codes']):raise ValueError('STATION_UNIVERSE_MUST_BE_UNIQUE')
 if wind_direction_evidence:
  sql=_safe(Path(source_root)/'00_sql'/'DT.sql',source_root)
  if _hash(sql)!=wind_direction_evidence['source_sha256']:raise ValueError('WIND_DIRECTION_SQL_EVIDENCE_HASH_MISMATCH')
  line=sql.read_bytes().splitlines()[wind_direction_evidence['line']-1]
  if b'WIND_DIRECT' not in line or b'(deg)' not in line or wind_direction_evidence.get('numeric_degree_encoding') is not True:raise ValueError('WIND_DIRECTION_DEGREE_LABEL_NOT_CONFIRMED')
 policy=dict(min_hour_samples=min_hour_samples,min_month_coverage=min_month_coverage,min_train_months=min_train_months,target_priority=PRIORITY,clock_policy='PRESERVE_NATIVE_SECONDS_NO_ROUNDING_OR_UTC_INFERENCE',hour_aggregation='UNIQUE_FINITE_NATIVE_CLOCK_MEAN_OVER_[H,H+1H)_LABEL_H+1H',duplicate_policy='IDENTICAL_CLOCK_IDENTICAL_FINITE_VALUES_DEDUPLICATED; CONFLICTING_VALUE_EXCLUDES_CHANNEL_HOUR',qc_policy='UNINTERPRETED_RAW_QC_OK_G_COUNTS_ONLY_NO_APPROVAL_OR_FILTER',wind_direction_encoding='CONDITIONAL_NUMERIC_DEGREE_MEAN_SIN_COS_NOT_TRUE_OR_MAGNETIC_DIRECTION_APPROVAL',wind_direction_evidence=wind_direction_evidence,source_grain='SQL_EXPORT_OBS_POST_ID_OBS_TIME_MIN_MAY_HAVE_COLLAPSED_DATABASE_DUPLICATES',train_start=train_start,train_end=train_end,validation_end=validation_end,test_origin_end=test_origin_end,target_tail_end=target_tail_end,lookback_hours=LOOKBACKS,horizons_hours=HORIZON_HOURS,origin_stride_hours=24,common_mask='MAX_168H_PAST_MULTIVARIATE_INTERSECTION_AND_ALL_THREE_EXACT_FUTURE_HOUR_MEANS',future_intermediate_gaps='REPORTED_NOT_INTERPOLATED_OR_REQUIRED_CONTIGUOUS',seasonal_period_hours=24,memory_budget_bytes=memory_budget_bytes,source_units_approved=False,source_qc_approved=False,physical_sensor_continuity_approved=False)
 ie_schemas={};ie_policies={}
 if ie_audit:
  from app.services.ie_legacy_schema import schema_for,hourly_sample_policy
  if not ie_audit.get('complete') or ie_audit.get('error_file_count')!=0:raise ValueError('IE_SOURCE_AUDIT_INCOMPLETE')
  for code in ['IE_0060','IE_0061','IE_0062']:
   schema=schema_for(code,root=source_root);ie_schemas[code]=schema
   train_rows=sorted([f for f in ie_audit['files'] if f['station_code']==code and dates[0].year<=f['year']<dates[1].year and f.get('bytes')],key=lambda f:f['year'])
   if not train_rows:continue
   for year in range(dates[0].year,dates[-1].year+1):
    eligible=[f for f in train_rows if f['year']<=year]
    if not eligible:continue
    evidence=eligible[-1];minimums={}
    for key,field in evidence['fields'].items():
     counts=field.get('native_gap_histogram',[])
     if isinstance(counts,dict):pairs=[(float(k),int(v)) for k,v in counts.items()]
     else:pairs=[(float(r.get('seconds',r.get('delta_seconds'))),int(r.get('count',r.get('n')))) for r in counts]
     pairs=[(seconds,n) for seconds,n in pairs if seconds>0]
     if not pairs:raise ValueError('IE_TRAIN_CLOCK_CADENCE_UNRESOLVED')
     cadence=max(pairs,key=lambda row:(row[1],-row[0]))[0]
     minimums[key]=hourly_sample_policy(cadence)
    ie_policies[code+':'+str(year)]=dict(evidence_train_year=evidence['year'],source_sha256=evidence['raw_sha256'],fields=minimums,clock_fit='TRAIN_CLOCKS_ONLY_LAST_PRECEDING_TRAIN_YEAR;VALIDATION_TEST_LAST_TRAIN_YEAR_FROZEN')
 policy['ie_source_schemas']=ie_schemas;policy['ie_hourly_sample_policies']=ie_policies
 policy['ie_audit_sha256']=digest(ie_audit) if ie_audit else None
 ie_train_codes={key.split(':')[0] for key in ie_policies}
 selected=[f for f in inventory['files'] if (_family(f)=='LEGACY_RAW_TIDE_SQL_EXPORT' or f['station_code'] in ie_train_codes) and _year(f) is not None and dates[0].year<=_year(f)<=dates[-1].year]
 plan=dict(schema_version=VERSION,producer_module_sha256_at_import=PRODUCER_MODULE_SHA256_AT_IMPORT,station_codes=stations,registry_station_codes=inventory.get('registry_station_codes',[]),source_root=str(Path(source_root).absolute()),source_inventory_sha256=digest(inventory),source_files=selected,all_source_files=inventory['files'],policy=policy,performance_evaluated=False,training_performed=False)
 plan['plan_sha256']=digest(plan);_save(_safe(Path(output_root)/('preparation-'+plan['plan_sha256']+'.json'),output_root),plan,immutable=True)
 return plan


def _verified_plan(plan):
 if plan.get('plan_sha256')!=digest({k:v for k,v in plan.items() if k!='plan_sha256'}):raise ValueError('PREPARATION_PLAN_HASH_CHANGED')


def _hourly_cache_file(plan,entry,output_root,previous=None):
 """One source-file scan, all seven tide channels and met covariates together."""
 import duckdb
 source_path=_safe(Path(plan['source_root'])/entry['relative'],plan['source_root']);before=source_path.stat()
 if before.st_size!=entry['bytes'] or before.st_mtime_ns!=entry['mtime_ns']:raise ValueError('SOURCE_CHANGED_AFTER_SCOPE_FREEZE')
 schema=plan['policy'].get('ie_source_schemas',{}).get(entry['station_code']);mapping=COLUMNS;names=MEASURES;minimum=plan['policy']['min_hour_samples'];minimums=[minimum]*10;column_count=60;width=2
 if schema:
  mapping=[schema['fields']['tide']['value_column']]+[None]*6+[schema['fields'][key]['value_column'] for key in ('pressure','speed','direction')]
  names=[schema['fields']['tide']['native_item_code']]+['NOT_APPLICABLE_TIDE_SLOT_'+str(i) for i in range(1,7)]+MEASURES[7:]
  column_count=schema['expected_columns'];width=3;sampling=plan['policy']['ie_hourly_sample_policies'].get(entry['station_code']+':'+str(_year(entry)))
  if before.st_size and not sampling:raise ValueError('IE_TRAIN_CLOCK_SAMPLING_POLICY_NOT_FROZEN')
  if sampling:
   minimums=[sampling['fields']['tide']['minimum_unique_finite_clocks']]*7+[sampling['fields'][key]['minimum_unique_finite_clocks'] for key in ('pressure','speed','direction')]
 cache_key=digest(dict(source=entry,minimums=minimums,schema=schema,format=VERSION));directory=_safe(Path(output_root)/'hourly-cache'/cache_key[:20],output_root);directory.mkdir(parents=True,exist_ok=True)
 receipt_path=directory/'receipt.json'
 if receipt_path.exists():
  receipt=json.loads(receipt_path.read_bytes());body={k:v for k,v in receipt.items() if k!='receipt_sha256'}
  if receipt.get('receipt_sha256')!=digest(body) or _hash(directory/'hours.npz')!=receipt['arrays']['sha256']:raise ValueError('HOURLY_CACHE_HASH_MISMATCH')
  return receipt
 reuse=bool(previous and previous.get('bytes')==before.st_size and previous.get('mtime_ns')==before.st_mtime_ns and previous.get('fresh_hash_matches_preservation') is True and previous.get('unchanged_during_read') is True)
 if reuse:source_sha=previous['raw_file_sha256'];line_count=None;lineage_kind='PARSED_RECORD_INDEX_WITH_SOURCE_HASH_AND_NATIVE_HOUR_PREDICATE'
 else:
  h=hashlib.sha256();lines=0;last=b''
  with source_path.open('rb') as stream:
   for block in iter(lambda:stream.read(8*1024*1024),b''):h.update(block);lines+=block.count(b'\n');last=block[-1:]
  source_sha=h.hexdigest();line_count=lines+int(bool(before.st_size) and last!=b'\n');lineage_kind='PHYSICAL_LINE_INDEX_ONLY_IF_PARSED_ROW_COUNT_MATCHES_LINE_COUNT'
 year=_year(entry);first=datetime(year,1,1);end=first.replace(year=year+1);first_serial=int((first-BASE).total_seconds()/3600)+1;hours=int((end-first).total_seconds()/3600)
 serial=np.arange(first_serial,first_serial+hours,dtype=np.int64);means=np.full((hours,12),np.nan);counts=np.zeros((hours,10),np.uint16);conflicts=np.zeros((hours,10),np.uint16);first_rows=np.full(hours,-1,np.int64);last_rows=first_rows.copy();raw_count=0;invalid_clock=0;qc_counts=[0]*10
 if before.st_size:
  columns='{'+','.join(f"'c{i:0{width}}':'VARCHAR'" for i in range(column_count))+'}'
  db=duckdb.connect(':memory:',config={'threads':2,'memory_limit':'1GB'});db.execute("SET temp_directory = ''")
  try:
   selections=["row_number() OVER ()-1 r",f"trim(c{0:0{width}}) station",f"CASE WHEN regexp_full_match(trim(c{1:0{width}}),'[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}} [0-9]{{2}}:[0-9]{{2}}:[0-9]{{2}}') THEN try_cast(trim(c{1:0{width}}) AS TIMESTAMP) ELSE NULL END native_clock"]
   for j,col in enumerate(mapping):
    selections.extend([f'try_cast(trim(c{col:0{width}}) AS DOUBLE) v{j}',f"(trim(c{col+1:0{width}})='OK' AND trim(c{col+2:0{width}})='G') q{j}"] if col is not None else [f'NULL::DOUBLE v{j}',f'false q{j}'])
   reader='read_csv(?,delim=\',\',header=false,auto_detect=false,columns='+columns+",quote='',escape='',strict_mode=true,null_padding=false,parallel=false)"
   db.execute('CREATE TABLE raw AS SELECT '+','.join(selections)+' FROM '+reader,[str(source_path)])
   summary=db.execute('SELECT count(*),count(*) FILTER(WHERE native_clock IS NULL),count(*) FILTER(WHERE station IS DISTINCT FROM ?),'+','.join(f'count(*) FILTER(WHERE isfinite(v{j}) AND q{j})' for j in range(10))+' FROM raw',[entry['station_code']]).fetchone()
   raw_count,invalid_clock,other_station=summary[:3];qc_counts=list(summary[3:])
   if other_station:raise ValueError('SOURCE_STATION_LITERAL_DIFFERS_FROM_FILENAME')
   dedup=['native_clock','min(r) first_r','max(r) last_r','count(*) raw_duplicates']
   for j in range(10):dedup.extend([f'min(v{j}) FILTER(WHERE isfinite(v{j})) v{j}',f'(min(v{j}) FILTER(WHERE isfinite(v{j}))<>max(v{j}) FILTER(WHERE isfinite(v{j}))) conflict{j}'])
   db.execute('CREATE TABLE clocks AS SELECT '+','.join(dedup)+' FROM raw WHERE native_clock>=? AND native_clock<? GROUP BY native_clock',[first,end])
   aggregates=["date_diff('hour',TIMESTAMP '2000-01-01 00:00:00',date_trunc('hour',native_clock))+1 h",'min(first_r)','max(last_r)']
   for j in range(10):aggregates.extend([f'avg(v{j}) FILTER(WHERE NOT coalesce(conflict{j},false))',f'count(v{j}) FILTER(WHERE NOT coalesce(conflict{j},false))',f'count(*) FILTER(WHERE conflict{j})'])
   aggregates.extend(['avg(sin(radians(v9))) FILTER(WHERE NOT coalesce(conflict9,false))','avg(cos(radians(v9))) FILTER(WHERE NOT coalesce(conflict9,false))'])
   for row in db.execute('SELECT '+','.join(aggregates)+' FROM clocks GROUP BY h ORDER BY h').fetchall():
    index=int(row[0])-first_serial;first_rows[index]=row[1];last_rows[index]=row[2]
    for j in range(10):
     average,n,bad=row[3+3*j:6+3*j];counts[index,j]=n;conflicts[index,j]=bad
     if n>=minimums[j] and not bad and average is not None:means[index,j]=average
    if counts[index,9]>=minimums[9] and not conflicts[index,9]:means[index,10:]=[v if v is not None else np.nan for v in row[-2:]]
  finally:db.close()
 after=source_path.stat()
 if (after.st_size,after.st_mtime_ns)!=(before.st_size,before.st_mtime_ns):raise ValueError('SOURCE_CHANGED_DURING_PREPARATION')
 array_path=directory/'hours.npz';temp=directory/('a'+secrets.token_hex(3))
 vector_length=np.sqrt(np.square(means[:,10])+np.square(means[:,11]));numeric_angle=np.where(vector_length>1e-12,np.degrees(np.arctan2(means[:,10],means[:,11]))%360,np.nan)
 with temp.open('xb') as stream:np.savez_compressed(stream,hour_end_serial=serial,means=means,unique_finite_counts=counts,conflicting_clock_counts=conflicts,first_source_record=first_rows,last_source_record=last_rows,direction_mean_vector_length=vector_length,direction_numeric_angle_degrees=numeric_angle)
 temp.replace(array_path)
 receipt=dict(schema_version=VERSION,producer_module_sha256_at_import=PRODUCER_MODULE_SHA256_AT_IMPORT,schema_sha256=schema['schema_mapping_sha256'] if schema else digest(dict(station=0,native_clock=1,raw_column_count=60,value_columns=dict(zip(MEASURES,COLUMNS)),raw_no_header=True)),station_code=entry['station_code'],year=year,source=dict(relative=entry['relative'],bytes=before.st_size,mtime_ns=before.st_mtime_ns,sha256=source_sha,freshly_reused_prior_audit=reuse),source_record_count=int(raw_count),invalid_clock_rows=int(invalid_clock),physical_line_count=line_count,lineage_kind=lineage_kind,physical_line_indices_verified=line_count is not None and line_count==raw_count,source_record_grain=plan['policy']['source_grain'],sql_min_receive_column_used_for_channel_availability=False,raw_qc_ok_g_counts=qc_counts,channel_names=names+['WIND_DIRECT_MEAN_SIN','WIND_DIRECT_MEAN_COS'],qualified_hours_by_channel={name:int(np.isfinite(means[:,j]).sum()) for j,name in enumerate(names)},arrays=dict(path=str(array_path),sha256=_hash(array_path),bytes=array_path.stat().st_size),min_hour_samples=minimum,min_hour_samples_by_channel=minimums,aggregation=plan['policy']['hour_aggregation'],clock_encoding='NATIVE_NAIVE_HOURS_FROM_2000_01_01_NO_UTC_ASSERTION',source_units_approved=False,source_qc_interpreted=False)
 receipt['receipt_sha256']=digest(receipt);_save(receipt_path,receipt,immutable=True);return receipt


def _load_station(receipts):
 loaded=[]
 for receipt in sorted(receipts,key=lambda r:r['year']):
  file=Path(receipt['arrays']['path'])
  if _hash(file)!=receipt['arrays']['sha256']:raise ValueError('HOURLY_ARRAY_CHANGED')
  with np.load(file,allow_pickle=False) as values:loaded.append((values['hour_end_serial'].copy(),values['means'].copy()))
 if not loaded:return np.array([],np.int64),np.empty((0,12))
 serial=np.concatenate([p[0] for p in loaded]);means=np.concatenate([p[1] for p in loaded])
 if len(np.unique(serial))!=len(serial) or np.any(np.diff(serial)!=1):raise ValueError('STATION_HOURLY_GRID_HAS_MISSING_ANNUAL_FILES_OR_DUPLICATES')
 return serial,means


def _month_coverage(serial,valid,start,end):
 rows=[];at=_native(start);finish=_native(end)
 while at<finish:
  next_at=at.replace(year=at.year+1,month=1) if at.month==12 else at.replace(month=at.month+1)
  lo=int((at-BASE).total_seconds()/3600);hi=int((next_at-BASE).total_seconds()/3600)
  count=int(valid[(serial>=lo)&(serial<hi)].sum());expected=int((next_at-at).total_seconds()/3600)
  rows.append(dict(month=at.strftime('%Y-%m'),qualified_hours=count,expected_hours=expected,coverage=count/expected));at=next_at
 return rows


def _common_indices(serial,means,target,policy,multivariate=True):
 p=policy;valid=np.isfinite(means[:,target]);input_valid=valid.copy()
 if multivariate:input_valid&=np.isfinite(means[:,7])&np.isfinite(means[:,8])&np.isfinite(means[:,10])&np.isfinite(means[:,11])
 counts=np.concatenate([[0],np.cumsum(input_valid.astype(np.int64))]);start=_serial(p['train_start']);a=_serial(p['train_end']);b=_serial(p['validation_end']);c=_serial(p['test_origin_end']);tail=_serial(p['target_tail_end']);by_time={int(h):i for i,h in enumerate(serial)};rows=[];splits={k:[] for k in ['TRAIN','VALIDATION','TEST']}
 for index,hour in enumerate(serial):
  if hour%24 or index<167 or hour-167<start or hour>=c or counts[index+1]-counts[index-167]!=168:continue
  targets=[int(hour)+h for h in HORIZON_HOURS];target_indices=[by_time.get(h) for h in targets]
  if any(i is None or not valid[i] for i in target_indices):continue
  split='TRAIN' if hour<a else 'VALIDATION' if hour<b else 'TEST';boundary=a if split=='TRAIN' else b if split=='VALIDATION' else tail
  if max(targets)>=boundary:continue
  splits[split].append(len(rows));rows.append(dict(origin_serial=int(hour),origin_index=index,target_serial=targets,target_indices=target_indices,split=split))
 return rows,splits


def _station_summary(code,receipts,plan,failed=None):
 p=plan['policy'];ie_schema=p.get('ie_source_schemas',{}).get(code);summary=dict(station_code=code,source_family='LEGACY_RAW_SCIENCE_STATION' if ie_schema else 'LEGACY_RAW_TIDE_SQL_EXPORT',item_code=None,readiness_status='BLOCKED',years_with_finite=[],train_qualified_hours=0,validation_qualified_hours=0,test_qualified_hours=0,common_test_origins=0,reason_codes=[],channel_profiles=[])
 if failed:summary['readiness_status']='PREPARATION_FAILED';summary['reason_codes']=['SOURCE_PREPARATION_FAILED'];return summary
 try:serial,means=_load_station(receipts)
 except ValueError:summary['reason_codes']=['ANNUAL_SOURCE_GRID_INCOMPLETE'];return summary
 selected=None
 candidates=[(ie_schema['fields']['tide']['native_item_code'],0)] if ie_schema else [(name,TIDES.index(name)) for name in PRIORITY]
 for name,j in candidates:
  valid=np.isfinite(means[:,j]);monthly=_month_coverage(serial,valid,p['train_start'],p['train_end']);qualified=sum(m['coverage']>=p['min_month_coverage'] for m in monthly)
  profile=dict(item_code=name,train_months_at_minimum_coverage=qualified,monthly_train_coverage=monthly,qualified_hours=int(valid.sum()))
  summary['channel_profiles'].append(profile)
  if selected is None and qualified>=p['min_train_months']:selected=j
 if selected is None:summary['reason_codes']=['TEN_YEAR_EFFECTIVE_TARGET_COVERAGE_NOT_VERIFIED'];return summary
 valid=np.isfinite(means[:,selected]);summary['item_code']=ie_schema['fields']['tide']['native_item_code'] if ie_schema else TIDES[selected];summary['target_array_index']=selected;summary['years_with_finite']=sorted({(BASE+timedelta(hours=int(h))).year for h in serial[valid]})
 a,b,c=(_serial(p[k]) for k in ['train_end','validation_end','target_tail_end']);start=_serial(p['train_start'])
 summary.update(train_qualified_hours=int(valid[(serial>=start)&(serial<a)].sum()),validation_qualified_hours=int(valid[(serial>=a)&(serial<b)].sum()),test_qualified_hours=int(valid[(serial>=b)&(serial<c)].sum()))
 common=valid&np.isfinite(means[:,7])&np.isfinite(means[:,8])&np.isfinite(means[:,10])&np.isfinite(means[:,11]);monthly=_month_coverage(serial,common,p['train_start'],p['train_end']);summary['multivariate_train_months_at_minimum_coverage']=sum(m['coverage']>=p['min_month_coverage'] for m in monthly)
 rows,splits=_common_indices(serial,means,selected,p,True);univar_rows,univar_splits=_common_indices(serial,means,selected,p,False)
 summary.update(common_split_origins={k:len(v) for k,v in splits.items()},common_test_origins=len(splits['TEST']),univariate_only_split_origins={k:len(v) for k,v in univar_splits.items()},univariate_only_population='SEPARATE_NOT_COMPARABLE_TO_MULTIVARIATE_COMMON_MASK')
 fit_targets=sorted({h for i in splits['TRAIN'] for h in rows[i]['target_serial']});fit_months=sorted({_clock(h)[:7] for h in fit_targets})
 summary.update(effective_training_months=len(fit_months),effective_fit_months=fit_months,actual_fit_target_first=_clock(fit_targets[0]) if fit_targets else None,actual_fit_target_last=_clock(fit_targets[-1]) if fit_targets else None,source_policy_sha256=digest(p),source_schema_sha256s=sorted({r['schema_sha256'] for r in receipts}),source_sha256s=[r['source']['sha256'] for r in receipts])
 if len(fit_months)<p['min_train_months']:summary['reason_codes'].append('ACTUAL_FIT_TARGET_MONTHS_BELOW_TEN_YEARS')
 if not fit_targets or _native(_clock(fit_targets[-1]))<_native(_clock(fit_targets[0])).replace(year=_native(_clock(fit_targets[0])).year+10):summary['reason_codes'].append('ACTUAL_FIT_TARGET_SPAN_BELOW_TEN_YEARS')
 if not p['wind_direction_evidence'] and not ie_schema:summary['reason_codes'].append('WIND_DIRECTION_DEGREES_UNCONFIRMED')
 if summary['multivariate_train_months_at_minimum_coverage']<p['min_train_months']:summary['reason_codes'].append('TEN_YEAR_EFFECTIVE_MULTIVARIATE_COVERAGE_NOT_VERIFIED')
 if any(not v for v in splits.values()):summary['reason_codes'].append('COMMON_ORIGIN_POPULATION_EMPTY')
 summary['readiness_status']='READY' if not summary['reason_codes'] else 'UNIVARIATE_ONLY_SEPARATE_STUDY_REQUIRED'
 return summary


def prepare_all(plan,output_root,*,progress_callback=None):
 _verified_plan(plan);root=Path(output_root);root.mkdir(parents=True,exist_ok=True);files=plan['source_files'];by_station=defaultdict(list);all_files=defaultdict(list)
 for entry in files:by_station[entry['station_code']].append(entry)
 for entry in plan['all_source_files']:all_files[entry['station_code']].append(entry)
 states={}
 for code in plan['station_codes']:
  family='LEGACY_RAW_SCIENCE_STATION' if code in plan['policy'].get('ie_source_schemas',{}) else 'LEGACY_RAW_TIDE_SQL_EXPORT' if code in by_station else 'LEGACY_RAW_SCIENCE_STATION' if any(_family(f)=='LEGACY_RAW_SCIENCE_STATION' for f in all_files[code]) else 'OTHER_SOURCE_SCHEMA_PENDING' if all_files[code] else 'REGISTRY_METADATA_ONLY'
  reasons=['SOURCE_CONTENT_PENDING'] if code in by_station else ['TEN_YEAR_TRAIN_ARCHIVE_PERIOD_INSUFFICIENT'] if code in plan['policy'].get('ie_source_schemas',{}) else ['IE_TIDE_CHANNEL_REQUIRES_DEDICATED_MAPPING','FAMILY_SCHEMA_NOT_IMPLEMENTED'] if family=='LEGACY_RAW_SCIENCE_STATION' else ['TARGET_SCHEMA_NOT_VERIFIED'] if all_files[code] else ['SOURCE_NOT_FOUND','TEN_YEAR_NOT_VERIFIED']
  states[code]=dict(station_code=code,source_family=family,item_code=None,readiness_status='QUEUED' if code in by_station else 'BLOCKED',years_with_finite=[],train_qualified_hours=None,validation_qualified_hours=None,test_qualified_hours=None,common_test_origins=None,reason_codes=reasons)
 readiness=dict(schema_version=VERSION,complete=False,status='PREPARING',station_count=len(states),source_files=len(files),source_bytes=sum(f['bytes'] for f in files),inventory_source_files=len(plan['all_source_files']),inventory_source_bytes=sum(f['bytes'] for f in plan['all_source_files']),attempted_files=0,verified_files=0,failed_files=0,scanned_files=0,scanned_bytes=0,verified_bytes=0,scanned_files_semantics='ATTEMPTED_SOURCE_FILES_NOT_SUCCESSFUL_VALIDATIONS',producer_module_sha256_at_import=PRODUCER_MODULE_SHA256_AT_IMPORT,plan_sha256=plan['plan_sha256'],stations=list(states.values()),training_performed=False,performance_evaluated=False,source_units_approved=False,source_qc_approved=False,physical_sensor_continuity_approved=False,registry_universe_meaning='METADATA_ENTITIES_UNION_EXACT_SOURCE_CODES_NOT_CURRENT_OPERATIONAL_STATION_COUNT')
 def publish():
  readiness['stations']=[states[c] for c in plan['station_codes']];readiness['updated_at']=now();_save(root/'all-station-readiness.json',readiness)
  if progress_callback:progress_callback({k:readiness[k] for k in ['station_count','source_files','attempted_files','verified_files','failed_files','scanned_files','scanned_bytes','status']})
 publish();prior_path=root/'legacy-source-inventory.json';prior=json.loads(prior_path.read_bytes()) if prior_path.exists() else {};prior_files={f['relative'].replace('\\','/'):f for f in prior.get('files',[])};receipts={};errors=[]
 for code in sorted(by_station):
  receipts[code]=[];failed=False;states[code]['readiness_status']='SCANNING';publish()
  for entry in sorted(by_station[code],key=lambda f:_year(f)):
   try:
    receipts[code].append(_hourly_cache_file(plan,entry,root,prior_files.get(entry['relative'].replace('\\','/'))));readiness['verified_files']+=1;readiness['verified_bytes']+=entry['bytes']
   except Exception as error:
    failed=True;readiness['failed_files']+=1;errors.append(dict(station_code=code,year=_year(entry),code='SOURCE_PARSE_FAILED' if type(error).__name__ in ('ParserException','BinderException','ConversionException','InvalidInputException') else 'SOURCE_PREPARATION_FAILED',error_type=type(error).__name__))
   readiness['attempted_files']+=1;readiness['scanned_files']=readiness['attempted_files'];readiness['scanned_bytes']+=entry['bytes'];publish()
  states[code]=_station_summary(code,receipts[code],plan,failed)
  if failed and any(e['station_code']==code and e['code']=='SOURCE_PARSE_FAILED' for e in errors):states[code]['reason_codes']=['SOURCE_PARSE_FAILED']
  _save(root/('station-'+code+'-private.json'),dict(plan_sha256=plan['plan_sha256'],summary=states[code],receipts=receipts[code],errors=[e for e in errors if e['station_code']==code]));publish()
 readiness.update(complete=True,status='PREPARATION_COMPLETE_WITH_EXPLICIT_BLOCKERS',ready_station_count=sum(s['readiness_status']=='READY' for s in states.values()),blocked_station_count=sum(s['readiness_status']!='READY' for s in states.values()),preparation_error_count=len(errors));publish()
 return readiness


def build_design_matrix(plan,station_codes,output_root,*,lookback_hours,feature_variant,common_multivariate=True,max_bytes=None,include_splits=('TRAIN','VALIDATION')):
 _verified_plan(plan)
 if lookback_hours not in LOOKBACKS or feature_variant not in ('UNIVARIATE','MULTIVARIATE') or len(set(station_codes))!=len(station_codes):raise ValueError('UNDECLARED_MATRIX_CONFIGURATION')
 if not include_splits or len(set(include_splits))!=len(include_splits) or any(s not in ('TRAIN','VALIDATION','TEST') for s in include_splits):raise ValueError('INVALID_EXPLICIT_SPLIT_ACCESS')
 p=plan['policy'];budget=max_bytes or p['memory_budget_bytes'];previews=[];total=0;common_membership=[]
 for code in station_codes:
  if code not in plan['station_codes']:raise ValueError('STATION_NOT_IN_ALL_SCOPE')
  saved=json.loads(_safe(Path(output_root)/('station-'+code+'-private.json'),output_root).read_bytes());summary=saved['summary']
  if saved['plan_sha256']!=plan['plan_sha256'] or not summary['item_code']:raise ValueError('STATION_DATA_NOT_READY')
  if common_multivariate and summary['readiness_status']!='READY':raise ValueError('COMMON_MULTIVARIATE_POPULATION_BLOCKED')
  serial,means=_load_station(saved['receipts']);target=summary.get('target_array_index',TIDES.index(summary['item_code']) if summary['item_code'] in TIDES else -1)
  if not 0<=target<7:raise ValueError('TARGET_ARRAY_IDENTITY_NOT_VERIFIED')
  members,splits=_common_indices(serial,means,target,p,common_multivariate)
  common_membership.extend(dict(station_code=code,item_code=summary['item_code'],origin_serial=m['origin_serial'],target_serial=m['target_serial'],split=m['split']) for m in members)
  members=[m for m in members if m['split'] in include_splits];total+=len(members);previews.append((code,serial,means,target,members,summary))
 dimensions=1 if feature_variant=='UNIVARIATE' else 5;estimate=total*(lookback_hours*dimensions+3*3)*8
 if estimate>budget:raise ValueError('RESOURCE_BLOCKED_MATRIX_BYTE_BUDGET_NO_IMPLICIT_SHRINK')
 x=np.empty((total,lookback_hours*dimensions));y=np.empty((total,3));persistence=np.empty_like(y);seasonal=np.empty_like(y);origins=[];targets=[];sites=[];seasonal_times=[];membership=[];splits={k:[] for k in ['TRAIN','VALIDATION','TEST']};harmonic_t=[];harmonic_y=[];harmonic_s=[];offset=0
 for code,serial,means,target,members,summary in previews:
  selected=[target] if dimensions==1 else [target,7,8,10,11]
  for member in members:
   i=member['origin_index'];x[offset]=means[i-lookback_hours+1:i+1,selected].reshape(-1);y[offset]=means[member['target_indices'],target];persistence[offset]=means[i,target];seasonal[offset]=means[i,target]
   origin=_clock(member['origin_serial']);target_times=[_clock(h) for h in member['target_serial']];origins.append(origin);targets.append(target_times);sites.append(code);seasonal_times.append([origin]*3);splits[member['split']].append(offset)
   membership.append(dict(station_code=code,item_code=summary['item_code'],origin_serial=member['origin_serial'],target_serial=member['target_serial'],split=member['split'],pair_id=digest(dict(station=code,item=summary['item_code'],origin=member['origin_serial'],targets=member['target_serial'],plan_sha256=plan['plan_sha256']))));offset+=1
  mask=np.isfinite(means[:,target])&(serial>_serial(p['train_start']))&(serial<_serial(p['train_end']))
  harmonic_t.extend(_clock(h) for h in serial[mask]);harmonic_y.extend(means[mask,target].tolist());harmonic_s.extend([code]*int(mask.sum()))
 names=['tide_hour_mean'] if dimensions==1 else ['tide_hour_mean','air_pressure_hour_mean','wind_speed_hour_mean','conditional_wind_direction_mean_sin','conditional_wind_direction_mean_cos']
 metadata=dict(plan_sha256=plan['plan_sha256'],stations=station_codes,lookback_hours=lookback_hours,feature_variant=feature_variant,feature_names=names,observation_dimensions=dimensions,target_dimensions=3,horizons_minutes=[h*60 for h in HORIZON_HOURS],cadence_seconds=3600,input_spacing_seconds=3600,estimated_array_bytes=estimate,common_population='MAX168H_MULTIVARIATE_INTERSECTION' if common_multivariate else 'UNIVARIATE_ONLY_SEPARATE_NOT_COMPARABLE',common_population_sha256=digest(common_membership),common_split_counts={s:sum(m['split']==s for m in common_membership) for s in ('TRAIN','VALIDATION','TEST')},included_splits=list(include_splits),membership_sha256=digest(membership),split_counts={k:len(v) for k,v in splits.items()},target_definition='COMPLETED_NATIVE_HOUR_MEAN_NOT_INSTANTANEOUS_TIDE',seasonal_reference='DAILY24H_CAUSAL_NAIVE_EQUALS_PERSISTENCE_FOR_INTEGER_DAY_HORIZONS',source_units_approved=False,source_qc_approved=False,physical_sensor_continuity_approved=False,training_performed=False,performance_evaluated=False)
 return dict(x=x,y=y,persistence=persistence,seasonal_x=seasonal,seasonal_source_times=seasonal_times,origin_times=origins,target_times=targets,station_ids=sites,splits=splits,membership=membership,harmonic_times=harmonic_t,harmonic_values=np.asarray(harmonic_y),harmonic_station_ids=harmonic_s,metadata=metadata,files={})
