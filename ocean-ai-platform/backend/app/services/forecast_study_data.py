"""Private actual-source preparation for a predeclared 2025 seasonal tide study.

This module computes no model performance, grants no approval and exposes no API.
Sparse input clocks are exact raw rows, not averaged or interpolated observations.
Origin stride and input spacing are separate from the native target cadence.
"""
from __future__ import annotations
from collections import Counter,defaultdict
from datetime import datetime,timedelta
from pathlib import Path
import gzip,hashlib,json,math,re,secrets
import numpy as np
from app.services import prediction_lab_data as source

VERSION='seasonal-forecast-study-data-1'
HORIZONS=(1,10,30,60,180,360,720,1440,2880,4320)
LIMITS=dict(max_month_rows=80000,max_lookback_steps=1440,max_feature_values=12000000,max_horizon_minutes=4320)
LIMITATIONS=[
 'Native source timezone, unit/scale/datum and source QC interpretation remain unapproved.',
 'An identical source/station/item/depth code does not prove physical sensor continuity or valid installation periods.',
 'Retrospective availability filtering does not establish receive-time online availability.',
 'Study year 2025 is separate from the previously inspected July 2026 TEST outcomes.',
]

def _canonical(value):return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode('utf8')
def _digest(value):return hashlib.sha256(_canonical(value)).hexdigest()
def _hash(path):
 with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()
def _native(value):
 if not isinstance(value,str):raise ValueError('EXPLICIT_NATIVE_CLOCK_REQUIRED')
 try:at=datetime.fromisoformat(value)
 except ValueError:raise ValueError('INVALID_NATIVE_CLOCK') from None
 if at.tzinfo is not None:raise ValueError('NATIVE_CLOCK_OFFSET_NOT_ACCEPTED')
 return at
def _stamp(at):return at.isoformat(sep=' ')
def _next_month(at):return at.replace(year=at.year+1,month=1) if at.month==12 else at.replace(month=at.month+1)
def _bounded(value,low,high,name):
 if type(value) is not int or not low<=value<=high:raise ValueError(name+'_OUT_OF_BOUNDS')
 return value
def _identity(choice):return (choice['source'],choice['station'],choice['item'],_canonical(choice['grain']).decode())
def _safe(root,*parts):
 root=Path(root).absolute()
 for p in [root,*root.parents]:
  if p.is_symlink() or getattr(p,'is_junction',lambda:False)():raise ValueError('STUDY_CACHE_REPARSE_REJECTED')
 path=root.joinpath(*parts)
 if not path.resolve().is_relative_to(root.resolve()):raise ValueError('STUDY_CACHE_PATH_REJECTED')
 for p in [path,*path.parents]:
  if p.is_symlink() or getattr(p,'is_junction',lambda:False)():raise ValueError('STUDY_CACHE_REPARSE_REJECTED')
  if p==root:break
 return path
def _immutable(path,binary):
 path.parent.mkdir(parents=True,exist_ok=True)
 if path.exists():
  if path.read_bytes()!=binary:raise ValueError('STUDY_IMMUTABLE_FILE_CHANGED')
 else:
  with path.open('xb') as stream:stream.write(binary)
 return dict(path=str(path),sha256=hashlib.sha256(binary).hexdigest(),bytes=len(binary))


def discover_channels(*,year=2025,month_numbers=(1,4,7,10),station_ids=None,source='GR_OBS_ST',item='TIDE_LEVEL_VEGA'):
 if year!=2025:raise ValueError('STUDY_REQUIRES_NEW_2025_COHORTS')
 if len(set(month_numbers))!=4 or any(type(m) is not int or not 1<=m<=12 for m in month_numbers):raise ValueError('FOUR_DISTINCT_SEASON_MONTHS_REQUIRED')
 months=[f'{year}-{m:02d}' for m in sorted(month_numbers)];registries={month:globals()['source'].catalog(month) for month in months}
 grouped={month:{_identity(c):c for c in packet['choices'] if c.get('kind')=='TIDE' and c['source']==source and c['item']==item and (station_ids is None or c['station'] in station_ids)} for month,packet in registries.items()}
 common=set.intersection(*(set(p) for p in grouped.values()))
 identities=sorted(common);choices=[grouped[m][identity] for identity in identities for m in months]
 return dict(schema_version=VERSION,year=year,months=months,common_exact_channels=len(common),choices=choices,catalog_sha256_by_month={m:p['catalog_sha256'] for m,p in registries.items()},performance_evaluated=False,limitations=LIMITATIONS.copy())


