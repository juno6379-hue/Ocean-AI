"""Separate causal, typed multi-node datasets; existing experiments are untouched.

Angles use an explicit engineering numeric-degree convention. Source SQL labels
are references, not historical physical approval. TEST values are first decoded
after a hash-bound closed VALIDATION selector is supplied.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets

import numpy as np
import pyarrow as pa

from app.core.atomic_io import replace_with_retry
from app.services import all_observation_data as base

ROOT = Path('D:/AI_Observation/outputs/fusion-study-20261209')
VERSION = 'fusion-dataset-1'
CONVENTION = 'DECLARED_NUMERIC_DEGREES_CLOCKWISE_FROM_Y_X_SIN_Y_COS_NO_PHYSICAL_TO_FROM_CLAIM'
WINDOW = dict(start='2023-01-01T00:00:00', train_end='2025-01-01T00:00:00', validation_end='2026-01-01T00:00:00', end='2026-07-01T00:00:00')
ID = re.compile(r'fusion-[0-9a-f]{24}')
SHA = re.compile(r'[0-9a-f]{64}')
ITEMS = ['WATER_TEMP', 'SALINITY', 'AIR_PRES', 'WIND_SPEED', 'WIND_DIRECT', 'CURRENT_SPEED', 'CURRENT_DIRECT']


class FusionError(ValueError):
    def __init__(self, code, status_code=409):
        self.code, self.status_code = code, status_code
        super().__init__(code)


def digest(value):
    return hashlib.sha256(base.canonical(value)).hexdigest()


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _safe(path, root):
    try:
        return base._safe(path, root)
    except base.DataError:
        raise FusionError('FUSION_PATH_OUTSIDE_ROOT_OR_REPARSE') from None


def _write(path, payload, *, immutable=False):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    binary = base.canonical(payload)
    if immutable and path.exists():
        if path.read_bytes() != binary:
            raise FusionError('IMMUTABLE_DATASET_RECORD_CHANGED')
        return sha(path)
    temporary = path.with_name(path.name + '.' + secrets.token_hex(8) + '.tmp')
    with temporary.open('xb') as stream:
        stream.write(binary)
    replace_with_retry(temporary, path)
    return hashlib.sha256(binary).hexdigest()


def _npz(path, **arrays):
    if any(np.asarray(value).dtype.hasobject for value in arrays.values()):
        raise FusionError('OBJECT_OR_PICKLED_ARRAY_FORBIDDEN')
    if any(np.issubdtype(np.asarray(value).dtype,np.number)and not np.isfinite(value).all()for value in arrays.values()):
        raise FusionError('NONFINITE_DATASET_ARRAY_FORBIDDEN')
    path = Path(path); temporary = path.with_name(path.name + '.' + secrets.token_hex(8) + '.tmp')
    path.parent.mkdir(parents=True, exist_ok=True)
    with temporary.open('xb') as stream:
        np.savez_compressed(stream, **arrays)
    if path.exists():
        with np.load(path, allow_pickle=False) as old:
            if set(old.files) != set(arrays) or any(not np.array_equal(old[k], v) for k, v in arrays.items()):
                raise FusionError('IMMUTABLE_DATASET_ARRAY_CHANGED')
        temporary.unlink()
    else:
        replace_with_retry(temporary, path)
    return dict(name=path.name, sha256=sha(path), bytes=path.stat().st_size)


def _read(path):
    return json.loads(Path(path).read_bytes())


def _clock(value):
    return base._stamp(value)


def direction_evidence(choice):
    family = 'TW.sql' if choice['station'].startswith('TW_') else 'HB.sql' if choice['station'].startswith('HB_') else 'KG.sql' if choice['station'].startswith('KG_') else 'DT.sql' if choice['station'].startswith('DT_') else None
    evidence = [e for e in choice.get('unit_evidence', []) if e.get('unit_literal', '').lower() == 'deg' and e.get('sql') == family]
    if not evidence:
        raise FusionError('SOURCE_DIRECTION_DEGREE_REFERENCE_NOT_FOUND', 422)
    for item in evidence:
        path = Path('D:/AI_Observation/source/historical/spool(2001_2021)/00_sql') / item['sql']
        if sha(path) != item['sql_sha256']:
            raise FusionError('DIRECTION_SQL_REFERENCE_CHANGED')
    return dict(reference=evidence, assumption=CONVENTION, source_unit_approved=False,
                same_historical_sensor_confirmed=False, true_magnetic_to_from_confirmed=False)


def registry_nodes(codes, *, metadata_path=None):
    path = Path(metadata_path or ROOT / 'station-registry-metadata.json')
    records = _read(path)
    result = []
    for code in codes:
        matches = [row for row in records if row.get('station_id') == code]
        if len(matches) != 1:
            raise FusionError('EXACT_STATION_COORDINATE_RECORD_MISSING_OR_AMBIGUOUS', 422)
        row = matches[0];lat, lon = row.get('latitude'), row.get('longitude')
        if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)) or not -90 <= lat <= 90 or not -180 <= lon <= 180:
            raise FusionError('STATION_COORDINATE_UNAVAILABLE_OR_INVALID', 422)
        result.append(dict(station=code, coordinates=dict(latitude=lat, longitude=lon),
            coordinate_evidence=dict(kind='EXACT_CODE_LOCAL_STATION_REGISTRY_RESPONSE', response_sha256=sha(path),
                row_sha256=digest(row), historic_sensor_location_approved=False, reference_document_sha256=row.get('reference_document_sha256'))))
    return result


def graph(nodes, k=2):
    if not 1 <= k < len(nodes):
        raise FusionError('GRAPH_NEIGHBOR_COUNT_INVALID', 422)
    n = len(nodes); distance = np.zeros((n, n), dtype=np.float64); adjacency = np.zeros_like(distance)
    for i, a in enumerate(nodes):
        for j, b in enumerate(nodes):
            if i == j:
                continue
            x, y = a['coordinates'], b['coordinates']
            lat1, lat2 = math.radians(x['latitude']), math.radians(y['latitude'])
            dlat, dlon = lat2-lat1, math.radians(y['longitude']-x['longitude'])
            hav = math.sin(dlat/2)**2+math.cos(lat1)*math.cos(lat2)*math.sin(dlon/2)**2
            distance[i, j] = 6371.0088*2*math.asin(math.sqrt(min(1., hav)))
        nearest = sorted((j for j in range(n) if j != i), key=lambda j:(distance[i,j], nodes[j]['station']))[:k]
        for j in nearest:
            adjacency[i,j] = 1/max(distance[i,j], .001)
        adjacency[i] /= adjacency[i].sum()
    return adjacency, distance


def default_spec(target_type='SCALAR', target_item='WATER_TEMP', *, stations=('TW_0075','TW_0089','TW_0090'), source='GD_OBS_BU', metadata_path=None):
    target_type={'CIRCULAR_DEGREES':'CIRCULAR','VECTOR_UV':'VECTOR'}.get(target_type,target_type)
    catalog = base.public_catalog();nodes = registry_nodes(stations, metadata_path=metadata_path)
    tidal=target_item.startswith('TIDE_LEVEL_')
    required = [target_item,'WATER_TEMP','SALINITY','AIR_PRES','WIND_SPEED','WIND_DIRECT']if tidal else list(ITEMS)
    for node in nodes:
        found = {}
        for item in required:
            options = [c for c in catalog['channels'] if c['source'] == source and c['station'] == node['station'] and c['item'] == item and all(v is None for v in c['grain'].values())]
            if len(options) != 1:
                raise FusionError('EXACT_CHANNEL_MISSING_OR_AMBIGUOUS:' + node['station'] + ':' + item, 422)
            found[item] = options[0]['choice_id']
        node.update(source=source, grain={key:None for key in base.DEPTH_KEYS}, choices=found)
    return dict(schema_version=VERSION, nodes=nodes, target_type=target_type, target_item=target_item,
        scalar_items=[target_item,'WATER_TEMP','SALINITY','AIR_PRES','WIND_SPEED']if tidal else ['WATER_TEMP','SALINITY','AIR_PRES','WIND_SPEED','CURRENT_SPEED'],
        circular_items=['WIND_DIRECT']if tidal else ['WIND_DIRECT','CURRENT_DIRECT'], vector_pair=None if tidal else dict(speed='CURRENT_SPEED',direction='CURRENT_DIRECT'),
        numeric_direction_convention=CONVENTION, window=WINDOW, lookback_steps=24,
        horizons_minutes=[60,360,1440],origin_stride_minutes=360,seasonal_period_minutes=1440,
        minimum_months=dict(TRAIN=12,VALIDATION=12,TEST=6), minimum_month_fraction=.5,
        minimum_origins=dict(TRAIN=60,VALIDATION=30,TEST=30),
        common_population='ALL_NODES_ALL_FEATURES_ALL_HORIZONS_MAXIMUM_FEATURE_MASK_FOR_ALL_VARIANTS',
        unknown_finite_scalar_sentinels='PRESERVED_NO_QC_APPROVAL',inventory_sha256=catalog['inventory_sha256'],
        production_approved=False, previously_unseen_test_claimed=False)


def _validate_spec(spec, catalog):
    if (spec.get('schema_version') != VERSION or spec.get('window') != WINDOW or spec.get('inventory_sha256') != catalog['inventory_sha256']
        or spec.get('numeric_direction_convention') != CONVENTION or spec.get('target_type') not in {'SCALAR','CIRCULAR','VECTOR'}
        or spec.get('lookback_steps') != 24 or spec.get('horizons_minutes') != [60,360,1440] or spec.get('origin_stride_minutes') != 360
        or spec.get('minimum_months')!={'TRAIN':12,'VALIDATION':12,'TEST':6}or spec.get('minimum_month_fraction')!=.5
        or spec.get('minimum_origins')!={'TRAIN':60,'VALIDATION':30,'TEST':30}or spec.get('seasonal_period_minutes')!=1440):
        raise FusionError('FROZEN_FUSION_SPEC_INVALID_OR_STALE', 422)
    if not 3 <= len(spec['nodes']) <= 12 or len({n['station'] for n in spec['nodes']}) != len(spec['nodes']):
        raise FusionError('THREE_TO_TWELVE_EXACT_NODES_REQUIRED', 422)
    choices = {c['choice_id']:c for c in catalog['channels']}
    if len({n['source']for n in spec['nodes']})!=1:
        raise FusionError('CROSS_SOURCE_UNIT_AND_CLOCK_EQUIVALENCE_NOT_APPROVED',422)
    for node in spec['nodes']:
        expected=registry_nodes([node['station']])[0]
        if any(node.get(k)!=expected[k]for k in ('coordinates','coordinate_evidence')):
            raise FusionError('EXACT_COORDINATE_EVIDENCE_CHANGED')
        for item, choice_id in node['choices'].items():
            c = choices.get(choice_id)
            if c is None or any(c[key] != node[key] for key in ('source','station','grain')) or c['item'] != item:
                raise FusionError('FUSION_NODE_CHANNEL_IDENTITY_MISMATCH')
            if item in spec['circular_items']:
                direction_evidence(c)
            elif item in spec['scalar_items']and not c.get('scalar_forecast_eligible'):
                raise FusionError('UNVERIFIED_NONSCALAR_COVARIATE_NOT_ALLOWED',422)
    if spec['target_type'] == 'SCALAR' and spec['target_item'] not in spec['scalar_items']:
        raise FusionError('SCALAR_TARGET_NOT_PRESENT')
    if spec['target_type'] == 'CIRCULAR' and spec['target_item'] not in spec['circular_items']:
        raise FusionError('CIRCULAR_TARGET_NOT_PRESENT')
    return choices


def feature_schema(spec):
    features = [dict(key=i, item=i, representation='SCALAR_RAW_NATIVE', unit=None) for i in spec['scalar_items']]
    for item in spec['circular_items']:
        features.extend(dict(key=item+'_'+suffix,item=item,representation='CONDITIONAL_CIRCULAR_MEAN_'+suffix.upper(),unit='DIMENSIONLESS') for suffix in ('sin','cos'))
    if spec.get('vector_pair'):
        features.extend(dict(key='CURRENT_NUMERIC_'+axis,item=spec['vector_pair'],representation='CONDITIONAL_EXACT_PAIR_NUMERIC_VECTOR',unit=None) for axis in ('X','Y'))
    target = [spec['target_item']] if spec['target_type'] == 'SCALAR' else [spec['target_item']+'_sin',spec['target_item']+'_cos'] if spec['target_type'] == 'CIRCULAR' else ['CURRENT_NUMERIC_X','CURRENT_NUMERIC_Y']
    lookup = {f['key']:f for f in features}
    return [lookup[t] for t in target]+[f for f in features if f['key'] not in target], target


def _prepare_node(node, spec, first, last, catalog, assets, choices, output):
    selected_choices = [choices[node['choices'][item]] for item in sorted(node['choices'])]
    files = list({f['file_index']:f for c in selected_choices for f in base._select_assets(assets,c,first-timedelta(hours=1),last)}.values())
    if not files:
        raise FusionError('FUSION_SOURCE_PERIOD_UNAVAILABLE',422)
    base._verify_files(files)
    identity = dict(node=node,spec_without_target={k:v for k,v in spec.items() if k not in {'target_type','target_item'}},
                    first=first.isoformat(),last=last.isoformat(),files=[dict(file_index=f['file_index'],sha256=f['sha256']) for f in files],producer_sha256=sha(__file__))
    cache = output/'node-cache'/digest(identity)
    if (cache/'receipt.json').exists():
        receipt = _read(cache/'receipt.json')
        if sha(cache/'hours.npz') != receipt['arrays']['sha256'] or sha(cache/'lineage.json.gz') != receipt['lineage']['sha256']:
            raise FusionError('FUSION_NODE_CACHE_CHANGED')
        with np.load(cache/'hours.npz',allow_pickle=False) as p:
            return {k:p[k].copy() for k in p.files},receipt,files
    mapping = [dict(choice_id=c['choice_id'],station_code=c['station'],item_code=c['item'],**c['grain']) for c in selected_choices]
    raw_first,raw_last = first-timedelta(hours=1),last-timedelta(hours=1)
    with base._connection() as con:
        base._normalize(con,files,node['source']);con.register('choice_map',pa.Table.from_pylist(mapping))
        join = 'n.station_code=c.station_code AND n.item_code=c.item_code'+''.join(' AND n.'+key+' IS NOT DISTINCT FROM c.'+key for key in base.DEPTH_KEYS)
        con.execute("CREATE TABLE fusion_raw AS SELECT c.choice_id,n.item_code,try_cast(n.clock_raw AS TIMESTAMP) native_clock,try_cast(n.value_raw AS DOUBLE) v,m.file_index,n.file_row_number,n.source_qc_raw,n.source_mq_raw FROM normalized n JOIN asset_map m USING(filename) JOIN choice_map c ON "+join+" WHERE regexp_full_match(CAST(n.clock_raw AS VARCHAR),?) AND try_cast(n.clock_raw AS TIMESTAMP)>=?::TIMESTAMP AND try_cast(n.clock_raw AS TIMESTAMP)<?::TIMESTAMP LIMIT 20000001",[base.CLOCK.pattern,raw_first.isoformat(),raw_last.isoformat()])
        if con.execute('SELECT count(*) FROM fusion_raw').fetchone()[0]>20_000_000:
            raise FusionError('FUSION_RAW_RESOURCE_BOUND',422)
        policies = {}
        for c in selected_choices:
            hist = con.execute("SELECT d,count(*) n FROM (SELECT epoch(native_clock-lag(native_clock)OVER(ORDER BY native_clock)) d FROM (SELECT DISTINCT native_clock FROM fusion_raw WHERE choice_id=? AND native_clock>=?::TIMESTAMP AND native_clock<?::TIMESTAMP)) WHERE d>0 GROUP BY d ORDER BY n DESC,d LIMIT 50",[c['choice_id'],WINDOW['start'],WINDOW['train_end']]).fetchall()
            if not hist or not 0<hist[0][0]<=3600:
                raise FusionError('TRAIN_ONLY_NATIVE_CADENCE_UNRESOLVED:'+c['item'],422)
            policies[c['item']] = dict(cadence_fit='TRAIN_CLOCKS_ONLY',cadence_seconds=float(hist[0][0]),minimum_unique_finite_clocks=max(1,math.ceil(.5*3600/hist[0][0])),histogram=[dict(seconds=float(d),count=int(n))for d,n in hist],official_qc_approved=False)
        con.execute("CREATE TABLE clocks AS SELECT choice_id,item_code,native_clock,min(v)FILTER(WHERE isfinite(v)) v,min(v)FILTER(WHERE isfinite(v))<>max(v)FILTER(WHERE isfinite(v)) value_conflict,count(*) raw_rows FROM fusion_raw GROUP BY choice_id,item_code,native_clock")
        grouped = con.execute("SELECT item_code,date_trunc('hour',native_clock)+INTERVAL 1 HOUR hour_end,avg(v),avg(sin(radians(v)))FILTER(WHERE v>=0 AND v<=360),avg(cos(radians(v)))FILTER(WHERE v>=0 AND v<=360),count(v),count(v)FILTER(WHERE v>=0 AND v<=360),count(*)FILTER(WHERE value_conflict),sum(raw_rows) FROM clocks GROUP BY item_code,hour_end ORDER BY hour_end,item_code").fetchall()
        qualified = {};audit=Counter()
        for item,clock,mean,sine,cosine,count,angle_count,conflicts,raw_count in grouped:
            if not first<=clock<last:continue
            audit['observed_item_hours']+=1
            if conflicts or count<policies[item]['minimum_unique_finite_clocks']:
                audit['duplicate_conflict_or_insufficient_item_hours']+=1;continue
            if item in spec['circular_items']:
                if angle_count != count or sine is None or cosine is None or math.hypot(sine,cosine)<1e-8:
                    audit['invalid_or_undefined_circular_item_hours']+=1;continue
                qualified[(clock,item)] = (float(sine),float(cosine))
            elif mean is not None and math.isfinite(mean):qualified[(clock,item)]=(float(mean),)
        pair=spec.get('vector_pair');vectors={}
        if pair:
            points=con.execute("SELECT date_trunc('hour',s.native_clock)+INTERVAL 1 HOUR hour_end,avg(s.v*sin(radians(d.v))),avg(s.v*cos(radians(d.v))),count(*) FROM clocks s JOIN clocks d ON s.native_clock=d.native_clock WHERE s.item_code=? AND d.item_code=? AND isfinite(s.v) AND isfinite(d.v) AND d.v>=0 AND d.v<=360 AND NOT coalesce(s.value_conflict,false) AND NOT coalesce(d.value_conflict,false) GROUP BY hour_end ORDER BY hour_end",[pair['speed'],pair['direction']]).fetchall()
            for clock,x,y,count in points:
                if math.isfinite(x)and math.isfinite(y)and count>=max(policies[pair['speed']]['minimum_unique_finite_clocks'],policies[pair['direction']]['minimum_unique_finite_clocks']) and (clock,pair['speed'])in qualified and (clock,pair['direction'])in qualified:
                    vectors[clock]=(float(x),float(y))
        schema,_=feature_schema(dict(spec,target_type='SCALAR',target_item=spec['scalar_items'][0]));keys=[f['key']for f in schema]
        times=[];values=[];lineage=[]
        refs=defaultdict(list)
        for item,clock,index,low,high,count in con.execute("SELECT item_code,date_trunc('hour',native_clock)+INTERVAL 1 HOUR hour_end,file_index,min(file_row_number),max(file_row_number),count(*) FROM fusion_raw GROUP BY item_code,hour_end,file_index ORDER BY hour_end,item_code,file_index").fetchall():
            refs[(clock,item)].append(dict(file_index=int(index),first_parquet_row_number=int(low),last_parquet_row_number=int(high),matching_raw_rows=int(count)))
        for clock in sorted({t for t,item in qualified}):
            if not all((clock,c['item'])in qualified for c in selected_choices) or pair and clock not in vectors:continue
            row={i:qualified[(clock,i)][0] for i in spec['scalar_items']}
            for i in spec['circular_items']:row[i+'_sin'],row[i+'_cos']=qualified[(clock,i)]
            if pair:row['CURRENT_NUMERIC_X'],row['CURRENT_NUMERIC_Y']=vectors[clock]
            times.append(clock.isoformat());values.append([row[k]for k in keys]);lineage.append(dict(hour_end=clock.isoformat(),channels={c['item']:refs[(clock,c['item'])]for c in selected_choices}))
        audit['qualified_joint_hours']=len(times)
        qc={key:[dict(literal=v,rows=int(n))for v,n in con.execute('SELECT '+key+',count(*) FROM fusion_raw GROUP BY '+key+' ORDER BY '+key+' NULLS FIRST').fetchall()]for key in ('source_qc_raw','source_mq_raw')}
    base._verify_files(files);cache.mkdir(parents=True,exist_ok=True)
    arrays=dict(times=np.asarray(times,dtype='U26'),values=np.asarray(values,dtype=np.float64).reshape(-1,len(keys)))
    a=_npz(cache/'hours.npz',**arrays)
    payload=dict(identity=identity,source_files=files,choices=selected_choices,policies=policies,feature_keys=keys,hourly_lineage=lineage,source_qc_literals=qc,audit=dict(audit),no_imputation=True,source_units_approved=False,physical_sensor_validity_approved=False)
    binary=gzip.compress(base.canonical(payload),mtime=0);temporary=cache/('lineage.'+secrets.token_hex(8)+'.tmp');temporary.write_bytes(binary);replace_with_retry(temporary,cache/'lineage.json.gz')
    receipt=dict(schema_version=VERSION,node=node,arrays=a,lineage=dict(name='lineage.json.gz',sha256=sha(cache/'lineage.json.gz')),cache_directory=str(cache),policies=policies,feature_keys=keys,joint_hours=len(times),audit=dict(audit))
    _write(cache/'receipt.json',receipt,immutable=True)
    return arrays,receipt,files


def build_windows(node_arrays, feature_keys, target_keys, spec, split):
    low,high = {'TRAIN':('start','train_end'),'VALIDATION':('train_end','validation_end'),'TEST':('validation_end','end')}[split]
    first,last=_clock(spec['window'][low]),_clock(spec['window'][high]);start=_clock(spec['window']['start'])
    maps=[{_clock(str(t)):row for t,row in zip(a['times'],a['values'])}for a in node_arrays]
    shared=set.intersection(*(set(m)for m in maps));n=len(maps);indices=[feature_keys.index(k)for k in target_keys]
    order=indices+[j for j in range(len(feature_keys))if j not in indices];D=len(indices);L=spec['lookback_steps'];H=len(spec['horizons_minutes'])
    x=[];y=[];seasonal=[];origins=[];targets=[];pairs=[];membership=[]
    for origin in sorted(t for t in shared if first<=t<last and int((t-datetime(1970,1,1)).total_seconds())%(spec['origin_stride_minutes']*60)==0):
        past=[origin-timedelta(hours=j)for j in reversed(range(L))];future=[origin+timedelta(minutes=h)for h in spec['horizons_minutes']]
        periods=spec['seasonal_period_minutes'];seasons=[t-timedelta(minutes=periods*max(1,math.ceil((t-origin).total_seconds()/60/periods)))for t in future]
        if past[0]<start or max(future)>=last or not all(t in shared for t in past+future+seasons):continue
        row=dict(origin_time=origin.isoformat(),target_times=[t.isoformat()for t in future],feature_times=[t.isoformat()for t in past],seasonal_times=[t.isoformat()for t in seasons],split=split)
        pair=digest(dict(nodes=[{k:n[k]for k in ('source','station','grain')}for n in spec['nodes']],row=row));row['pair_id']=pair;membership.append(row)
        x.append([[m[t][order]for t in past]for m in maps]);y.append([[m[t][indices]for t in future]for m in maps]);seasonal.append([[m[t][indices]for t in seasons]for m in maps])
        origins.append(origin.isoformat());targets.append(row['target_times']);pairs.append(pair)
    coverage=[]
    current=first.replace(day=1)
    while current<last:
        nxt=(current.replace(day=28)+timedelta(days=4)).replace(day=1)
        expected=(min(nxt,last)-max(current,first)).total_seconds()/3600
        actual=sum(1 for t in shared if current<=t-timedelta(hours=1)<nxt and first<=t<last)
        coverage.append(dict(month=current.strftime('%Y-%m'),qualified_joint_hours=actual,expected_hours=int(expected),fraction=actual/expected if expected else 0,qualified=actual/expected>=spec['minimum_month_fraction']if expected else False));current=nxt
    sufficient=sum(c['qualified']for c in coverage)>=spec['minimum_months'][split] and len(x)>=spec['minimum_origins'][split]
    arrays=dict(x=np.asarray(x,dtype=np.float64).reshape(-1,n,L,len(order)),y=np.asarray(y,dtype=np.float64).reshape(-1,n,H,D),seasonal=np.asarray(seasonal,dtype=np.float64).reshape(-1,n,H,D),origin_times=np.asarray(origins,dtype='U26'),target_times=np.asarray(targets,dtype='U26').reshape(-1,H),pair_ids=np.asarray(pairs,dtype='U64'))
    return arrays,dict(rows=len(x),coverage=coverage,ready=sufficient,membership=membership,feature_order=order)


def prepare_dataset(spec, *, output_root=ROOT, include_splits=('TRAIN','VALIDATION')):
    if tuple(include_splits)!=('TRAIN','VALIDATION'):
        raise FusionError('INITIAL_PREPARATION_TRAIN_VALIDATION_ONLY',422)
    output=Path(output_root);catalog=base.public_catalog();choices=_validate_spec(spec,catalog);assets=base._private_assets(base.ROOT,catalog)
    bound=dict(spec=spec,producer_sha256=sha(__file__),inventory_sha256=catalog['inventory_sha256'],schema_version=VERSION)
    dataset_id='fusion-'+digest(bound)[:24];folder=_safe(output/dataset_id,output);folder.mkdir(parents=True,exist_ok=True)
    if (folder/'manifest.json').exists():
        existing=_read(folder/'manifest.json')
        if existing['binding']!=bound:raise FusionError('FUSION_BINDING_CHANGED')
        for s in ('TRAIN','VALIDATION'):load_split(dataset_id,s,output_root=output,expected_manifest_sha256=sha(folder/'manifest.json'))
        return dict(dataset_id=dataset_id,manifest_sha256=sha(folder/'manifest.json'),manifest_path=str(folder/'manifest.json'),manifest=existing)
    _write(folder/'frozen-spec.json',bound,immutable=True)
    arrays=[];receipts=[];files={}
    for node in spec['nodes']:
        a,r,f=_prepare_node(node,spec,_clock(WINDOW['start']),_clock(WINDOW['validation_end']),catalog,assets,choices,output)
        arrays.append(a);receipts.append(r);files.update({v['file_index']:v for v in f})
    features,target=feature_schema(spec);master_keys=receipts[0]['feature_keys']
    if any(r['feature_keys']!=master_keys for r in receipts):raise FusionError('NODE_FEATURE_AXIS_MISMATCH')
    splits={}
    for split in include_splits:
        values,details=build_windows(arrays,master_keys,target,spec,split)
        if not details['ready']:
            _write(folder/'preparation-blocked.json',dict(status='BLOCKED',split=split,details={k:v for k,v in details.items()if k!='membership'},node_receipts=receipts))
            raise FusionError('FUSION_COMMON_'+split+'_POPULATION_OR_MONTHS_INSUFFICIENT',422)
        split_dir=folder/split;split_dir.mkdir(exist_ok=True)
        membership=dict(rows=details.pop('membership'));membership['membership_sha256']=digest(membership['rows'])
        ms=_write(split_dir/'membership.json',membership,immutable=True)
        splits[split]=dict(arrays=_npz(split_dir/'packet.npz',**values),membership=dict(name='membership.json',sha256=ms),**details)
    adjacency,distances=graph(spec['nodes']);g=_npz(folder/'graph.npz',adjacency=adjacency,distance_km=distances)
    representation={'SCALAR':'SCALAR','CIRCULAR':'CIRCULAR_DEGREES','VECTOR':'VECTOR_UV'}[spec['target_type']]
    unit_evidence={n['station']:{item:choices[cid].get('unit_evidence',[])for item,cid in n['choices'].items()}for n in spec['nodes']}
    test_files={f['file_index']:f for node in spec['nodes']for cid in node['choices'].values()for f in base._select_assets(assets,choices[cid],_clock(WINDOW['validation_end'])-timedelta(hours=1),_clock(WINDOW['end']))}
    base._verify_files(list(test_files.values()))  # Byte integrity only; no TEST values decoded.
    metadata=dict(representation=representation,node_ids=[n['station']for n in spec['nodes']],source_ids=[n['source']for n in spec['nodes']],feature_ids=[f['key']for f in features],target_components=target,horizons_minutes=spec['horizons_minutes'],cadence_seconds=3600,coordinates=[dict(node_id=n['station'],**n['coordinates'],evidence=n['coordinate_evidence'])for n in spec['nodes']],direction_convention=CONVENTION,unit_evidence=unit_evidence,physical_approved=False,dataset_sha256=digest(bound))
    manifest=dict(schema_version=VERSION,dataset_id=dataset_id,binding=bound,spec=spec,metadata=metadata,representation=representation,nodes=spec['nodes'],features=features,target_components=target,target_type=spec['target_type'],component_count=len(target),node_count=len(arrays),splits=splits,graph=dict(**g,method='EXACT_CODE_CURRENT_METADATA_HAVERSINE_KNN2_ROW_NORMALIZED',historical_location_approved=False,grid_available=False),source_files=list(files.values()),test_source_manifest=list(test_files.values()),test_source_manifest_sha256=digest(list(test_files.values())),node_receipts=receipts,
        test_gate='NOT_DECODED_UNTIL_IMMUTABLE_VALIDATION_ONLY_SELECTOR',test_population_policy='FROZEN_SOURCE_MASK_ALGORITHM_MATERIALIZED_ONCE_AFTER_SELECTOR',common_population_policy=spec['common_population'],clock_basis='NATIVE_UNCONFIRMED_HOUR_END',units_approved=False,physical_source_approved=False,qc_approved=False,no_imputation=True,production_approved=False)
    msha=_write(folder/'manifest.json',manifest,immutable=True)
    return dict(dataset_id=dataset_id,manifest_sha256=msha,manifest_path=str(folder/'manifest.json'),manifest=manifest)


def load_split(dataset_id, split, *, expected_manifest_sha256, output_root=ROOT, allow_test=False):
    if not ID.fullmatch(str(dataset_id))or split not in {'TRAIN','VALIDATION','TEST'}:raise FusionError('DATASET_OR_SPLIT_INVALID',422)
    folder=_safe(Path(output_root)/dataset_id,output_root)
    if sha(folder/'manifest.json')!=expected_manifest_sha256:raise FusionError('DATASET_MANIFEST_CHANGED')
    manifest=_read(folder/'manifest.json')
    if split=='TEST':
        if not allow_test or not(folder/'test-release.json').exists():raise FusionError('TEST_NOT_RELEASED_BY_FROZEN_SELECTOR')
        release=_read(folder/'test-release.json');descriptor=release['split']
    else:descriptor=manifest['splits'][split]
    directory=folder/split
    for d in (descriptor['arrays'],descriptor['membership']):
        if Path(d['name']).name!=d['name']or sha(_safe(directory/d['name'],directory))!=d['sha256']:raise FusionError('DATASET_SPLIT_ARTIFACT_CHANGED')
    with np.load(directory/descriptor['arrays']['name'],allow_pickle=False)as f:result={k:f[k].copy()for k in f.files}
    if not np.isfinite(result['x']).all()or not np.isfinite(result['y']).all():raise FusionError('NONFINITE_FUSION_ARRAY')
    return result


def materialize_test(dataset_id, *, expected_manifest_sha256, selector_path, selector_sha256, output_root=ROOT):
    folder=_safe(Path(output_root)/dataset_id,output_root)
    selector_path=_safe(selector_path,Path('D:/AI_Observation/outputs/fusion-benchmarks'))
    if sha(folder/'manifest.json')!=expected_manifest_sha256 or sha(selector_path)!=selector_sha256:raise FusionError('TEST_GATE_HASH_CHANGED')
    selector=_read(selector_path)
    if (selector.get('dataset_id')!=dataset_id or selector.get('dataset_manifest_sha256')!=expected_manifest_sha256
        or selector.get('selection_basis')!='VALIDATION_ONLY' or selector.get('test_used')is not False
        or selector.get('all_candidates_closed')is not True):raise FusionError('VALIDATION_SELECTOR_NOT_CLOSED_OR_NOT_BOUND')
    candidate_manifests=selector.get('candidate_manifests');artifacts=selector.get('artifacts')
    if not isinstance(candidate_manifests,dict)or not candidate_manifests or not isinstance(artifacts,dict):raise FusionError('SELECTOR_CANDIDATE_PROOFS_MISSING')
    for cid,proof in candidate_manifests.items():
        path=_safe(proof['path'],Path('D:/AI_Observation/outputs/fusion-benchmarks'))
        if sha(path)!=proof['sha256']or proof.get('status')not in {'SUCCEEDED','FAILED','BLOCKED'}:raise FusionError('SELECTOR_CANDIDATE_PROOF_CHANGED')
        result=_read(path)
        if result.get('dataset_id')!=dataset_id or result.get('dataset_manifest_sha256')!=expected_manifest_sha256 or result.get('status')!=proof['status']:raise FusionError('SELECTOR_CANDIDATE_DATASET_BINDING_MISMATCH')
        if proof['status']=='SUCCEEDED'and not artifacts.get(cid):raise FusionError('SUCCESSFUL_CANDIDATE_ARTIFACTS_MISSING')
        for artifact in artifacts.get(cid,[]):
            path=_safe(artifact['path'],Path('D:/AI_Observation/outputs/fusion-benchmarks'))
            if sha(path)!=artifact['sha256']:raise FusionError('SELECTOR_MODEL_ARTIFACT_CHANGED')
    plan_path=selector_path.parent/'plan.json'
    if not plan_path.is_file()or sha(plan_path)!=selector.get('plan_sha256'):raise FusionError('SELECTOR_PLAN_PROOF_CHANGED')
    if(folder/'test-release.json').exists():
        release=_read(folder/'test-release.json')
        if release['selector_sha256']!=selector_sha256:raise FusionError('TEST_ALREADY_RELEASED_FOR_DIFFERENT_SELECTOR')
        load_split(dataset_id,'TEST',expected_manifest_sha256=expected_manifest_sha256,output_root=output_root,allow_test=True)
        return release
    manifest=_read(folder/'manifest.json');spec=manifest['spec'];catalog=base.public_catalog();choices=_validate_spec(spec,catalog);assets=base._private_assets(base.ROOT,catalog)
    # TRAIN clock fitting remains unchanged; cadence is recomputed only on the
    # same TRAIN clocks by reading the pretest node cache, not TEST intervals.
    arrays=[];receipts=[]
    for node,old in zip(spec['nodes'],manifest['node_receipts']):
        a,r,_=_prepare_node(node,spec,_clock(WINDOW['start']),_clock(WINDOW['end']),catalog,assets,choices,Path(output_root))
        if r['policies']!=old['policies']:raise FusionError('TEST_CHANGED_TRAIN_ONLY_SAMPLING_POLICY')
        arrays.append(a);receipts.append(r)
    _,target=feature_schema(spec);values,details=build_windows(arrays,receipts[0]['feature_keys'],target,spec,'TEST')
    if not details['ready']:raise FusionError('FUSION_COMMON_TEST_POPULATION_OR_MONTHS_INSUFFICIENT',422)
    directory=folder/'TEST';directory.mkdir(exist_ok=True);membership=dict(rows=details.pop('membership'));membership['membership_sha256']=digest(membership['rows'])
    ms=_write(directory/'membership.json',membership,immutable=True)
    release=dict(schema_version=VERSION,dataset_id=dataset_id,dataset_manifest_sha256=expected_manifest_sha256,selector_sha256=selector_sha256,split=dict(arrays=_npz(directory/'packet.npz',**values),membership=dict(name='membership.json',sha256=ms),**details),node_receipts=receipts,test_used_for_fit_or_selection=False)
    _write(folder/'test-release.json',release,immutable=True)
    return release


def recovery_inventory(*, output_root=ROOT):
    catalog=base.public_catalog();records=[]
    legacy_path=Path('D:/AI_Observation/outputs/long-term-forecast-20261209/all-station-readiness.json')
    if not legacy_path.is_file():raise FusionError('LEGACY_READINESS_NOT_FOUND',503)
    legacy=_read(legacy_path)
    if legacy.get('complete')is not True or len(legacy.get('stations',[]))!=legacy.get('station_count'):
        raise FusionError('LEGACY_READINESS_INCOMPLETE_OR_MEMBERSHIP_CHANGED')
    old={s['station_code']:s for s in legacy['stations']}
    for choice in catalog['channels']:
        reasons=list(choice.get('reason_codes',[]));representation=choice['representation']
        support='SUPPORTED_CONDITIONAL_SCALAR'if choice.get('scalar_forecast_eligible')else'REPRESENTATION_REQUIRES_SEPARATE_PROTOCOL'
        if representation=='CIRCULAR_DEGREES':
            try:direction_evidence(choice);support='SUPPORTED_CONDITIONAL_CIRCULAR'
            except FusionError:reasons.append('DIRECTION_UNIT_REFERENCE_NOT_VERIFIED')
        previous=old.get(choice['station'],{});legacy_status=previous.get('readiness_status')
        if choice['months'] and legacy_status not in(None,'READY'):
            reasons.append('MODERN_PARQUET_PRESENT_LEGACY_LONG_TRAIN_STATUS_IS_SEPARATE')
        records.append(dict(choice_id=choice['choice_id'],source=choice['source'],station=choice['station'],item=choice['item'],grain=choice['grain'],representation=representation,typed_preparation_support=support,actual_dataset_prepared=False,period_readiness=choice['period_readiness'],modern_held_rows=choice['held_rows'],legacy_long_term_status=legacy_status,reason_codes=sorted(set(reasons))))
    counts=Counter(c['station']for c in catalog['channels'])
    legacy_entities=[dict(station_code=s['station_code'],source_family=s['source_family'],original_status=s['readiness_status'],original_reason_codes=s['reason_codes'],exact_modern_catalog_channels=counts[s['station_code']],modern_presence_statement='MODERN_PARQUET_PRESENT_LEGACY_TRAIN_VERIFICATION_SEPARATE'if counts[s['station_code']]else'NO_EXACT_CHANNEL_IN_CURRENT_RECONCILED_CATALOG_NOT_GLOBAL_SOURCE_ABSENCE',legacy_univariate_separate_preparation_possible=s['readiness_status']=='UNIVARIATE_ONLY_SEPARATE_STUDY_REQUIRED',legacy_item=s.get('item_code'),legacy_effective_fit_months=s.get('effective_training_months'),actual_dataset_prepared=False)for s in legacy['stations']]
    packet=dict(schema_version='fusion-recovery-inventory-1',inventory_sha256=catalog['inventory_sha256'],channels=len(records),items=catalog['summary']['items'],records=records,legacy_readiness_sha256=sha(legacy_path),legacy_entities=legacy_entities,legacy_entity_count=len(legacy_entities),legacy_status_counts=dict(Counter(s['original_status']for s in legacy_entities)),scope='ALL_RECONCILED_CHANNELS_AND_EXISTING_325_LEGACY_METADATA_ENTITIES_NOT_ALL_RAW_SOURCES',scalar_representation_not_a_claim_of_training=True,grid_status='NO_VERIFIED_REGULAR_GRID_CONVLSTM_BLOCKED',legacy_recovery_status='NEW_LONG_TERM_REPREPARATION_REQUIRED_NO_FROZEN_LEGACY_POLICY_CHANGED',operational_writes=0)
    _write(Path(output_root)/'recovery-inventory.json',packet)
    return packet
