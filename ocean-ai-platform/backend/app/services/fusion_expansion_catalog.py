"""V2 whole-inventory planning, never a claim that metadata has been trained.

All native channels remain visible. Local fallbacks, synchronized graph cohorts
and all-compatible-node ragged pools are separate, predeclared populations.
"""
from __future__ import annotations
from collections import Counter,defaultdict
from datetime import datetime,timedelta,timezone
from functools import lru_cache
from pathlib import Path
import hashlib,json,math,os,re,secrets

from app.core.atomic_io import replace_with_retry
from app.services import all_observation_data as base

ROOT=Path('D:/AI_Observation/outputs/fusion-expansion-20261210')
VERSION='fusion-expansion-catalog-2'
MAX_SYNC_NODES=8
ARRAY_BUDGET_BYTES=256*1024*1024
CONVENTION='DECLARED_NUMERIC_DEGREES_CLOCKWISE_FROM_Y_X_SIN_Y_COS_NO_PHYSICAL_TO_FROM_CLAIM'
LEGACY=Path('D:/AI_Observation/outputs/fusion-study-20261209/legacy-recovery')
REGISTRY=Path('D:/AI_Observation/outputs/fusion-study-20261209/station-registry-metadata.json')
LONG=Path('D:/AI_Observation/outputs/long-term-forecast-20261209')
PAIR_CODES=(('CURRENT_SPEED','CURRENT_DIRECT'),('CURRENT_SPEED2','CURRENT_DIRECT2'),
 ('WIND_SPEED','WIND_DIRECT'),('IWWDM.MNSPA','IWWDM.MNDIA'),('IWWDM.MSSPA','IWWDM.MSDIA'),
 ('GWWDM_WS1','GWWDM_WD1'),('GWWDM_WS2','GWWDM_WD2'),('SWWDM_WS1','SWWDM_WD1'),
 ('SWWDM_WS2','SWWDM_WD2'),('CM','CDt'),('SOMWR_CM','SOMWR_CDt'))


class ExpansionError(ValueError):
 def __init__(self,code,status_code=409):self.code=code;self.status_code=status_code;super().__init__(code)


def canonical(v):return base.canonical(v)
def digest(v):return hashlib.sha256(canonical(v)).hexdigest()
def sha(p):
 with Path(p).open('rb')as f:return hashlib.file_digest(f,'sha256').hexdigest()
def read(p):return json.loads(Path(p).read_bytes())
def safe(p,root):return base._safe(p,root)
def write(p,v,*,immutable=False):
 p=Path(p);p.parent.mkdir(parents=True,exist_ok=True);binary=canonical(v)
 if p.exists()and immutable:
  if p.read_bytes()!=binary:raise ExpansionError('EXPANSION_IMMUTABLE_RECORD_CHANGED')
  return sha(p)
 t=p.with_name(p.name+'.'+secrets.token_hex(8)+'.tmp');t.write_bytes(binary);replace_with_retry(t,p);return sha(p)


def _sql_names(code):return {code+'.sql',code.split('_')[0]+'.sql'}
def unit_references(choice):
 return [e for e in choice.get('unit_evidence',[])if e.get('sql')in _sql_names(choice['station'])and e.get('unit_literal')]
def unit_signature(choice):
 units=sorted({str(e['unit_literal']).strip().lower()for e in unit_references(choice)})
 return units or None
def degree_reference(choice):return any(u in {'deg','degree','degrees','°'}for u in unit_signature(choice)or [])


