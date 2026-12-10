"""Versioned whole-inventory typed data views, separate from frozen experiments.

Source/station/depth monthly hour statistics are shared. Case splits retain only
exact axes; tensors are reconstructed on demand, never duplicated per model.
TEST decoding requires a closed stage selector and an immutable expansion plan.
"""
from __future__ import annotations
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from functools import lru_cache
import gzip, hashlib, json, math, secrets, shutil, threading
import duckdb
import numpy as np
import pyarrow as pa

from app.services import all_observation_data as base
from app.services import fusion_expansion_catalog as catalog
from app.core.atomic_io import replace_with_retry

ROOT=catalog.ROOT
VERSION='fusion-expansion-data-2'
BENCHMARK_ROOT=Path('D:/AI_Observation/outputs/fusion-expansion-benchmarks-20261210')
MIN_FREE_BYTES=10*1024**3
ID=catalog.re.compile(r'fdata-[0-9a-f]{24}')
digest=catalog.digest
sha=catalog.sha
read=catalog.read
write=catalog.write
safe=catalog.safe
ExpansionError=catalog.ExpansionError


def producer_binding():
 return {Path(p).name:sha(p)for p in (__file__,catalog.__file__,base.__file__)}


@lru_cache(maxsize=2)
def _source_snapshot(path,mtime_ns,size,assets_path,assets_mtime_ns,assets_size):
 value=base.public_catalog();return value,base._private_assets(base.ROOT,value)


def _source():
 p=safe(base.ROOT/'inventory.json',base.ROOT);a=safe(base.ROOT/'source-assets.json',base.ROOT);s=p.stat();t=a.stat()
 return _source_snapshot(str(p),s.st_mtime_ns,s.st_size,str(a),t.st_mtime_ns,t.st_size)


def _space(root,required=0):
 p=Path(root);p.mkdir(parents=True,exist_ok=True)
 if shutil.disk_usage(p).free < MIN_FREE_BYTES+required:raise ExpansionError('RESOURCE_WAIT_DISK_FREE_BELOW_TEN_GIB',503)


def _npz(path,**arrays):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
 if any(np.asarray(v).dtype.hasobject for v in arrays.values()):raise ExpansionError('OBJECT_ARRAY_FORBIDDEN')
 if any(np.issubdtype(np.asarray(v).dtype,np.number)and not np.isfinite(v).all()for v in arrays.values()):raise ExpansionError('NONFINITE_ARRAY_FORBIDDEN')
 temp=path.with_name(path.name+'.'+secrets.token_hex(8)+'.tmp')
 with temp.open('xb')as f:np.savez_compressed(f,**arrays)
 if path.exists():
  with np.load(path,allow_pickle=False)as old:
   if set(old.files)!=set(arrays)or any(not np.array_equal(old[k],v)for k,v in arrays.items()):raise ExpansionError('IMMUTABLE_ARRAY_CHANGED')
  temp.unlink()
 else:replace_with_retry(temp,path)
 return dict(name=path.name,sha256=sha(path),bytes=path.stat().st_size)


def _gzip(path,value):
 path=Path(path);binary=gzip.compress(base.canonical(value),mtime=0)
 if path.exists():
  if path.read_bytes()!=binary:raise ExpansionError('IMMUTABLE_LINEAGE_CHANGED')
 else:
  temp=path.with_name(path.name+'.'+secrets.token_hex(8)+'.tmp');temp.write_bytes(binary);replace_with_retry(temp,path)
 return dict(name=path.name,sha256=sha(path),bytes=path.stat().st_size)


@contextmanager
def _connection(root):
 spill=Path(root)/'duckdb-spill';spill.mkdir(parents=True,exist_ok=True)
 con=duckdb.connect(':memory:',config={'threads':1,'memory_limit':'256MiB','temp_directory':str(spill),'max_temp_directory_size':'2GiB'})
 timer=threading.Timer(240,con.interrupt);timer.start()
 try:yield con
 finally:timer.cancel();con.close()


def _bounds(first,last):
 first=base._stamp(first)if isinstance(first,str)else first;last=base._stamp(last)if isinstance(last,str)else last
 if not first<last or last>datetime(2026,7,1):raise ExpansionError('PERIOD_OUTSIDE_FROZEN_EVALUATION_POLICY',422)
 while first<last:
  nxt=(first.replace(day=28,hour=0,minute=0,second=0,microsecond=0)+timedelta(days=4)).replace(day=1)
  end=min(nxt,last);yield first,end;first=end


def _direction_evidence(choice):
 refs=catalog.unit_references(choice)
 if not catalog.degree_reference(choice):raise ExpansionError('EXACT_SOURCE_DEGREE_REFERENCE_MISSING',422)
 for r in refs:
  path=Path('D:/AI_Observation/source/historical/spool(2001_2021)/00_sql')/r['sql']
  if sha(path)!=r['sql_sha256']:raise ExpansionError('DIRECTION_SQL_EVIDENCE_CHANGED')
 return refs


def _cached(path):
 receipt=read(path/'receipt.json')
 if receipt['receipt_sha256']!=digest({k:v for k,v in receipt.items()if k!='receipt_sha256'}):raise ExpansionError('HOUR_CACHE_RECEIPT_CHANGED')
 for d in (receipt['arrays'],receipt['lineage']):
  if Path(d['name']).name!=d['name']or sha(safe(path/d['name'],path))!=d['sha256']:raise ExpansionError('HOUR_CACHE_ARRAY_OR_LINEAGE_CHANGED')
 base._verify_files(receipt['source_files'])
 return receipt