def make_spec(choices,*,lookback_steps=144,input_spacing_seconds=600,origin_stride_minutes=10,horizons_minutes=HORIZONS,seasonal_period_minutes=1440,min_split_origins=20,forecast_gap_policy='REQUIRE_NATIVE_CONTIGUITY',expected_native_cadence_seconds=60):
 if not isinstance(choices,list) or not choices:raise ValueError('EXACT_ACTUAL_CHOICES_REQUIRED')
 lookback=_bounded(lookback_steps,2,1440,'LOOKBACK');spacing=_bounded(input_spacing_seconds,1,86400,'INPUT_SPACING_SECONDS')
 stride=_bounded(origin_stride_minutes,1,1440,'ORIGIN_STRIDE_MINUTES');period=_bounded(seasonal_period_minutes,1,4320,'SEASONAL_PERIOD_MINUTES')
 minimum=_bounded(min_split_origins,1,10000,'MIN_SPLIT_ORIGINS');native=_bounded(expected_native_cadence_seconds,1,86400,'NATIVE_CADENCE')
 horizons=list(horizons_minutes)
 if not 1<=len(horizons)<=10 or any(type(h) is not int or h not in HORIZONS for h in horizons) or horizons!=sorted(set(horizons)):raise ValueError('FIXED_EXACT_HORIZONS_REQUIRED')
 if spacing%native or (stride*60)%native or any((h*60)%native for h in horizons):raise ValueError('INPUT_ORIGIN_TARGET_CLOCKS_MUST_MATCH_NATIVE_GRID')
 if forecast_gap_policy not in ('REQUIRE_NATIVE_CONTIGUITY','EXACT_TARGETS_ONLY'):raise ValueError('FORECAST_GAP_POLICY_INVALID')
 by_station=defaultdict(list);seen=set();cohorts=[]
 for choice in choices:
  if choice.get('kind')!='TIDE' or not str(choice.get('month','')).startswith('2025-') or not re.fullmatch(r'[0-9a-f]{64}',str(choice.get('choice_id',''))):raise ValueError('ONLY_EXACT_2025_ACTUAL_TIDE_CHOICES_SUPPORTED')
  if choice['choice_id'] in seen:raise ValueError('DUPLICATE_STUDY_CHOICE')
  seen.add(choice['choice_id']);by_station[choice['station']].append(choice)
  first=datetime.fromisoformat(choice['month']+'-01 00:00:00');last=_next_month(first)
  cohorts.append(dict(choice=json.loads(_canonical(choice)),start=_stamp(first),train_end=_stamp(first.replace(day=19)),validation_end=_stamp(first.replace(day=25)),end=_stamp(last)))
 months={c['choice']['month'] for c in cohorts}
 if len(by_station)<3 or len(months)!=4 or len(cohorts)!=len(by_station)*4:raise ValueError('AT_LEAST_THREE_STATIONS_TIMES_FOUR_MONTHS_REQUIRED')
 for station,members in by_station.items():
  if len({_identity(c) for c in members})!=1 or {c['month'] for c in members}!=months:raise ValueError('SOURCE_STATION_ITEM_GRAIN_MUST_REMAIN_EXACT_ACROSS_SEASONS')
 return dict(schema_version=VERSION,year=2025,cohorts=sorted(cohorts,key=lambda c:(c['choice']['station'],c['choice']['month'])),lookback_steps=lookback,input_spacing_seconds=spacing,history_span_minutes=(lookback-1)*spacing/60,expected_native_cadence_seconds=native,origin_stride_minutes=stride,origin_alignment='MONTH_START_NATIVE_CLOCK',horizons_minutes=horizons,seasonal_period_minutes=period,min_split_origins=minimum,forecast_gap_policy=forecast_gap_policy,feature_gap_policy='EXACT_REQUESTED_INPUT_CLOCKS_ONLY_NO_AGGREGATION_OR_INTERPOLATION',split_policy='ORIGIN_AND_ALL_TARGETS_IN_SAME_CHRONOLOGICAL_PARTITION',selection_scope='VALIDATION_ONLY_TEST_NEVER_USED_FOR_STRIDE_OR_CONFIGURATION',performance_evaluated_at_freeze=False,development_only=True,production_eligible=False,source_approved=False,physical_sensor_continuity_confirmed=False,limits=LIMITS.copy(),limitations=LIMITATIONS.copy())