def classify(choice):
 original=choice['representation'];reasons=[]
 if original=='SCALAR'and choice.get('scalar_forecast_eligible'):kind='SCALAR';status='SUPPORTED_NUMERIC_DEVELOPMENT'
 elif original=='CIRCULAR_DEGREES':
  kind='CIRCULAR';status='SUPPORTED_CONDITIONAL_DEGREES'if degree_reference(choice)else'BLOCKED'
  if status=='BLOCKED':reasons=['EXACT_SOURCE_DEGREE_REFERENCE_MISSING']
 elif choice['item']in {'ICL.L1H','ICL.L2H'}and unit_signature(choice)==['m']:
  kind='SCALAR';status='SUPPORTED_NUMERIC_DEVELOPMENT';reasons=['HEIGHT_SQL_METRE_REFERENCE_ONLY_NOT_PHYSICAL_APPROVAL']
 elif original in {'AUXILIARY','ORIENTATION','COORDINATE_COMPONENT'}:
  kind='AUXILIARY';status='NOT_APPLICABLE';reasons=['AUXILIARY_GEODESY_OR_PLATFORM_TASK_CONTRACT_REQUIRED']
 else:
  kind='UNKNOWN';status='BLOCKED';reasons=list(choice.get('reason_codes')or ['NATIVE_TYPE_OR_AGGREGATION_UNVERIFIED'])
 if not choice.get('numeric_rows')and choice.get('numeric_count_complete'):
  status='BLOCKED';reasons.append('NO_RECONCILED_FINITE_NUMERIC_ROWS')
 return dict(v2_type=kind,eligibility_status=status,reason_codes=reasons,
  required_action=['PREPARE_ACTUAL_NATIVE_WINDOWS_AND_VERIFY_NUMERIC_COVERAGE']if status.startswith('SUPPORTED')else
   ['OBTAIN_EXACT_NATIVE_TYPE_UNIT_OR_AGGREGATION_EVIDENCE'if kind=='UNKNOWN'else'USE_AUXILIARY_TASK_CONTRACT'if kind=='AUXILIARY'else'PROVIDE_EXACT_SOURCE_DEGREE_REFERENCE'],
  original_representation=original,physical_approved=False,unit_conversion_applied=False)


def _month_number(m):return int(m[:4])*12+int(m[5:7])-1
def _month(n):return f'{n//12:04}-{n%12+1:02}'
def _clock_month(n):return _month(n)+'-01T00:00:00'
def _present(c):
 return {m['month']for m in c.get('monthly_coverage',[])if m.get('held_rows',0)>0 and (m.get('numeric_rows')is None or m.get('numeric_rows',0)>0)}


def protocol_candidates(choice):
 """Only catalog clocks/counts select plans. No TEST values or errors are read."""
 months={m for m in _present(choice)if m<'2026-07'};result=[]
 val={f'2025-{m:02}'for m in range(1,13)};test={f'2026-{m:02}'for m in range(1,7)}
 train=[m for m in months if'2023-01'<=m<'2025-01']
 if len(train)>=12 and val<=months and test<=months:
  result.append(dict(protocol_id='PRIMARY_2023_2024_TRAIN_2025_VAL_2026H1_TEST',
   window=dict(start='2023-01-01T00:00:00',train_end='2025-01-01T00:00:00',validation_end='2026-01-01T00:00:00',end='2026-07-01T00:00:00'),
   minimum_months=dict(TRAIN=12,VALIDATION=12,TEST=6),minimum_origins=dict(TRAIN=60,VALIDATION=30,TEST=30),development_track='PRIMARY_KNOWN_NODE_RETROSPECTIVE'))
 ordered=sorted(_month_number(m)for m in months)
 for a,b,c in ((12,3,3),(6,2,2),(3,1,1)):
  total=a+b+c;ends=[end for end in ordered if all(n in ordered for n in range(end-total+1,end+1))]
  if not ends:continue
  last=max(ends)+1;first=last-total
  proto=f'DEV_{a}_{b}_{c}_MONTHS'
  result.append(dict(protocol_id=proto,window=dict(start=_clock_month(first),train_end=_clock_month(first+a),validation_end=_clock_month(first+a+b),end=_clock_month(last)),
   minimum_months=dict(TRAIN=a,VALIDATION=b,TEST=c),minimum_origins=dict(TRAIN=40,VALIDATION=12,TEST=12),development_track='SHORT_DEVELOPMENT_NOT_TEN_YEAR_NOT_ANNUAL_TEST'))
  break
 if not result and choice.get('first')and choice.get('last'):
  first=base._stamp(choice['first']).replace(hour=0,minute=0,second=0,microsecond=0)+timedelta(days=1)
  if min(base._stamp(choice['last']),datetime(2026,7,1))>=first+timedelta(days=28):
   result.append(dict(protocol_id='SMOKE_14_7_7_DAYS',window=dict(start=first.isoformat(),train_end=(first+timedelta(days=14)).isoformat(),validation_end=(first+timedelta(days=21)).isoformat(),end=(first+timedelta(days=28)).isoformat()),
    minimum_months=dict(TRAIN=0,VALIDATION=0,TEST=0),minimum_origins=dict(TRAIN=40,VALIDATION=12,TEST=12),development_track='SMOKE_ONLY_NOT_MODEL_OPTIMALITY'))
 for p in result:
  p.update(lookback_steps=24,cadence_seconds=3600,horizons_minutes=[60,360,1440],origin_stride_minutes=360,seasonal_period_minutes=1440,
   minimum_month_fraction=.5,aggregation='COMPLETED_NATIVE_HOUR',previously_unseen_test_claimed=False,production_approved=False,
   prior_exposure_must_be_reported=True,period_selection_basis='METADATA_ONLY_BEFORE_FIRST_MODEL_FIT',ten_year_training_claimed=False)
 return result