def _month_cache(node,first,last,source_catalog,assets,output):
 """All supported channels at one exact node; policy-free sufficient statistics."""
 peers=[c for c in source_catalog['channels']if all(c[k]==node[k]for k in ('source','station','grain'))and catalog.classify(c)['eligibility_status'].startswith('SUPPORTED')]
 if not peers:raise ExpansionError('EXACT_NATIVE_NODE_HAS_NO_SUPPORTED_CHANNELS',422)
 files={f['file_index']:f for c in peers for f in base._select_assets(assets,c,first-timedelta(hours=1),last-timedelta(hours=1))};files=[files[k]for k in sorted(files)]
 if not files:raise ExpansionError('NATIVE_SOURCE_WINDOW_NOT_FOUND',422)
 base._verify_files(files)
 identity=dict(schema_version=VERSION,node={k:node[k]for k in ('source','station','grain')},first=first.isoformat(),last=last.isoformat(),choices=sorted(c['choice_id']for c in peers),files=[dict(file_index=f['file_index'],sha256=f['sha256'])for f in files],producer=producer_binding())
 key=digest(identity);folder=safe(Path(output)/'hour-cache'/key,output)
 if(folder/'receipt.json').exists():return _cached(folder)
 _space(output)
 mapping=[dict(choice_id=c['choice_id'],station_code=c['station'],item_code=c['item'],**c['grain'])for c in peers]
 semantics={c['item']:catalog.classify(c)['v2_type']for c in peers}
 for c in peers:
  if semantics[c['item']]=='CIRCULAR':_direction_evidence(c)
 with _connection(output)as con:
  base._normalize(con,files,node['source']);con.register('choice_map',pa.Table.from_pylist(mapping))
  join='n.station_code=c.station_code AND n.item_code=c.item_code'+''.join(' AND n.'+d+' IS NOT DISTINCT FROM c.'+d for d in base.DEPTH_KEYS)
  con.execute("CREATE TABLE selected AS SELECT c.choice_id,n.item_code,try_cast(n.clock_raw AS TIMESTAMP) native_clock,try_cast(n.value_raw AS DOUBLE) v,m.file_index,n.file_row_number,n.source_qc_raw,n.source_mq_raw FROM normalized n JOIN asset_map m USING(filename) JOIN choice_map c ON "+join+" WHERE regexp_full_match(CAST(n.clock_raw AS VARCHAR),?) AND try_cast(n.clock_raw AS TIMESTAMP)>=?::TIMESTAMP AND try_cast(n.clock_raw AS TIMESTAMP)<?::TIMESTAMP LIMIT 12000001",[base.CLOCK.pattern,(first-timedelta(hours=1)).isoformat(),(last-timedelta(hours=1)).isoformat()])
  raw_count=con.execute('SELECT count(*) FROM selected').fetchone()[0]
  if raw_count>12_000_000:raise ExpansionError('RESOURCE_WAIT_NODE_MONTH_RAW_ROW_BOUND',503)
  con.execute('CREATE TABLE clocks AS SELECT choice_id,item_code,native_clock,min(v)FILTER(WHERE isfinite(v)) v,min(v)FILTER(WHERE isfinite(v))<>max(v)FILTER(WHERE isfinite(v)) value_conflict,count(*) raw_rows FROM selected GROUP BY choice_id,item_code,native_clock')
  hist=con.execute('SELECT item_code,delta,count(*) FROM (SELECT item_code,epoch(native_clock-lag(native_clock)OVER(PARTITION BY item_code ORDER BY native_clock)) delta FROM clocks WHERE native_clock>=?::TIMESTAMP AND native_clock<?::TIMESTAMP) WHERE delta>0 GROUP BY item_code,delta ORDER BY item_code,delta',[first.isoformat(),last.isoformat()]).fetchall()
  rows=con.execute("SELECT item_code,date_trunc('hour',native_clock)+INTERVAL 1 HOUR hour_end,coalesce(avg(v),0),coalesce(avg(sin(radians(v)))FILTER(WHERE v>=0 AND v<=360),0),coalesce(avg(cos(radians(v)))FILTER(WHERE v>=0 AND v<=360),0),count(v),count(v)FILTER(WHERE v>=0 AND v<=360),count(*)FILTER(WHERE value_conflict),sum(raw_rows) FROM clocks GROUP BY item_code,hour_end ORDER BY hour_end,item_code").fetchall()
  known={c['item']for c in peers};pairs=[(s,d)for s,d in catalog.PAIR_CODES if s in known and d in known and semantics[s]=='SCALAR'and semantics[d]=='CIRCULAR']
  vector_rows=[]
  for speed,direction in pairs:
   for clock,x,y,count,conflicts in con.execute("SELECT date_trunc('hour',s.native_clock)+INTERVAL 1 HOUR hour_end,coalesce(avg(s.v*sin(radians(d.v)))FILTER(WHERE NOT coalesce(s.value_conflict,false)AND NOT coalesce(d.value_conflict,false)AND isfinite(s.v)AND d.v>=0 AND d.v<=360),0),coalesce(avg(s.v*cos(radians(d.v)))FILTER(WHERE NOT coalesce(s.value_conflict,false)AND NOT coalesce(d.value_conflict,false)AND isfinite(s.v)AND d.v>=0 AND d.v<=360),0),count(*)FILTER(WHERE NOT coalesce(s.value_conflict,false)AND NOT coalesce(d.value_conflict,false)AND isfinite(s.v)AND d.v>=0 AND d.v<=360),count(*)FILTER(WHERE s.value_conflict OR d.value_conflict) FROM clocks s JOIN clocks d ON s.native_clock=d.native_clock WHERE s.item_code=? AND d.item_code=? GROUP BY hour_end ORDER BY hour_end",[speed,direction]).fetchall():
    vector_rows.append(('DERIVED_VECTOR:'+speed+'+'+direction,clock,float(x),float(y),int(count),int(conflicts)))
  refs=defaultdict(list)
  for item,clock,index,low,high,count in con.execute("SELECT item_code,date_trunc('hour',native_clock)+INTERVAL 1 HOUR hour_end,file_index,min(file_row_number),max(file_row_number),count(*) FROM selected GROUP BY item_code,hour_end,file_index ORDER BY hour_end,item_code,file_index").fetchall():
   refs[(item,clock.isoformat())].append(dict(file_index=int(index),first_parquet_row_number=int(low),last_parquet_row_number=int(high),matching_raw_rows=int(count),locator='RANGE_PLUS_EXACT_NATIVE_CHANNEL_AND_HOUR_BIN_PREDICATE'))
  qc={name:[dict(literal=v,rows=int(n))for v,n in con.execute('SELECT '+name+',count(*) FROM selected GROUP BY '+name+' ORDER BY '+name+' NULLS FIRST').fetchall()]for name in ('source_qc_raw','source_mq_raw')}
 base._verify_files(files)
 # Invalid statistics use a marked zero storage placeholder; they never become
 # observations or model features. Qualification tests counts/conflicts first.
 records=[];lineage=[]
 for item,clock,mean,sine,cosine,count,angles,conflicts,raw in rows:
  if not first<=clock<last:continue
  row=dict(item=item,time=clock.isoformat(),mean=float(mean),sin=float(sine),cos=float(cosine),count=int(count),angle_count=int(angles),conflicts=int(conflicts),raw_rows=int(raw))
  row['row_id']=digest(dict(cache_id=key,**row,source_refs=refs[(item,row['time'])]));records.append(row)
  lineage.append(dict(row_id=row['row_id'],item=item,hour_end=row['time'],source_refs=refs[(item,row['time'])]))
 for item,clock,x,y,count,conflicts in vector_rows:
  if not first<=clock<last:continue
  speed,direction=item.split(':',1)[1].split('+');row=dict(item=item,time=clock.isoformat(),mean=x,sin=y,cos=0.,count=count,angle_count=count,conflicts=conflicts,raw_rows=0)
  row['row_id']=digest(dict(cache_id=key,**row));records.append(row)
  lineage.append(dict(row_id=row['row_id'],item=item,hour_end=row['time'],dependencies=[dict(item=i,source_refs=refs[(i,row['time'])])for i in (speed,direction)]))
 records.sort(key=lambda r:(r['time'],r['item']));folder.mkdir(parents=True,exist_ok=True)
 arrays=_npz(folder/'statistics.npz',times=np.asarray([r['time']for r in records],dtype='U26'),items=np.asarray([r['item']for r in records],dtype='U128'),row_ids=np.asarray([r['row_id']for r in records],dtype='U64'),stats=np.asarray([[r[k]for k in ('mean','sin','cos','count','angle_count','conflicts','raw_rows')]for r in records],dtype=np.float64).reshape(-1,7))
 lin=_gzip(folder/'lineage.json.gz',dict(rows=lineage,source_files=files,source_qc_literals=qc,invalid_statistics_are_not_observations=True))
 receipt=dict(schema_version=VERSION,cache_id=key,identity=identity,cache_directory=str(folder),arrays=arrays,lineage=lin,source_files=files,channel_semantics=semantics,clock_histograms={i:[dict(seconds=float(d),count=int(n))for code,d,n in hist if code==i]for i in known},raw_rows=raw_count,statistic_rows=len(records),aggregation='COMPLETED_HOUR_MEAN_WITH_EXACT_NATIVE_PAIR_VECTOR',hour_label='HOUR_END',no_imputation=True,physical_approved=False)
 receipt['receipt_sha256']=digest(receipt);write(folder/'receipt.json',receipt,immutable=True)
 write(Path(output)/'hour-cache-progress.json',dict(schema_version='fusion-expansion-hour-progress-1',as_of=datetime.now(timezone.utc).isoformat(),last_cache_id=key,node_id=node['station'],source=node['source'],grain=node['grain'],first=first.isoformat(),last=last.isoformat(),raw_rows=raw_count,statistic_rows=len(records),cache_bytes=arrays['bytes']+lin['bytes'],disk_free_bytes=shutil.disk_usage(output).free,test_access_requires_case_stage_selector=True,model_fits=0))
 return receipt


