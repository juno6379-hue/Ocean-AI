"""Metadata plans are not numeric readiness or model evaluation evidence."""
from copy import deepcopy
from datetime import datetime
import pytest
from app.services import fusion_expansion_catalog as c
from app.scripts.prepare_fusion_expansion import preparation_order


def choice(item,station='TW_0001',source='GD_OBS_BU',grain=None,kind='SCALAR'):
 months=[f'{y}-{m:02}'for y in (2024,2025,2026)for m in range(1,13)if y!=2026 or m<=9]
 return dict(choice_id=c.digest(dict(item=item,station=station,source=source,grain=grain)),source=source,station=station,item=item,grain=grain or{d:None for d in c.base.DEPTH_KEYS},representation=kind,scalar_forecast_eligible=kind=='SCALAR',held_rows=1000,numeric_rows=1000,numeric_count_complete=True,first='2024-01-01T00:00:00',last='2026-09-30T23:59:00',monthly_coverage=[dict(month=m,held_rows=30,numeric_rows=30)for m in months],unit_evidence=[dict(sql=station.split('_')[0]+'.sql',sql_sha256='a'*64,unit_literal='deg'if kind=='CIRCULAR_DEGREES'else'm')],reason_codes=[])


def build(tmp_path,channels):
 items=sorted({x['item']for x in channels});raw=dict(channels=channels,items=[dict(item_code=i,label=i)for i in items],inventory_sha256='b'*64,binding=dict(asset_index_sha256='a'*64),snapshot='synthetic-isolated',inventory_scope='SYNTHETIC_TEST_ONLY',summary=dict(items=len(items),channels=len(channels)),additional_source_scopes=[])
 registry=[dict(station_id=s,latitude=33+i/10,longitude=126+i/10)for i,s in enumerate(sorted({x['station']for x in channels}))]
 return c.build_catalog(root=tmp_path,source_catalog=raw,registry=registry,legacy=dict(stations=[dict(station_code='LEGACY_ONLY',readiness_status='SOURCE_NOT_FOUND',reason_codes=['SOURCE_NOT_FOUND'])]),recovered=dict(rows=[]))


def test_eval_end_and_july_only_retained_but_no_fake_fallback(tmp_path):
 x=choice('T');plans=c.protocol_candidates(x);assert plans and all(p['window']['end']<='2026-07-01T00:00:00'for p in plans)
 x['monthly_coverage']=[dict(month='2026-07',held_rows=99,numeric_rows=99)];x['first']='2026-07-01T00:00:00';x['last']='2026-07-31T23:59:00'
 packet=build(tmp_path,[x]);assert len(packet['channels'])==1 and not packet['cases']
 assert packet['channels'][0]['v2_reason_codes']==['DIAGNOSTIC_ONLY_OUTSIDE_EVALUATION_POLICY']


def test_all_exact_channels_preserved_and_global_pool_not_eight_node_substitute(tmp_path):
 channels=[choice('WATER_TEMP',station=f'TW_{i:04}')for i in range(1,13)]
 packet=build(tmp_path,channels);assert {r['choice_id']for r in packet['channels']}=={r['choice_id']for r in channels}
 global_cases=[r for r in packet['cases']if r['case_kind']=='GLOBAL_UNIVARIATE_ALL_COMPATIBLE_NODES']
 assert len(global_cases)==1 and global_cases[0]['node_count']==12
 assert global_cases[0]['layout']=='RAGGED_NODE_ROWS'and global_cases[0]['variant_dispositions']['GRAPH'].startswith('BLOCKED_RAGGED')
 graph=[r for r in packet['cases']if r['case_kind']=='SYNC_POINT_GRAPH_COHORT'];assert sorted(r['node_count']for r in graph)==[4,8]
 assert all(r['status']=='PLANNED_REQUIRES_ACTUAL_PREPARATION'and r['dataset_id']is None for r in packet['cases'])
 assert packet['legacy_entities'][0]['station_code']=='LEGACY_ONLY'


def test_depth_context_is_explicit_unique_and_local_fallback_remains(tmp_path):
 grain=dict(depth_step='1',depth_from='3',depth_to='3');t=choice('WATER_TEMP',grain=grain);p=choice('AIR_PRES');w=choice('WIND_DIRECT',kind='CIRCULAR_DEGREES')
 packet=build(tmp_path,[t,p,w]);context=[r for r in packet['cases']if r['case_kind']=='EXPLICIT_SAME_STATION_CONTEXT_MULTIVARIATE']
 assert len(context)==1;node=context[0]['nodes'][0]
 assert node['grain']==grain and node['feature_bindings']['AIR_PRES']['grain']==p['grain']
 assert context[0]['spec']['feature_ids'][0]=='WATER_TEMP'
 assert any(r['target_item']=='WATER_TEMP'and r['case_kind']=='NATIVE_CHANNEL_UNIVARIATE_LOCAL_FALLBACK'for r in packet['cases'])
 public=c.public_catalog(root=tmp_path);assert all('spec'not in r for r in public['cases'])
 pub=next(r for r in public['cases']if r['case_id']==context[0]['case_id']);assert pub['nodes'][0]['feature_bindings']['AIR_PRES']['target_grain']==grain


def test_unit_conflict_splits_pools_and_no_alias_merge(tmp_path):
 a=choice('T',station='TW_0001');b=choice('T',station='INCH');b['unit_evidence']=[dict(sql='INCH.sql',unit_literal='cm')]
 packet=build(tmp_path,[a,b]);assert len(packet['channels'])==2
 assert not any(r['layout']=='RAGGED_NODE_ROWS'for r in packet['cases'])


def test_native_direction_and_derived_vector_never_increase_native_item_denominator(tmp_path):
 packet=build(tmp_path,[choice('CURRENT_SPEED'),choice('CURRENT_DIRECT',kind='CIRCULAR_DEGREES')]);assert len(packet['items'])==2
 derived=[r for r in packet['cases']if r['derived_target']];assert derived and all(r['native_dependencies']==['CURRENT_SPEED','CURRENT_DIRECT']for r in derived)
 assert all(r['spec']['feature_ids'][:2]==['NUMERIC_VECTOR_X','NUMERIC_VECTOR_Y']for r in derived)


def test_public_hash_readonly_status_overlay_does_not_rekey_catalog(tmp_path):
 packet=build(tmp_path,[choice('T')]);before=(tmp_path/'catalog.json').read_bytes();case=packet['cases'][0]
 c.write(tmp_path/'preparation-index.json',{case['case_id']:dict(status='READY_TRAIN_VALIDATION',dataset_id='fdata-'+'a'*24),'_updated_at':'NOW'})
 public=c.public_catalog(root=tmp_path);assert public['catalog_sha256']==packet['catalog_sha256'];assert (tmp_path/'catalog.json').read_bytes()==before
 assert public['cases'][0]['status']=='READY_TRAIN_VALIDATION'and public['preparation_snapshot_at']=='NOW'
 assert 'source_binding'not in public and 'source_binding_sha256'in public
 assert all(set(row)=={'cohort_id','case_id'}for row in public['cohorts'])


def test_preparation_order_covers_every_case_without_performance_priority():
 cases=[dict(case_id=str(i),target_item=t,source=s,case_kind='NATIVE_CHANNEL_UNIVARIATE_LOCAL_FALLBACK',nodes=[dict(station=str(i))])for i,(t,s)in enumerate([('A','X'),('A','X'),('B','X'),('C','Y')])]
 order=list(preparation_order(cases));assert len({r['case_id']for r in order})==4
 assert {r['target_item']for r in order[:3]}=={'A','B','C'}