def feature_schema(target,scalar_items,circular_items):
 fields=[dict(key=i,item=i,representation='SCALAR_RAW_NATIVE',unit=None)for i in scalar_items]
 for i in circular_items:fields.extend(dict(key=i+'_'+s,item=i,representation='CONDITIONAL_CIRCULAR_MEAN_'+s.upper(),unit='DIMENSIONLESS')for s in ('sin','cos'))
 if target['target_type']=='VECTOR':
  fields.extend(dict(key='NUMERIC_VECTOR_'+s,item=target['native_dependencies'],representation='DECLARED_EXACT_NATIVE_PAIR_NUMERIC_VECTOR',unit=None)for s in ('X','Y'))
 keys=[target['target_item']]if target['target_type']=='SCALAR'else[target['target_item']+'_sin',target['target_item']+'_cos']if target['target_type']=='CIRCULAR'else['NUMERIC_VECTOR_X','NUMERIC_VECTOR_Y']
 return [next(f for f in fields if f['key']==k)for k in keys]+[f for f in fields if f['key']not in keys],keys


def _coordinates(code,registry,registry_sha):
 rows=[r for r in registry if r.get('station_id')==code]
 if len(rows)!=1:return None,None
 r=rows[0];lat,lon=r.get('latitude'),r.get('longitude')
 if isinstance(lat,bool)or isinstance(lon,bool)or not isinstance(lat,(float,int))or not isinstance(lon,(float,int))or not(-90<=lat<=90 and -180<=lon<=180):return None,None
 return dict(latitude=lat,longitude=lon),dict(kind='EXACT_NATIVE_CODE_REGISTRY_METADATA',response_sha256=registry_sha,row_sha256=digest(r),historic_sensor_location_approved=False)