def _policies(receipts,spec,items):
 train_start=base._stamp(spec['window']['start']);train_end=base._stamp(spec['window']['train_end']);hist={i:Counter()for i in items}
 for r in receipts:
  first=base._stamp(r['identity']['first']);last=base._stamp(r['identity']['last'])
  # Cache segments are split at model boundaries, so no VAL clocks fit cadence.
  if first>=train_start and last<=train_end:
   for i in items:
    if i not in r.get('case_selected_items',items):continue
    for b in r['clock_histograms'].get(i,[]):hist[i][float(b['seconds'])]+=int(b['count'])
 result={}
 for i,h in hist.items():
  ordered=sorted(h.items(),key=lambda p:(-p[1],p[0]))
  if not ordered or not 0<ordered[0][0]<=3600:raise ExpansionError('TRAIN_ONLY_NATIVE_CADENCE_UNRESOLVED_FOR_HOURLY:'+i,422)
  d=ordered[0][0];p=dict(cadence_fit='TRAIN_CLOCKS_ONLY',cadence_seconds=d,minimum_unique_finite_clocks=max(1,math.ceil(.5*3600/d)),histogram=[dict(seconds=t,count=n)for t,n in ordered],official_qc_threshold=False,source_units_approved=False)
  p['policy_sha256']=digest(p);result[i]=p
 return result


def _node_hours(receipts,policies,spec):
 """Return only finite qualified complete feature rows for this case."""
 by_time=defaultdict(dict);ids=defaultdict(dict);audit=Counter();features=spec['feature_ids']
 for r in receipts:
  folder=Path(r['cache_directory']);_cached(folder)
  with np.load(folder/r['arrays']['name'],allow_pickle=False)as p:
   for time,item,rid,values in zip(p['times'],p['items'],p['row_ids'],p['stats']):
    item=str(item);time=str(time);mean,sine,cosine,count,angles,conflicts,_=values
    selected=r.get('case_selected_items',list(policies))
    if not item.startswith('DERIVED_VECTOR:')and item not in selected:continue
    if item.startswith('DERIVED_VECTOR:'):
     if spec['target_type']!='VECTOR'or item!=spec['target_item']:continue
     speed,direction=spec['native_dependencies']
     if speed not in selected or direction not in selected:continue
     minimum=max(policies[speed]['minimum_unique_finite_clocks'],policies[direction]['minimum_unique_finite_clocks'])
     if conflicts or count<minimum:continue
     vals={'NUMERIC_VECTOR_X':float(mean),'NUMERIC_VECTOR_Y':float(sine)}
    elif item in policies:
     if conflicts or count<policies[item]['minimum_unique_finite_clocks']:audit['conflict_or_insufficient_hours']+=1;continue
     if item in spec['circular_items']:
      if angles!=count or math.hypot(sine,cosine)<1e-8:audit['undefined_circular_hours']+=1;continue
      vals={item+'_sin':float(sine),item+'_cos':float(cosine)}
     elif item in spec['scalar_items']:vals={item:float(mean)}
     else:continue
    else:continue
    for key,v in vals.items():
     if key in by_time[time]and by_time[time][key]!=v:raise ExpansionError('OVERLAPPING_CACHE_VALUE_CONFLICT')
     by_time[time][key]=v;ids[time][key]=str(rid)
 result={base._stamp(t):np.asarray([row[k]for k in features],dtype=np.float64)for t,row in by_time.items()if all(k in row for k in features)}
 row_ids={base._stamp(t):[ids[t][k]for k in features]for t in by_time if all(k in by_time[t]for k in features)}
 return result,row_ids,dict(audit)