def freeze_spec(root,spec):
 if 'spec_sha256' in spec:
  original_sha=spec['spec_sha256'];spec={k:v for k,v in spec.items() if k!='spec_sha256'}
  if original_sha!=_digest(spec):raise ValueError('STUDY_SPEC_HASH_DOES_NOT_MATCH_FIXED_SCHEMA')
 # Revalidate supplied config before assigning any trust to a disk specification.
 expected=make_spec([c['choice'] for c in spec['cohorts']],**{k:spec[k] for k in ('lookback_steps','input_spacing_seconds','origin_stride_minutes','horizons_minutes','seasonal_period_minutes','min_split_origins','forecast_gap_policy','expected_native_cadence_seconds')})
 if spec!=expected:raise ValueError('STUDY_SPEC_DOES_NOT_MATCH_FIXED_SCHEMA')
 sha=_digest(spec);frozen={**spec,'spec_sha256':sha}
 _immutable(_safe(root,'spec-'+sha+'.json'),_canonical(frozen))
 return frozen


def _verify_files(files):
 if not files:raise ValueError('STRICT_SOURCE_FILES_REQUIRED')
 for entry in files:
  for key,hash_key in (('path','sha256'),('manifest_path','manifest_sha256')):
   path=Path(entry[key]);_safe(path.parent,path.name)
   if _hash(path)!=entry[hash_key]:raise ValueError('STUDY_SOURCE_OR_MANIFEST_CHANGED')
  if Path(entry['path']).stat().st_size!=entry['bytes']:raise ValueError('STUDY_SOURCE_SIZE_CHANGED')


def _cached_source(cohort,cache_root):
 choice=cohort['choice'];registry=source.catalog(choice['month'])
 current=next((c for c in registry['choices'] if c['choice_id']==choice['choice_id']),None)
 if current!=choice:raise ValueError('STUDY_SOURCE_CHOICE_STALE')
 path=_safe(cache_root,'source-cache',choice['choice_id']+'.json.gz')
 if path.exists():
  try:
   with gzip.open(path,'rb') as stream:binary=stream.read(256*1024*1024+1)
   if len(binary)>256*1024*1024:raise ValueError('STUDY_SOURCE_CACHE_SIZE_BOUND_EXCEEDED')
   envelope=json.loads(binary)
  except (OSError,ValueError,EOFError):raise ValueError('STUDY_SOURCE_CACHE_CORRUPT') from None
  packet=envelope['packet']
  if envelope['packet_sha256']!=_digest(packet) or packet['choice']!=choice:raise ValueError('STUDY_SOURCE_CACHE_HASH_MISMATCH')
  _verify_files(packet['files'])
 else:
  packet=source.load_series(choice['choice_id'],cohort['start'],cohort['end'],max_rows=80000)
  if packet['choice']!=choice or packet.get('catalog_sha256')!=registry['catalog_sha256']:raise ValueError('STUDY_LOADED_SOURCE_CHOICE_STALE')
  _verify_files(packet['files']);_immutable(path,gzip.compress(_canonical(dict(packet=packet,packet_sha256=_digest(packet))),mtime=0))
 if not isinstance(packet.get('rows'),list) or len(packet['rows'])>80000:raise ValueError('STUDY_MONTH_ROW_LIMIT_EXCEEDED')
 return packet,dict(path=str(path),sha256=_hash(path),bytes=path.stat().st_size)