def build_catalog(*,root=None,source_catalog=None,registry=None,legacy=None,recovered=None,max_sync_nodes=MAX_SYNC_NODES):
 output=Path(root or ROOT);raw=source_catalog or base.public_catalog();channels=raw['channels']
 if type(max_sync_nodes)is not int or not 2<=max_sync_nodes<=8:raise ExpansionError('SYNC_COHORT_RESOURCE_LIMIT_INVALID')
 registry=registry if registry is not None else read(REGISTRY);registry_sha=digest(registry)
 legacy=legacy if legacy is not None else read(LONG/'all-station-readiness.json')
 recovered=recovered if recovered is not None else read(LEGACY/'recovery-receipt.json')
 index={(c['source'],c['station'],digest(c['grain']),c['item']):c for c in channels};by_node=defaultdict(list)
 for c in channels:by_node[(c['source'],c['station'],digest(c['grain']))].append(c)
 channel_rows=[];targets=[];cases=[];protocols={}
 for c in channels:
  sem=classify(c);plans=protocol_candidates(c)if sem['eligibility_status'].startswith('SUPPORTED')else[]
  record=dict(c,**{k:v for k,v in sem.items()if k not in {'reason_codes'}},original_reason_codes=c.get('reason_codes',[]),v2_reason_codes=sem['reason_codes'],case_ids=[],protocol_ids=[p['protocol_id']for p in plans])
  if sem['eligibility_status'].startswith('SUPPORTED')and not plans:
   diagnostic=not any(m<'2026-07'for m in _present(c))
   record.update(eligibility_status='BLOCKED',v2_reason_codes=['DIAGNOSTIC_ONLY_OUTSIDE_EVALUATION_POLICY'if diagnostic else'NO_DECLARED_WINDOW_WITH_VALID_TRAIN_VALIDATION_TEST_DURATION'],required_action=['ACQUIRE_EARLIER_SOURCE_OR_REGISTER_SEPARATE_DIAGNOSTIC_PROTOCOL'if diagnostic else'ACQUIRE_LONGER_SOURCE_OR_DECLARE_AN_EXPLICIT_SMALLER_HORIZON_PROTOCOL'])
  channel_rows.append(record)
  if any(v is not None for v in c['grain'].values()):
   atmospheric={item:[p for p in channels if p['source']==c['source']and p['station']==c['station']and p['item']==item]for item in ('AIR_PRES','AIR_TEMP','WIND_SPEED','WIND_DIRECT')}
   record['context_binding_readiness']={i:dict(status=('SAME_REPORTED_GRAIN_ALREADY_COVERED_BY_LOCAL_CASE'if v[0]['grain']==c['grain']else'UNIQUE_EXACT_REPORTED_GRAIN_CONTEXT_CANDIDATE')if len(v)==1 else'BLOCKED_EXACT_REPORTED_GRAIN_CONTEXT_MISSING_OR_AMBIGUOUS',candidates=len(v),target_grain=c['grain'],feature_grain=v[0]['grain']if len(v)==1 else None)for i,v in atmospheric.items()}
  if not plans:continue
  key=(c['source'],c['station'],digest(c['grain']));peers=by_node[key]
  target=dict(target_item=c['item'],target_type=sem['v2_type'],derived_target=False,native_dependencies=[c['item']],native_choice_ids=[c['choice_id']])
  targets.append((c,target,plans,peers))
 # Derived targets are additions; the original 218 native-item universe is intact.
 for key,peers in sorted(by_node.items()):
  lookup={c['item']:c for c in peers}
  for speed,direction in PAIR_CODES:
   if speed not in lookup or direction not in lookup:continue
   s,d=lookup[speed],lookup[direction]
   if classify(s)['v2_type']!='SCALAR'or not degree_reference(d)or not unit_signature(s):continue
   plans=protocol_candidates(s)
   if not plans:continue
   target=dict(target_item='DERIVED_VECTOR:'+speed+'+'+direction,target_type='VECTOR',derived_target=True,native_dependencies=[speed,direction],native_choice_ids=[s['choice_id'],d['choice_id']])
   targets.append((s,target,plans,peers))
 local=[]
 for choice,target,plans,peers in targets:
  primary=plans[0];pkey=primary['protocol_id']+'-'+digest(primary['window'])[:12];protocols[pkey]=dict(primary,protocol_instance_id=pkey)
  known={c['item']:c for c in peers if classify(c)['eligibility_status'].startswith('SUPPORTED')}
  selected=[known[i]for i in target['native_dependencies']if i in known]
  # Source/grain identity is exact; no surface-weather to deep-sensor bridge is invented.
  preferences=['WATER_TEMP','SALINITY','AIR_PRES','AIR_TEMP','WIND_SPEED','WIND_DIRECT']
  others=sorted((c for c in peers if c['item']not in target['native_dependencies']and classify(c)['eligibility_status'].startswith('SUPPORTED')),key=lambda c:(preferences.index(c['item'])if c['item']in preferences else len(preferences),c['item']))
  for c in others:
   width=sum(2 if classify(x)['v2_type']=='CIRCULAR'else 1 for x in selected)
   if width+(2 if classify(c)['v2_type']=='CIRCULAR'else 1)+(2 if target['target_type']=='VECTOR'else 0)<=8:selected.append(c)
  scalar=[c['item']for c in selected if classify(c)['v2_type']=='SCALAR'];circular=[c['item']for c in selected if classify(c)['v2_type']=='CIRCULAR']
  features,target_keys=feature_schema(target,scalar,circular)
  coords,evidence=_coordinates(choice['station'],registry,registry_sha)
  node=dict(node_id=choice['station'],station=choice['station'],source=choice['source'],grain=choice['grain'],choices={c['item']:c['choice_id']for c in selected},coordinates=coords,coordinate_evidence=evidence)
  spec=dict(target,source=choice['source'],grain=choice['grain'],protocol_id=pkey,protocol=protocols[pkey],window=primary['window'],
   nodes=[node],scalar_items=scalar,circular_items=circular,features=features,target_components=target_keys,feature_ids=[f['key']for f in features],
   layout='SYNCHRONOUS_NODE_CUBE',case_kind='NATIVE_CHANNEL_LOCAL_FALLBACK',numeric_direction_convention=CONVENTION,
   inventory_sha256=raw['inventory_sha256'],physical_approved=False,production_approved=False)
  minimal_nodes=[dict(node,choices={i:v for i,v in node['choices'].items()if i in target['native_dependencies']})]
  ss=[i for i in scalar if i in target['native_dependencies']];cc=[i for i in circular if i in target['native_dependencies']]
  target_features=[f for f in features if f['key']in target_keys]
  local.append(dict(spec,nodes=minimal_nodes,scalar_items=ss,circular_items=cc,features=target_features,feature_ids=target_keys,
                    case_kind='NATIVE_CHANNEL_UNIVARIATE_LOCAL_FALLBACK'))
  if len(features)>len(target_keys):local.append(dict(spec,case_kind='NATIVE_CHANNEL_MULTIVARIATE_LOCAL'))
  if any(v is not None for v in choice['grain'].values()):
   context=[c for c in selected if c['item']in target['native_dependencies']];bindings={c['item']:dict(choice_id=c['choice_id'],source=c['source'],station=c['station'],grain=c['grain'])for c in context};added=[];blocked=[]
   for item in ('AIR_PRES','AIR_TEMP','WIND_SPEED','WIND_DIRECT'):
    if item in bindings:continue
    options=[c for c in channels if c['source']==choice['source']and c['station']==choice['station']and c['item']==item]
    if len(options)!=1:
     blocked.append(dict(item=item,reason='SAME_STATION_REPORTED_GRAIN_CONTEXT_MISSING_OR_AMBIGUOUS',candidates=len(options)));continue
    candidate=options[0]
    if candidate['grain']==choice['grain']or not classify(candidate)['eligibility_status'].startswith('SUPPORTED'):continue
    width=sum(2 if classify(x)['v2_type']=='CIRCULAR'else 1 for x in context)+(2 if target['target_type']=='VECTOR'else 0)
    if width+(2 if classify(candidate)['v2_type']=='CIRCULAR'else 1)>8:continue
    context.append(candidate);bindings[item]=dict(choice_id=candidate['choice_id'],source=candidate['source'],station=candidate['station'],grain=candidate['grain']);added.append(item)
   if added:
    cs=[c['item']for c in context if classify(c)['v2_type']=='SCALAR'];cd=[c['item']for c in context if classify(c)['v2_type']=='CIRCULAR'];ff,tt=feature_schema(target,cs,cd)
    contextual_node=dict(node,choices={c['item']:c['choice_id']for c in context},feature_bindings=bindings)
    local.append(dict(spec,nodes=[contextual_node],scalar_items=cs,circular_items=cd,features=ff,feature_ids=[f['key']for f in ff],case_kind='EXPLICIT_SAME_STATION_CONTEXT_MULTIVARIATE',context_covariates=added,context_unavailable=blocked,context_policy='UNIQUE_EXACT_SOURCE_STATION_ATMOSPHERIC_CHANNEL_ACTUAL_REPORTED_GRAIN_NATIVE_CLOCK_JOIN_NO_TARGET_LAYER_OR_SURFACE_ASSUMPTION'))
 def add(spec):
  cid='fcase-'+digest(spec)[:24]
  N=len(spec['nodes']);D=len(spec['target_components']);F=len(spec['feature_ids']);coords=all(n.get('coordinates')for n in spec['nodes'])
  variants=dict(LOCAL='PLANNED',MULTIVARIATE='PLANNED'if F>D else'NOT_APPLICABLE_NO_ADDITIONAL_FEATURES',
   POOLED='PLANNED'if N>1 else'NOT_APPLICABLE_SINGLE_NATIVE_NODE',
   GRAPH='BLOCKED_RAGGED_NO_SYNCHRONOUS_NODE_AXIS'if spec['layout']=='RAGGED_NODE_ROWS'else'BLOCKED_MINIMUM_THREE_NODES'if N<3 else'BLOCKED_EXACT_COORDINATES_REQUIRED'if not coords else'PLANNED_POINT_GRAPH_NOT_HYDRODYNAMIC_GRID',
   CONVLSTM='BLOCKED_REGULAR_GRID_GEOMETRY_NOT_AVAILABLE')
  cases.append(dict(case_id=cid,spec_sha256=digest(spec),spec=spec,target_item=spec['target_item'],target_type=spec['target_type'],derived_target=spec['derived_target'],native_dependencies=spec['native_dependencies'],
   source=spec['source'],grain=spec['grain'],nodes=spec['nodes'],node_ids=[n['node_id']for n in spec['nodes']],node_count=len(spec['nodes']),layout=spec['layout'],case_kind=spec['case_kind'],
   protocol_id=spec['protocol_id'],window=spec['window'],feature_ids=spec['feature_ids'],variant_dispositions=variants,status='PLANNED_REQUIRES_ACTUAL_PREPARATION',reason_codes=[],required_action=['PREPARE_AND_VERIFY_TRAIN_VALIDATION_BEFORE_TRAINING'],dataset_id=None,manifest_sha256=None,split_counts={},clock_basis='NATIVE_SOURCE_CLOCK_UNVERIFIED_HOUR_END'))
 for spec in local:add(spec)
 groups=defaultdict(list)
 for spec in local:
  ref=unit_signature(next(c for c in channels if c['choice_id']==spec['native_choice_ids'][0]))
  if not ref:continue
  units={i:unit_signature(next(c for c in channels if c['choice_id']==cid))for i,cid in spec['nodes'][0]['choices'].items()}
  if any(not v for v in units.values()):continue
  key=digest(dict(source=spec['source'],item=spec['target_item'],type=spec['target_type'],grain=spec['grain'],protocol=spec['protocol_id'],unit_reference=ref,feature_units=units,features=spec['feature_ids'],feature_binding_grains={i:b['grain']for i,b in spec['nodes'][0].get('feature_bindings',{}).items()}))
  groups[key].append(spec)
 for grouped in groups.values():
  nodes=sorted([s['nodes'][0]for s in grouped],key=lambda n:n['station'])
  if len(nodes)<2:continue
  first=grouped[0];global_spec=dict(first,nodes=nodes,layout='RAGGED_NODE_ROWS',case_kind='GLOBAL_COMPATIBLE_POOLED_ALL_NODES',global_compatible_node_count=len(nodes),not_a_synchronous_global_graph=True)
  if len(first['feature_ids'])>len(first['target_components']):add(global_spec)
  for start in range(0,len(nodes),max_sync_nodes):
   cohort=nodes[start:start+max_sync_nodes]
   if len(cohort)<2:continue
   add(dict(first,nodes=cohort,layout='SYNCHRONOUS_NODE_CUBE',case_kind='SYNC_POINT_GRAPH_COHORT',global_compatible_node_count=len(nodes),cohort_partition=dict(index=start//max_sync_nodes,max_nodes=max_sync_nodes,total_nodes=len(nodes),not_full_all_station_graph=True)))
 # A target-only global pool includes every compatible node even when covariate
 # availability differs. Multivariate pools above retain their exact contract.
 unigroups=defaultdict(list)
 for spec in local:
  if spec['case_kind']!='NATIVE_CHANNEL_UNIVARIATE_LOCAL_FALLBACK':continue
  choice=next(c for c in channels if c['choice_id']==spec['native_choice_ids'][0]);unit=unit_signature(choice)
  if unit:unigroups[digest(dict(source=spec['source'],target=spec['target_item'],grain=spec['grain'],protocol=spec['protocol_id'],unit=unit))].append(spec)
 for grouped in unigroups.values():
  if len(grouped)<2:continue
  first=grouped[0];native=set(first['native_dependencies']);ss=[i for i in first['scalar_items']if i in native];cc=[i for i in first['circular_items']if i in native];ff,tt=feature_schema(first,ss,cc);ff=[f for f in ff if f['key']in tt]
  nodes=[dict(s['nodes'][0],choices={i:v for i,v in s['nodes'][0]['choices'].items()if i in native})for s in sorted(grouped,key=lambda s:s['nodes'][0]['station'])]
  add(dict(first,nodes=nodes,scalar_items=ss,circular_items=cc,features=ff,feature_ids=[f['key']for f in ff],target_components=tt,layout='RAGGED_NODE_ROWS',case_kind='GLOBAL_UNIVARIATE_ALL_COMPATIBLE_NODES',global_compatible_node_count=len(nodes),not_a_synchronous_global_graph=True))
 cases={r['case_id']:r for r in cases};cases=list(cases.values())
 linked=defaultdict(list)
 for case in cases:
  for node in case['nodes']:
   for choice in node['choices'].values():linked[choice].append(case['case_id'])
 for c in channel_rows:c['case_ids']=sorted(set(linked[c['choice_id']]))
 old_by={r['station_code']:r for r in legacy['stations']};rec_by={r['station']:r for r in recovered.get('rows',[])}
 registry_codes={r['station_id']for r in registry};universe=sorted(registry_codes|{c['station']for c in channels}|set(old_by))
 reconciliation=[]
 for code in universe:
  held=[c for c in channel_rows if c['station']==code];old=old_by.get(code,{});rec=rec_by.get(code)
  reconciliation.append(dict(station_code=code,registered_entity=code in registry_codes,old_status=old.get('readiness_status'),reason_codes=old.get('reason_codes',[]),modern_channel_count=len(held),case_ids=sorted({i for c in held for i in c['case_ids']}),
   legacy_training=dict(study_id='long-study-d15c67f9335e199c7bf3',status='SEPARATE_FROZEN_CAMPAIGN_STATUS_READ_AT_REQUEST_TIME',prepared_eligible=old.get('readiness_status')=='READY')if old else None,
   recovered={**{k:rec[k]for k in ('status','dataset_id','manifest_sha256','effective_target_fit_months','qualified_source_train_months','splits')if k in rec},'v2_training_queue':dict(queue_id='legacyq-'+digest(rec)[:24],status='BLOCKED_NEW_SELECTOR_BOUND_TEST_BRIDGE_REQUIRED',source_training_input_ready=rec.get('status')=='READY_TRAIN_VALIDATION',model_fits_in_v2=0,required_action=['IMPLEMENT_NEW_VERSION_LEGACY_TEST_ACCESS_AND_7_14_30_DAY_MODEL_PROFILE_WITHOUT_CHANGING_OLD_17_NODE_POPULATION'])}if rec else None,
   required_action=['TRACK_EXISTING_LEGACY_WORKER_AND_SEPARATE_TARGET_ONLY_QUEUE']if old else ['NATIVE_CHANNEL_PREPARATION'if held else'FIND_OR_RECONCILE_SOURCE_NOT_GLOBALLY_ABSENT'] ))
 item_rows=[]
 for item in raw['items']:
  rows=[c for c in channel_rows if c['item']==item['item_code']]
  item_rows.append(dict(item,v2_type=rows[0]['v2_type'],channel_status_counts=dict(Counter(c['eligibility_status']for c in rows)),case_ids=sorted({i for c in rows for i in c['case_ids']}),required_action=sorted({a for c in rows for a in c['required_action']})))
 packet=dict(schema_version=VERSION,inventory_sha256=raw['inventory_sha256'],snapshot=raw['snapshot'],inventory_scope=raw['inventory_scope'],
  source_binding=raw['binding'],items=item_rows,channels=channel_rows,cases=cases,cohorts=[dict(c,cohort_id=c['case_id'])for c in cases if c['node_count']>1],protocols=list(protocols.values()),
  registry_station_count=len(registry_codes),station_reconciliation=reconciliation,legacy_entities=[r for r in reconciliation if r['station_code']in old_by],legacy_recovered=[r for r in reconciliation if r['recovered']],additional_source_scopes=raw.get('additional_source_scopes',[]),
  summary=dict(raw['summary'],registry_station_count=len(registry_codes),reconciled_entity_count=len(reconciliation),cases=len(cases),global_ragged_cases=sum(c['layout']=='RAGGED_NODE_ROWS'for c in cases),
   sync_graph_cohorts=sum(c['case_kind']=='SYNC_POINT_GRAPH_COHORT'for c in cases),max_sync_nodes=max_sync_nodes,channel_dispositions=dict(Counter(c['eligibility_status']for c in channel_rows))),
  resource_policy=dict(max_sync_nodes=max_sync_nodes,matrix_budget_bytes=ARRAY_BUDGET_BYTES,fit_workers=1,no_resident_all_item_tensor=True,global_pool_is_ragged_not_complete_mask=True),
  development_only=True,production_approved=False,operational_writes=0,model_fits=0,metadata_is_not_numeric_preparation=True)
 packet['catalog_sha256']=digest(packet)
 output.mkdir(parents=True,exist_ok=True);write(output/'catalog.json',packet)
 projection=_public_projection(packet);projection['public_projection_sha256']=digest(projection)
 write(output/'public-catalog.json',projection)
 return packet


@lru_cache(maxsize=2)
def _private_snapshot(path,mtime_ns,size):
 result=read(path);expected=result.pop('catalog_sha256',None)
 if digest(result)!=expected:raise ExpansionError('EXPANSION_CATALOG_CHANGED')
 result['catalog_sha256']=expected
 return result


def private_catalog(*,root=None):
 output=Path(root or ROOT);path=safe(output/'catalog.json',output)
 if not path.is_file():raise ExpansionError('EXPANSION_CATALOG_NOT_PREPARED',503)
 stat=path.stat();return _private_snapshot(str(path),stat.st_mtime_ns,stat.st_size)


def _public_projection(full):
 result={k:v for k,v in full.items()if k not in {'items','channels','cases','cohorts','source_binding'}}
 result['source_binding_sha256']=digest(full['source_binding'])
 channel_keys={'choice_id','source','station','item','grain','held_rows','numeric_rows','numeric_count_complete','first','last','representation','original_representation','v2_type','eligibility_status','v2_reason_codes','original_reason_codes','required_action','case_ids','protocol_ids','clock_basis','unit','physical_approved','context_binding_readiness'}
 by_case={c['case_id']:c for c in full['cases']}
 result['channels']=[]
 for c in full['channels']:
  row={k:v for k,v in c.items()if k in channel_keys};row['case_ids']=[i for i in row['case_ids']if c['item']in by_case[i]['native_dependencies']]
  row['covariate_case_count']=len(c['case_ids'])-len(row['case_ids']);result['channels'].append(row)
 for key in ('station_reconciliation','legacy_entities','legacy_recovered'):
  result[key]=[{**{k:v for k,v in r.items()if k!='case_ids'},'case_count':len(r.get('case_ids',[]))}for r in full[key]]
 result['items']=[{k:v for k,v in i.items()if k not in {'monthly_coverage','case_ids'}}for i in full['items']]
 result['cases']=[]
 for c in full['cases']:
  row={k:v for k,v in c.items()if k not in {'spec','nodes'}}
  row['nodes']=[{k:v for k,v in n.items()if k in {'node_id','station','source','grain','coordinates','feature_bindings'}}for n in c['nodes']]
  for node in row['nodes']:
   if node.get('feature_bindings'):
    node['feature_bindings']={i:dict(v,target_grain=node['grain'],binding_basis='EXACT_SAME_SOURCE_STATION_UNIQUE_ATMOSPHERIC_CHANNEL_ACTUAL_REPORTED_GRAIN')for i,v in node['feature_bindings'].items()}
  result['cases'].append(row)
 result['cohorts']=[{'cohort_id':c['case_id'],'case_id':c['case_id']}for c in full['cases']if c['node_count']>1]
 return result


def public_catalog(*,root=None):
 """Read compact metadata only; never decode source or rewrite the snapshot."""
 output=Path(root or ROOT);path=output/'public-catalog.json'
 if path.is_file():
  result=read(safe(path,output));expected=result.pop('public_projection_sha256',None)
  if digest(result)!=expected:raise ExpansionError('PUBLIC_CATALOG_PROJECTION_CHANGED')
 else:result=_public_projection(private_catalog(root=output))
 status=output/'preparation-index.json'
 if status.is_file():
  states=read(status);result['preparation_status_sha256']=sha(status)
  for case in result['cases']:
   if case['case_id']in states:case.update(states[case['case_id']])
  result['preparation_snapshot_at']=states.get('_updated_at')
 result['public_projection_sha256']=digest(result)
 return result