def _qualified_cache(values,node_receipt,spec,output):
 """One sorted hour-value view per exact feature/source/policy contract."""
 binding=dict(feature_ids=spec['feature_ids'],policies=node_receipt['policies'],source_cache_ids=[r['cache_id']for r in node_receipt['receipts']],selected_items=[r.get('case_selected_items')for r in node_receipt['receipts']],producer=producer_binding())
 folder=safe(Path(output)/'qualified-node-cache'/digest(binding),output);folder.mkdir(parents=True,exist_ok=True)
 times=sorted(values);epoch=datetime(1970,1,1)
 arrays={'serials':np.asarray([int((t-epoch).total_seconds())for t in times],dtype=np.int64),'values':np.asarray([values[t]for t in times],dtype=np.float64).reshape(-1,len(spec['feature_ids']))}
 descriptors={}
 for key,array in arrays.items():
  path=folder/(key+'.npy')
  if path.exists():
   old=np.load(path,allow_pickle=False,mmap_mode='r')
   if old.shape!=array.shape or not np.array_equal(old,array):raise ExpansionError('QUALIFIED_HOUR_VIEW_CHANGED')
  else:
   temp=path.with_name(path.name+'.'+secrets.token_hex(8)+'.tmp')
   with temp.open('xb')as f:np.save(f,array,allow_pickle=False)
   replace_with_retry(temp,path)
  descriptors[key]=dict(path=str(path),sha256=sha(path),bytes=path.stat().st_size)
 return dict(binding_sha256=digest(binding),rows=len(times),feature_ids=spec['feature_ids'],arrays=descriptors)


@lru_cache(maxsize=64)
def _mapped_file(path,mtime,size,expected):
 if sha(path)!=expected:raise ExpansionError('QUALIFIED_HOUR_VIEW_HASH_CHANGED')
 return np.load(path,allow_pickle=False,mmap_mode='r')


class QualifiedHourView:
 def __init__(self,descriptor,output):
  arrays={}
  for key,d in descriptor['arrays'].items():
   path=safe(d['path'],output);stat=path.stat()
   if stat.st_size!=d['bytes']:raise ExpansionError('QUALIFIED_HOUR_VIEW_SIZE_CHANGED')
   arrays[key]=_mapped_file(str(path),stat.st_mtime_ns,stat.st_size,d['sha256'])
  self.serials=arrays['serials'];self.values=arrays['values']
  if self.serials.ndim!=1 or self.values.shape!=(len(self.serials),len(descriptor['feature_ids'])):raise ExpansionError('QUALIFIED_HOUR_VIEW_SHAPE_CHANGED')
 def __getitem__(self,time):
  serial=int((time-datetime(1970,1,1)).total_seconds());index=int(np.searchsorted(self.serials,serial))
  if index>=len(self.serials)or self.serials[index]!=serial:raise ExpansionError('INDEXED_EXACT_HOUR_NOT_FOUND')
  return self.values[index]


def _coverage(times,first,last,fraction):
 current=first.replace(day=1,hour=0,minute=0,second=0,microsecond=0);rows=[]
 while current<last:
  nxt=(current.replace(day=28)+timedelta(days=4)).replace(day=1);a=max(first,current);b=min(last,nxt);expected=int((b-a).total_seconds()/3600)
  actual=sum(a<=t-timedelta(hours=1)<b for t in times);value=actual/expected if expected else 0
  rows.append(dict(month=current.strftime('%Y-%m'),qualified_hours=actual,expected_hours=expected,fraction=value,qualified=value>=fraction));current=nxt
 return rows


def _membership(maps,ids,spec,split):
 p=spec['protocol'];low,high={'TRAIN':('start','train_end'),'VALIDATION':('train_end','validation_end'),'TEST':('validation_end','end')}[split]
 first,last=map(base._stamp,(spec['window'][low],spec['window'][high]));start=base._stamp(spec['window']['start']);ragged=spec['layout']=='RAGGED_NODE_ROWS';out=[];node_details=[]
 shared=set.intersection(*(set(m)for m in maps))if not ragged else None
 for j,(node,m)in enumerate(zip(spec['nodes'],maps)):
  population=set(m)if ragged else shared;coverage=_coverage(population,first,last,p['minimum_month_fraction']);node_rows=[]
  for origin in sorted(t for t in population if first<=t<last and int((t-datetime(1970,1,1)).total_seconds())%(p['origin_stride_minutes']*60)==0):
   past=[origin-timedelta(hours=k)for k in reversed(range(p['lookback_steps']))];future=[origin+timedelta(minutes=h)for h in p['horizons_minutes']];season=[t-timedelta(minutes=p['seasonal_period_minutes']*max(1,math.ceil((t-origin).total_seconds()/60/p['seasonal_period_minutes'])))for t in future]
   if past[0]<start or max(future)>=last or not all(t in population for t in past+future+season):continue
   row=dict(origin_time=origin.isoformat(),target_times=[t.isoformat()for t in future],feature_times=[t.isoformat()for t in past],seasonal_times=[t.isoformat()for t in season],split=split)
   if ragged:row['node_id']=node['node_id']
   row['pair_id']=digest(dict(case_spec_sha256=spec.get('_case_spec_sha256')or digest(spec),row=row));node_rows.append(row)
  enough_months=sum(r['qualified']for r in coverage)>=p['minimum_months'][split]
  fit_months=sorted({t[:7]for row in node_rows for t in row['target_times']})
  enough_fit_months=len(fit_months)>=p['minimum_months'][split]
  node_details.append(dict(node_id=node['node_id'],rows=len(node_rows),coverage=coverage,ready=enough_months and enough_fit_months and len(node_rows)>=p['minimum_origins'][split],qualified_months=sum(r['qualified']for r in coverage),effective_target_months=len(fit_months),effective_target_month_labels=fit_months))
  if ragged:out.extend(node_rows)
  elif j==0:out=node_rows
 return out,node_details


def _axes(rows):
 return dict(origin_times=np.asarray([r['origin_time']for r in rows],dtype='U26'),target_times=np.asarray([r['target_times']for r in rows],dtype='U26').reshape(-1,3),pair_ids=np.asarray([r['pair_id']for r in rows],dtype='U64'),row_node_ids=np.asarray([r.get('node_id','')for r in rows],dtype='U64'))