def build_windows(packet,spec,choice_id):
 """Build exact-clock sparse-input/common-horizon arrays without fitting models."""
 cohort=next((c for c in spec['cohorts'] if c['choice']['choice_id']==choice_id),None)
 if not cohort or packet['choice']!=cohort['choice']:raise ValueError('STUDY_PACKET_SCOPE_MISMATCH')
 spec_sha=spec.get('spec_sha256');body={k:v for k,v in spec.items() if k!='spec_sha256'}
 if spec_sha!=_digest(body):raise ValueError('STUDY_SPEC_HASH_MISMATCH')
 if len(packet['rows'])>80000:raise ValueError('STUDY_MONTH_ROW_LIMIT_EXCEEDED')
 start,end,a,b=(_native(cohort[k]) for k in ('start','end','train_end','validation_end'))
 counts=Counter(raw_rows=len(packet['rows']));groups=defaultdict(list)
 for row in packet['rows']:
  try:at=_native(row.get('observed_at_native'))
  except ValueError:counts['invalid_clock']+=1;continue
  if not start<=at<end:counts['outside_window']+=1;continue
  groups[at].append(row)
 clean=[]
 file_shas={f['sha256'] for f in packet['files']}
 for at,members in sorted(groups.items()):
  if len(members)!=1:counts['duplicate_clock_rows']+=len(members);continue
  row=members[0];value=row.get('value')
  if value is None or isinstance(value,bool):counts['missing_or_nonfinite_value']+=1;continue
  try:value=float(value)
  except (TypeError,ValueError):counts['missing_or_nonfinite_value']+=1;continue
  if not math.isfinite(value):counts['missing_or_nonfinite_value']+=1;continue
  if not isinstance(row.get('row_id'),str) or not row.get('source_refs') or any(ref.get('sha256') not in file_shas or not isinstance(ref.get('locator'),str) for ref in row['source_refs']):raise ValueError('STRICT_RAW_ROW_LINEAGE_REQUIRED')
  clean.append(dict(row_id=row['row_id'],observed_at_native=_stamp(at),value=value,source_refs=row['source_refs']))
 if len({r['row_id'] for r in clean})!=len(clean):raise ValueError('SOURCE_ROW_ID_REUSED')
 times=[_native(r['observed_at_native']) for r in clean]
 deltas=Counter((right-left).total_seconds() for left,right in zip(times,times[1:]) if left<right<a)
 if not deltas:raise ValueError('TRAIN_NATIVE_CLOCK_CADENCE_UNAVAILABLE')
 cadence=min(deltas,key=lambda delta:(-deltas[delta],delta))
 if cadence!=spec['expected_native_cadence_seconds']:raise ValueError('SOURCE_NATIVE_CADENCE_DIFFERS_FROM_FROZEN_PLAN')
 by_time={t:i for i,t in enumerate(times)};breaks=[0]
 for left,right in zip(times,times[1:]):breaks.append(breaks[-1]+int((right-left).total_seconds()!=cadence))
 lookback=spec['lookback_steps'];horizons=spec['horizons_minutes'];period=timedelta(minutes=spec['seasonal_period_minutes']);membership=[];x=[];y=[];persistence=[];seasonal=[];splits={key:[] for key in ('TRAIN','VALIDATION','TEST')}
 offsets=np.arange(lookback-1,-1,-1)*spec['input_spacing_seconds'];stride=spec['origin_stride_minutes']*60
 for i,origin in enumerate(times):
  if (origin-start).total_seconds()%stride:counts['origin_stride_not_selected']+=1;continue
  targets=[origin+timedelta(minutes=h) for h in horizons]
  if max(targets)>=end:counts['target_outside_window']+=1;continue
  split='TRAIN' if origin<a else 'VALIDATION' if origin<b else 'TEST'
  boundary=a if split=='TRAIN' else b if split=='VALIDATION' else end
  if max(targets)>=boundary:counts['split_boundary_purge']+=1;continue
  feature_times=[origin-timedelta(seconds=int(v)) for v in offsets];feature_indices=[by_time.get(t) for t in feature_times]
  if any(index is None for index in feature_indices):counts['missing_exact_input_clock']+=1;continue
  target_indices=[by_time.get(t) for t in targets]
  if any(index is None for index in target_indices):counts['missing_exact_target_clock']+=1;continue
  interval_has_gap=breaks[target_indices[-1]]!=breaks[i]
  if interval_has_gap:
   counts['origins_with_native_gap_before_max_target']+=1
   if spec['forecast_gap_policy']=='REQUIRE_NATIVE_CONTIGUITY':counts['forecast_interval_gap_excluded']+=1;continue
  seasonal_times=[t-period*max(1,math.ceil((t-origin)/period)) for t in targets];seasonal_indices=[by_time.get(t) for t in seasonal_times]
  if any(index is None or index>i for index in seasonal_indices):counts['missing_causal_seasonal_reference']+=1;continue
  if (len(membership)+1)*lookback>LIMITS['max_feature_values']:raise ValueError('STUDY_FEATURE_MATRIX_BOUND_EXCEEDED')
  # Source-list indices may jump over missing unsampled native rows. Preserve
  # explicit sparse indices instead of claiming one contiguous source range.
  member=dict(origin_time=_stamp(origin),origin_index=i,feature_indices=feature_indices,feature_first_time=_stamp(feature_times[0]),feature_last_time=_stamp(origin),feature_count=lookback,input_spacing_seconds=spec['input_spacing_seconds'],target_times=[_stamp(t) for t in targets],target_indices=target_indices,seasonal_times=[_stamp(t) for t in seasonal_times],seasonal_indices=seasonal_indices,split=split,native_gap_before_max_target=interval_has_gap)
  member['pair_id']=_digest(dict(choice_id=choice_id,spec_sha256=spec_sha,**member))
  splits[split].append(len(membership));membership.append(member)
  x.append([clean[j]['value'] for j in feature_indices]);y.append([clean[j]['value'] for j in target_indices]);persistence.append([clean[i]['value']]*len(horizons));seasonal.append([clean[j]['value'] for j in seasonal_indices])
 counts['usable_source_rows']=len(clean);counts['examples']=len(membership)
 split_counts={k:len(v) for k,v in splits.items()};minimum=spec['min_split_origins']
 insufficient=[k for k,v in split_counts.items() if v<minimum]
 metadata=dict(schema_version=VERSION,choice=packet['choice'],spec_sha256=spec_sha,source_files=packet['files'],source_rows=len(clean),examples=len(membership),split_counts=split_counts,split_boundaries={k:cohort[k] for k in ('start','train_end','validation_end','end')},cadence_seconds=cadence,target_native_cadence_seconds=cadence,cadence_fit='TRAIN_CLOCKS_ONLY',train_clock_interval_histogram=[dict(seconds=k,count=v) for k,v in sorted(deltas.items())],lookback_steps=lookback,input_spacing_seconds=spec['input_spacing_seconds'],history_span_minutes=spec['history_span_minutes'],origin_stride_minutes=spec['origin_stride_minutes'],horizons_minutes=horizons,exclusions=dict(counts),feature_gap_policy=spec['feature_gap_policy'],forecast_gap_policy=spec['forecast_gap_policy'],minimum_split_origins=minimum,availability_status='READY' if not insufficient else 'INSUFFICIENT_'+ '_'.join(insufficient),performance_evaluated=False,unit=packet['choice'].get('unit'),clock_basis=packet['choice'].get('clock_basis'),physical_sensor_continuity_confirmed=False,production_eligible=False,limitations=LIMITATIONS.copy())
 arrays=dict(x=np.asarray(x,dtype=np.float64).reshape(-1,lookback),y=np.asarray(y,dtype=np.float64).reshape(-1,len(horizons)),persistence=np.asarray(persistence,dtype=np.float64).reshape(-1,len(horizons)),seasonal_x=np.asarray(seasonal,dtype=np.float64).reshape(-1,len(horizons)))
 return dict(metadata=metadata,source_rows=clean,membership=membership,splits=splits,**arrays)