def _save_split(folder,split,rows,details):
 directory=folder/split;directory.mkdir(parents=True,exist_ok=True);axes=_npz(directory/'indices.npz',**_axes(rows));membership=_gzip(directory/'membership.json.gz',dict(rows=rows,membership_sha256=digest(rows)))
 return dict(rows=len(rows),arrays=axes,membership=membership,node_readiness=details,storage='INDEXED_SHARED_HOUR_VIEW',pair_ids_sha256=digest([r['pair_id']for r in rows]))


def _case(case_id,output):
 full=catalog.private_catalog(root=output);found=[c for c in full['cases']if c['case_id']==case_id]
 if len(found)!=1:raise ExpansionError('EXPANSION_CASE_NOT_FOUND',404)
 case=found[0]
 if digest(case['spec'])!=case['spec_sha256']:raise ExpansionError('CASE_SPEC_CHANGED')
 return case,full


def _state(output,case_id,payload):
 path=Path(output)/'preparation-index.json';states=read(path)if path.exists()else{}
 states[case_id]=payload;states['_updated_at']=datetime.now(timezone.utc).isoformat();write(path,states)


def _iter_nodes(spec,source_catalog,assets,output,*,test=False,prior=None):
 first=base._stamp(spec['window']['start']);train_end=base._stamp(spec['window']['train_end']);val_end=base._stamp(spec['window']['validation_end']);last=base._stamp(spec['window']['end'])if test else val_end
 for index,node in enumerate(spec['nodes']):
  receipts=[];missing=[]
  choices={c['choice_id']:c for c in source_catalog['channels']};groups=defaultdict(list)
  for item,cid in node['choices'].items():
   c=choices[cid]
   if c['source']!=node['source']or c['station']!=node['station']or c['item']!=item:raise ExpansionError('EXACT_FEATURE_BINDING_CHANGED')
   groups[digest(c['grain'])].append(c)
  for a,b in ((first,train_end),(train_end,val_end))if not test else ((val_end-timedelta(hours=24),val_end),(val_end,last)):
   for group in groups.values():
    source_node=dict(node,grain=group[0]['grain'])
    for x,y in _bounds(a,b):
     try:receipt=_month_cache(source_node,x,y,source_catalog,assets,output)
     except ExpansionError as error:
      if error.code!='NATIVE_SOURCE_WINDOW_NOT_FOUND':raise
      missing.append(dict(first=x.isoformat(),last=y.isoformat(),source=source_node['source'],grain=source_node['grain'],reason='EXACT_SOURCE_FILES_NOT_FOUND_IN_REQUESTED_WINDOW'));continue
     receipts.append(dict(receipt,case_selected_items=[c['item']for c in group]))
  if test:
   policies=prior[index]['policies'];receipts=prior[index]['receipts']+receipts
  else:policies=_policies(receipts,spec,node['choices'])
  m,ids,audit=_node_hours(receipts,policies,spec);node_receipt=dict(node_id=node['node_id'],policies=policies,receipts=receipts,audit=audit,missing_source_intervals=missing)
  node_receipt['qualified_view']=_qualified_cache(m,node_receipt,spec,output)
  yield m,ids,node_receipt


def _prepare_nodes(spec,source_catalog,assets,output,*,test=False,prior=None):
 rows=[];receipts=[]
 for values,ids,receipt in _iter_nodes(spec,source_catalog,assets,output,test=test,prior=prior):rows.append(values);receipts.append(receipt)
 return rows,[],receipts


def _prepare_population(spec,source_catalog,assets,output,splits,*,test=False,prior=None):
 """Ragged populations never require resident all-station hour dictionaries."""
 if spec['layout']!='RAGGED_NODE_ROWS':
  maps,ids,receipts=_prepare_nodes(spec,source_catalog,assets,output,test=test,prior=prior);parts={};details={}
  for split in splits:parts[split],details[split]=_membership(maps,ids,spec,split)
  return parts,details,receipts
 parts={s:[]for s in splits};details={s:[]for s in splits};receipts=[]
 for index,(values,ids,receipt)in enumerate(_iter_nodes(spec,source_catalog,assets,output,test=test,prior=prior)):
  single=dict(spec,nodes=[spec['nodes'][index]],_case_spec_sha256=digest(spec))
  for split in splits:
   rows,det=_membership([values],[ids],single,split);parts[split].extend(rows);details[split].extend(det)
  receipts.append(receipt)
 return parts,details,receipts


def prepare_case(case_id,output_root=None):
 """Numeric TRAIN/VAL readiness; no TEST values or fit calls are made."""
 output=Path(output_root or ROOT);case,full=_case(case_id,output);spec=case['spec'];_space(output)
 source_catalog,assets=_source()
 if source_catalog['inventory_sha256']!=full['inventory_sha256']:raise ExpansionError('SOURCE_INVENTORY_CHANGED')
 bound=dict(schema_version=VERSION,case_id=case_id,case_spec_sha256=case['spec_sha256'],catalog_sha256=full['catalog_sha256'],inventory_sha256=full['inventory_sha256'],producer=producer_binding())
 dataset_id='fdata-'+digest(bound)[:24];folder=safe(output/dataset_id,output);folder.mkdir(parents=True,exist_ok=True)
 if(folder/'manifest.json').exists():
  m=read(folder/'manifest.json')
  if m['binding']!=bound:raise ExpansionError('DATASET_BINDING_CHANGED')
  return dict(dataset_id=dataset_id,manifest_sha256=sha(folder/'manifest.json'),manifest=m,manifest_path=str(folder/'manifest.json'))
 write(folder/'frozen-spec.json',dict(binding=bound,spec=spec),immutable=True)
 _state(output,case_id,dict(status='PREPARING_ACTUAL_TRAIN_VALIDATION',dataset_id=dataset_id,manifest_sha256=None,reason_codes=[],split_counts={},required_action=['WAIT_FOR_SHARED_SOURCE_CACHE_AND_EXACT_POPULATION_CHECKS']))
 try:
  split_rows,details,receipts=_prepare_population(spec,source_catalog,assets,output,('TRAIN','VALIDATION'))
  # A ragged global pool contains every declared node that qualifies on TRAIN
  # and VAL. Exclusions are frozen before any model fit and are never hidden.
  included=[i for i in range(len(spec['nodes']))if all(details[s][i]['ready']for s in details)]
  excluded=[dict(node_id=spec['nodes'][i]['node_id'],reason_codes=['ACTUAL_TRAIN_OR_VALIDATION_COVERAGE_OR_ORIGINS_INSUFFICIENT'],details={s:details[s][i]for s in details})for i in range(len(spec['nodes']))if i not in included]
  if spec['layout']!='RAGGED_NODE_ROWS'and excluded or not included:raise ExpansionError('ACTUAL_TRAIN_VALIDATION_POPULATION_INSUFFICIENT',422)
  if spec['layout']=='RAGGED_NODE_ROWS'and excluded:
   allowed={spec['nodes'][i]['node_id']for i in included};split_rows={s:[r for r in v if r['node_id']in allowed]for s,v in split_rows.items()}
  actual_nodes=[spec['nodes'][i]for i in included];F=len(spec['feature_ids']);D=len(spec['target_components']);N=1 if spec['layout']=='RAGGED_NODE_ROWS'else len(actual_nodes)
  estimate=max(len(v)for v in split_rows.values())*N*(spec['protocol']['lookback_steps']*F+6*D)*8
  splits={s:_save_split(folder,s,v,details[s])for s,v in split_rows.items()}
  representation={'SCALAR':'SCALAR','CIRCULAR':'CIRCULAR_DEGREES','VECTOR':'VECTOR_UV'}[spec['target_type']]
  metadata=dict(representation=representation,node_ids=[n['node_id']for n in actual_nodes],all_node_ids=[n['node_id']for n in actual_nodes],model_slot_node_ids=['RAGGED_ROW']if N==1 and spec['layout']=='RAGGED_NODE_ROWS'else[n['node_id']for n in actual_nodes],layout=spec['layout'],source_ids=[n['source']for n in actual_nodes],feature_ids=spec['feature_ids'],target_components=spec['target_components'],horizons_minutes=spec['protocol']['horizons_minutes'],cadence_seconds=3600,coordinates=[dict(node_id=n['node_id'],**n['coordinates'],evidence=n['coordinate_evidence'])for n in actual_nodes if n.get('coordinates')],direction_convention=catalog.CONVENTION,physical_approved=False,dataset_sha256=digest(bound))
  files={f['file_index']:f for r in receipts for rc in r['receipts']for f in rc['source_files']}
  manifest=dict(schema_version=VERSION,dataset_id=dataset_id,case_id=case_id,protocol_id=spec['protocol_id'],binding=bound,spec=spec,metadata=metadata,nodes=actual_nodes,declared_nodes=spec['nodes'],excluded_nodes_before_fit=excluded,node_receipts=receipts,splits=splits,features=spec['features'],target_components=spec['target_components'],target_type=spec['target_type'],representation=representation,node_count=len(actual_nodes),component_count=D,source_files=list(files.values()),window=spec['window'],clock_basis='NATIVE_SOURCE_CLOCK_UNAPPROVED_HOUR_END',aggregation='COMPLETED_HOUR_MEAN',no_imputation=True,source_units_approved=False,qc_approved=False,physical_approved=False,model_fits=0,test_values_decoded=False,test_gate='CLOSED_STAGE_SELECTOR_AND_IMMUTABLE_EXPANSION_PLAN',test_population_policy='EXACT_PREDECLARED_ALGORITHM_ON_SAME_INCLUDED_NODES_NO_PERFORMANCE_SELECTION',matrix_estimated_bytes=estimate,matrix_budget_bytes=catalog.ARRAY_BUDGET_BYTES,storage='SHARED_MONTHLY_STATISTICS_PLUS_IMMUTABLE_CASE_INDICES')
  msha=write(folder/'manifest.json',manifest,immutable=True);state=dict(status='READY_TRAIN_VALIDATION',dataset_id=dataset_id,manifest_sha256=msha,split_counts={s:v['rows']for s,v in splits.items()},actual_node_count=len(actual_nodes),excluded_node_count=len(excluded),matrix_estimated_bytes=estimate,load_mode='BATCHED_REQUIRED'if estimate>catalog.ARRAY_BUDGET_BYTES else'BOUNDED_TENSOR',reason_codes=[],required_action=['RUN_PREDECLARED_CLASSICAL_STAGE_BEFORE_DEEP'])
  _state(output,case_id,state);return dict(dataset_id=dataset_id,manifest_sha256=msha,manifest_path=str(folder/'manifest.json'),manifest=manifest)
 except Exception as error:
  code=getattr(error,'code',type(error).__name__);state=dict(status='RESOURCE_WAIT'if code.startswith('RESOURCE_WAIT')else'BLOCKED_ACTUAL_PREPARATION',reason_codes=[code],required_action=['WAIT_FOR_RESOURCE_WITHOUT_CHANGING_POPULATION'if code.startswith('RESOURCE_WAIT')else'REPAIR_SOURCE_OR_DECLARE_NEW_PROTOCOL_BEFORE_ANY_FIT'],dataset_id=dataset_id,manifest_sha256=None)
  write(folder/'preparation-failure.json',dict(**state,case_id=case_id,model_fits=0,test_values_decoded=False));_state(output,case_id,state);raise


def _manifest(dataset_id,expected,output):
 if not ID.fullmatch(str(dataset_id)):raise ExpansionError('DATASET_ID_INVALID',422)
 folder=safe(Path(output)/dataset_id,output)
 if sha(folder/'manifest.json')!=expected:raise ExpansionError('DATASET_MANIFEST_CHANGED')
 m=read(folder/'manifest.json')
 if m['binding']['producer']!=producer_binding():raise ExpansionError('DATASET_PRODUCER_CHANGED')
 return folder,m


def _split_rows(folder,m,split,allow_test):
 if split not in {'TRAIN','VALIDATION','TEST'}:raise ExpansionError('SPLIT_INVALID',422)
 if split=='TEST':
  if not allow_test or not(folder/'test-release.json').is_file():raise ExpansionError('TEST_NOT_RELEASED')
  release=read(folder/'test-release.json');d=release['split'];receipts=release['node_receipts']
 else:d=m['splits'][split];receipts=m['node_receipts']
 directory=folder/split
 for a in (d['arrays'],d['membership']):
  if Path(a['name']).name!=a['name']or sha(safe(directory/a['name'],directory))!=a['sha256']:raise ExpansionError('SPLIT_ARTIFACT_CHANGED')
 rows=json.loads(gzip.decompress((directory/d['membership']['name']).read_bytes()))
 if rows['membership_sha256']!=digest(rows['rows']):raise ExpansionError('MEMBERSHIP_CONTENT_CHANGED')
 return rows['rows'],receipts