def prepare_window(spec,choice_id,cache_root):
 if spec.get('spec_sha256')!=_digest({k:v for k,v in spec.items() if k!='spec_sha256'}):raise ValueError('STUDY_SPEC_HASH_MISMATCH')
 if not re.fullmatch(r'[0-9a-f]{64}',str(choice_id)):raise ValueError('STUDY_CHOICE_ID_INVALID')
 cohort=next((c for c in spec['cohorts'] if c['choice']['choice_id']==choice_id),None)
 if cohort is None:raise ValueError('STUDY_CHOICE_NOT_FROZEN')
 packet,cache=_cached_source(cohort,cache_root);dataset=build_windows(packet,spec,choice_id)
 folder=_safe(cache_root,'windows',spec['spec_sha256'],choice_id);folder.mkdir(parents=True,exist_ok=True)
 lineage=dict(metadata=dataset['metadata'],source_rows=dataset['source_rows'],membership=dataset['membership'],splits=dataset['splits'],source_cache=cache)
 lineage_descriptor=_immutable(folder/'lineage.json',_canonical(lineage))
 array_path=folder/'arrays.npz'
 arrays={k:dataset[k] for k in ('x','y','persistence','seasonal_x')}
 if array_path.exists():
  with np.load(array_path,allow_pickle=False) as saved:
   if set(saved.files)!=set(arrays) or any(not np.array_equal(saved[k],v) for k,v in arrays.items()):raise ValueError('STUDY_IMMUTABLE_ARRAYS_CHANGED')
 else:
  # Keep the temporary basename shorter than arrays.npz for Windows workspaces
  # whose two SHA directories already approach the native path-length limit.
  temporary=folder/('a'+secrets.token_hex(3))
  with temporary.open('xb') as stream:np.savez_compressed(stream,**arrays)
  temporary.replace(array_path)
 array_descriptor=dict(path=str(array_path),sha256=_hash(array_path),bytes=array_path.stat().st_size)
 receipt=dict(schema_version=VERSION,choice_id=choice_id,spec_sha256=spec['spec_sha256'],metadata_sha256=_digest(dataset['metadata']),membership_sha256=_digest(dataset['membership']),lineage=lineage_descriptor,arrays=array_descriptor,source_cache=cache,split_counts=dataset['metadata']['split_counts'],availability_status=dataset['metadata']['availability_status'],performance_evaluated=False,operational_writes=0)
 receipt['dataset_sha256']=_digest(receipt)
 _immutable(folder/'receipt.json',_canonical(receipt));_verify_files(packet['files'])
 dataset['metadata']['dataset_sha256']=receipt['dataset_sha256'];dataset['files']=receipt
 return dataset