def _tensor(rows,m,receipts,*,map_cache=None):
 spec=m['spec'];ragged=spec['layout']=='RAGGED_NODE_ROWS';actual={r['node_id']for r in rows}if ragged else{n['node_id']for n in m['nodes']};chosen=[r for r in receipts if r['node_id']in actual];maps={}
 for r in chosen:
  key=r['node_id']
  if map_cache is not None and key in map_cache:maps[key]=map_cache[key]
  else:
   maps[key]=QualifiedHourView(r['qualified_view'],m['_output_root'])if r.get('qualified_view')else _node_hours(r['receipts'],r['policies'],spec)[0]
   if map_cache is not None:
    if len(map_cache)>=2:map_cache.pop(next(iter(map_cache)))
    map_cache[key]=maps[key]
 N=1 if ragged else len(m['nodes']);L=spec['protocol']['lookback_steps'];F=len(spec['feature_ids']);H=len(spec['protocol']['horizons_minutes']);D=len(spec['target_components'])
 estimated=len(rows)*N*(L*F+2*H*D)*8
 if estimated>catalog.ARRAY_BUDGET_BYTES:raise ExpansionError('RESOURCE_WAIT_EXPLICIT_MATRIX_BUDGET_USE_BATCHES',503)
 x=np.empty((len(rows),N,L,F));y=np.empty((len(rows),N,H,D));seasonal=np.empty_like(y)
 for i,row in enumerate(rows):
  nodes=[row['node_id']]if ragged else[n['node_id']for n in m['nodes']]
  for j,node in enumerate(nodes):
   values=maps[node];x[i,j]=[values[base._stamp(t)]for t in row['feature_times']];y[i,j]=[values[base._stamp(t)][:D]for t in row['target_times']];seasonal[i,j]=[values[base._stamp(t)][:D]for t in row['seasonal_times']]
 if not all(np.isfinite(a).all()for a in (x,y,seasonal)):raise ExpansionError('NONFINITE_MODEL_TENSOR')
 result=dict(x=x,y=y,seasonal=seasonal,**_axes(rows))
 if not ragged:result.pop('row_node_ids')
 return result


class IndexedWindowView:
 """Bounded row access for global ragged windows; no implicit whole copy."""
 def __init__(self,rows,manifest,receipts):
  self.rows=rows;self.manifest=manifest;self.receipts=receipts;self._map_cache={}
  s=manifest['spec'];self.shape=(len(rows),1 if s['layout']=='RAGGED_NODE_ROWS'else len(manifest['nodes']),s['protocol']['lookback_steps'],len(s['feature_ids']));self.ndim=4;self.dtype=np.dtype('float64')
 def __len__(self):return self.shape[0]
 def __getitem__(self,key):
  if isinstance(key,tuple):raise ExpansionError('INDEXED_VIEW_ROW_ACCESS_ONLY',422)
  if isinstance(key,slice):indices=range(*key.indices(len(self.rows)));scalar=False
  elif isinstance(key,(int,np.integer)):
   i=int(key);i=i+len(self.rows)if i<0 else i
   if not 0<=i<len(self.rows):raise IndexError(i)
   indices=[i];scalar=True
  else:
   array=np.asarray(key)
   if array.dtype==bool:
    if array.ndim!=1 or len(array)!=len(self.rows):raise IndexError('Boolean row selection shape mismatch')
    indices=np.flatnonzero(array)
   elif np.issubdtype(array.dtype,np.integer):indices=array.reshape(-1)
   else:raise IndexError('Integer row selection required')
   if any(not -len(self.rows)<=int(i)<len(self.rows)for i in indices):raise IndexError('Row index outside view')
   scalar=False
  if len(indices)>512:raise ExpansionError('INDEXED_VIEW_BATCH_BOUND_EXCEEDED',422)
  value=_tensor([self.rows[int(i)]for i in indices],self.manifest,self.receipts,map_cache=self._map_cache)['x']
  return value[0]if scalar else value
 def __array__(self,*args,**kwargs):raise ExpansionError('INDEXED_VIEW_WHOLE_ARRAY_COPY_FORBIDDEN',503)


def load_split(dataset_id,split,*,expected_manifest_sha256,output_root=None,allow_test=False,lazy=False):
 output=Path(output_root or ROOT);folder,m=_manifest(dataset_id,expected_manifest_sha256,output);rows,receipts=_split_rows(folder,m,split,allow_test)
 m['_output_root']=str(output)
 if not lazy:return _tensor(rows,m,receipts)
 # Outcomes are small even when lag matrices exceed the tensor budget. Build
 # them in bounded chunks without retaining a complete x matrix.
 ys=[];seasons=[];map_cache={}
 for first in range(0,len(rows),128):
  batch=_tensor(rows[first:first+128],m,receipts,map_cache=map_cache);ys.append(batch['y']);seasons.append(batch['seasonal'])
 result=dict(x=IndexedWindowView(rows,m,receipts),y=np.concatenate(ys),seasonal=np.concatenate(seasons),**_axes(rows))
 if m['spec']['layout']!='RAGGED_NODE_ROWS':result.pop('row_node_ids')
 return result


def iter_split_batches(dataset_id,split,*,expected_manifest_sha256,batch_rows=128,output_root=None,allow_test=False):
 if type(batch_rows)is not int or not 1<=batch_rows<=512:raise ExpansionError('BATCH_SIZE_INVALID',422)
 folder,m=_manifest(dataset_id,expected_manifest_sha256,Path(output_root or ROOT));rows,receipts=_split_rows(folder,m,split,allow_test)
 m['_output_root']=str(Path(output_root or ROOT))
 for first in range(0,len(rows),batch_rows):yield _tensor(rows[first:first+batch_rows],m,receipts)


def _selector(dataset_id,m,selector_path,selector_sha256,benchmark_root):
 path=safe(selector_path,benchmark_root)
 if sha(path)!=selector_sha256:raise ExpansionError('SELECTOR_HASH_CHANGED')
 s=read(path)
 if any(s.get(k)!=v for k,v in dict(dataset_id=dataset_id,dataset_manifest_sha256=sha(Path(m['_folder'])/'manifest.json'),case_id=m['case_id'],selection_basis='VALIDATION_ONLY').items())or s.get('all_candidates_closed')is not True or s.get('test_used')is not False:raise ExpansionError('SELECTOR_NOT_CLOSED_OR_DATASET_BOUND')
 if s.get('stage')not in {'CLASSICAL','DEEP'}:raise ExpansionError('SELECTOR_STAGE_INVALID')
 plan_path=safe(s.get('expansion_plan_path',''),benchmark_root)
 if not plan_path.is_file()or sha(plan_path)!=s.get('expansion_plan_sha256'):raise ExpansionError('EXPANSION_PLAN_HASH_CHANGED')
 plan=read(plan_path);enrolled=plan.get('enrolled_cases',[])
 if not any(c.get('case_id')==m['case_id']and c.get('case_spec_sha256')==m['binding']['case_spec_sha256']and c.get('dataset_id')==dataset_id and c.get('dataset_manifest_sha256')==s['dataset_manifest_sha256']for c in enrolled):raise ExpansionError('DATASET_NOT_IN_PREDECLARED_EXPANSION_PLAN')
 stages=plan.get('stages',{});stage=stages.get(s['stage'])if isinstance(stages,dict)else next((q for q in stages if q.get('stage')==s['stage']),None)
 if not stage:raise ExpansionError('STAGE_PLAN_NOT_PREDECLARED')
 definition=stage.get('definition',stage);stage_sha=digest(definition)
 if stage.get('definition')is not None and stage.get('stage_plan_sha256')!=stage_sha:raise ExpansionError('STAGE_PLAN_NOT_PREDECLARED')
 if s.get('stage_plan_sha256')!=stage_sha:raise ExpansionError('STAGE_PLAN_NOT_PREDECLARED')
 proofs=s.get('candidate_manifests');artifacts=s.get('artifacts')
 if not isinstance(proofs,dict)or not proofs or not isinstance(artifacts,dict):raise ExpansionError('SELECTOR_PROOFS_MISSING')
 planned=definition.get('candidate_ids')or[x.get('candidate_id')for x in definition.get('candidate_specs',[])]
 if not planned or any(not isinstance(v,str)or not v for v in planned)or len(set(planned))!=len(planned)or set(planned)!=set(proofs):raise ExpansionError('STAGE_CANDIDATE_CLOSURE_INCOMPLETE')
 for cid,proof in proofs.items():
  candidate=safe(proof['path'],benchmark_root)
  if sha(candidate)!=proof['sha256']or proof.get('status')not in {'SUCCEEDED','FAILED','BLOCKED'}:raise ExpansionError('CANDIDATE_PROOF_CHANGED')
  result=read(candidate)
  if any(result.get(k)!=v for k,v in dict(dataset_id=dataset_id,dataset_manifest_sha256=s['dataset_manifest_sha256'],status=proof['status']).items()):raise ExpansionError('CANDIDATE_DATASET_BINDING_CHANGED')
  if proof['status']=='SUCCEEDED'and not artifacts.get(cid):raise ExpansionError('SUCCESSFUL_ARTIFACT_MISSING')
  for a in artifacts.get(cid,[]):
   if sha(safe(a['path'],benchmark_root))!=a['sha256']:raise ExpansionError('MODEL_ARTIFACT_CHANGED')
 if not any(p['status']=='SUCCEEDED'for p in proofs.values()):raise ExpansionError('NO_SUCCESSFUL_PREDECLARED_CANDIDATE_FOR_TEST')
 return s


def materialize_test(dataset_id,*,expected_manifest_sha256,selector_path,selector_sha256,output_root=None,benchmark_root=None):
 output=Path(output_root or ROOT);folder,m=_manifest(dataset_id,expected_manifest_sha256,output);m['_folder']=str(folder)
 selector=_selector(dataset_id,m,selector_path,selector_sha256,Path(benchmark_root or BENCHMARK_ROOT));stage=selector['stage'];path=folder/'test-release.json'
 if path.exists():
  release=read(path)
  if release['expansion_plan_sha256']!=selector['expansion_plan_sha256']or release['case_id']!=m['case_id']or release['dataset_manifest_sha256']!=expected_manifest_sha256:raise ExpansionError('TEST_RELEASE_DIFFERENT_EXPANSION_PLAN')
  _split_rows(folder,m,'TEST',True)
 else:
  if stage!='CLASSICAL':raise ExpansionError('CLASSICAL_SELECTOR_MUST_RELEASE_TEST_FIRST')
  _space(output);source_catalog,assets=_source()
  if source_catalog['inventory_sha256']!=m['binding']['inventory_sha256']:raise ExpansionError('SOURCE_INVENTORY_CHANGED')
  parts,all_details,receipts=_prepare_population(m['spec'],source_catalog,assets,output,('TEST',),test=True,prior=m['node_receipts']);rows=parts['TEST'];details=all_details['TEST']
  included={n['node_id']for n in m['nodes']};failed=[r for r in details if r['node_id']in included and not r['ready']]
  if failed:raise ExpansionError('FROZEN_TEST_POPULATION_INSUFFICIENT_NO_RESELECTION',422)
  if m['spec']['layout']=='RAGGED_NODE_ROWS':rows=[r for r in rows if r['node_id']in included]
  descriptor=_save_split(folder,'TEST',rows,details)
  release=dict(schema_version=VERSION,dataset_id=dataset_id,case_id=m['case_id'],dataset_manifest_sha256=expected_manifest_sha256,expansion_plan_sha256=selector['expansion_plan_sha256'],initial_selector_sha256=selector_sha256,initial_stage='CLASSICAL',split=descriptor,node_receipts=receipts,test_used_for_fit_or_selection=False,previously_unseen_test_claimed=False)
  write(path,release,immutable=True)
 access=dict(schema_version='fusion-expansion-stage-access-1',dataset_id=dataset_id,case_id=m['case_id'],dataset_manifest_sha256=expected_manifest_sha256,stage=stage,selector_sha256=selector_sha256,expansion_plan_sha256=selector['expansion_plan_sha256'],test_release_sha256=sha(path),prior_test_exposure_stages=['CLASSICAL']if stage=='DEEP'else[],test_used_for_selection=False)
 write(folder/'stage-access'/(stage+'-'+selector_sha256+'.json'),access,immutable=True)
 return release
