"""Metadata fixtures only; no observation or model access."""
from copy import deepcopy
import pytest
from app.services import fusion_readiness_reconciliation as r


def choice(station,item='TIDE_LEVEL_OTT',source='S',grain=None,unit='cm'):
    return dict(choice_id=station+item+source+str(grain)+unit,station=station,item=item,source=source,grain=grain or{'depth':None},numeric_rows=100,first='2024-01-01',last='2026-06-30',months=[f'{y}-{m:02}'for y in(2024,2025,2026)for m in range(1,13)if y<2026 or m<=6],scalar_forecast_eligible=True,representation='SCALAR',clock_basis='NATIVE',unit_evidence=[dict(sql=station.split('_')[0]+'.sql',unit_literal=unit)])


def legacy(codes):
    return dict(complete=True,station_count=len(codes),stations=[dict(station_code=c,source_family='REGISTRY_METADATA_ONLY',readiness_status='BLOCKED',reason_codes=['SOURCE_NOT_FOUND','TEN_YEAR_NOT_VERIFIED'])for c in codes])


def test_all_entities_classified_without_erasing_original_gates():
    old=legacy(['DT_1','DT_2','DT_3','DT_4','DT_5','DT_6']);old['stations'][0].update(readiness_status='READY',reason_codes=[]);old['stations'][2]['channel_profiles']=[{}]
    catalog=dict(inventory_sha256='a'*64,summary={'items':3},channels=[choice('DT_2'),choice('DT_3'),choice('DT_4','AIR_PRES')])
    value=r.reconcile(catalog,old,{'DT_5':{'dataset_id':'isolated'}})
    assert [x['classification']for x in value['records']]==['LEGACY_MULTIVARIATE_READY_FROZEN_10Y','TIDE_NUMERIC_PRESENT_BRIDGE_PENDING','MODERN_SOURCE_PRESENT_BUT_LONG_DURATION_UNPROVEN','ONLY_OTHER_ITEMS_PRESENT','LEGACY_TARGET_ONLY_RECOVERED_10Y','NO_RECONCILED_MODERN_SOURCE']
    assert all(not x['physical_identity_or_alias_approved']and not x['original_multivariate_gate_cleared']for x in value['records'])
    assert value['records'][1]['old_reason_codes']==['SOURCE_NOT_FOUND','TEN_YEAR_NOT_VERIFIED']


def test_pressure_unknown_and_misspelled_alias_never_become_height():
    catalog=dict(inventory_sha256='b'*64,summary={'items':3},channels=[choice('TW_1','TIDE_PRES'),choice('78','WTP'),choice('DT_1','TIDE_LEVEL_VEGA2'),choice('DT_2','TIDE_LEVEL_VEGA_2'),choice('DT_3','TIDE_LEVEL_WLS_2')])
    value=r.reconcile(catalog,legacy(['TW_1','78','DT_1','DT_2','DT_3']),{})
    result={x['station_code']:x for x in value['records']}
    assert all(result[k]['modern_tide_height_numeric_channels']==0 for k in ['TW_1','78','DT_1'])
    assert all(result[k]['modern_tide_height_numeric_channels']==1 for k in ['DT_2','DT_3'])


def test_incomplete_or_duplicate_legacy_entities_fail_closed():
    catalog=dict(channels=[],inventory_sha256='c'*64,summary={'items':0})
    with pytest.raises(r.io.FusionError,match='DUPLICATE'):r.reconcile(catalog,legacy(['A','A']),{})
    old=legacy(['A']);old['complete']=False
    with pytest.raises(r.io.FusionError,match='INCOMPLETE'):r.reconcile(catalog,old,{})


def test_metadata_plan_never_mixes_source_depth_unit_and_caps_nodes():
    choices=[]
    for source,unit,grain in [('S','ms/cm',None),('S','ms/m',None),('OTHER','ms/cm',None),('S','ms/cm',{'depth':'0'})]:
        choices.extend(choice('KG_'+str(i),item='ELECT_CONDUCT',source=source,unit=unit,grain=grain)for i in range(3))
    plan=r.candidate_plan(dict(channels=choices,inventory_sha256='d'*64))
    assert len(plan['plans'])==4
    assert all(len({(x['source'],r.io.digest(x['grain']),tuple(x['unit_reference']))for x in p['nodes']})==1 and not p['actual_packet_prepared']and not p['model_trained']for p in plan['plans'])
    choices=[choice('DT_'+str(i))for i in range(13)];plan=r.candidate_plan(dict(channels=choices,inventory_sha256='e'*64))
    assert [len(p['nodes'])for p in plan['plans']]==[12,1]and plan['plans'][1]['status']=='BLOCKED_FEWER_THAN_THREE_EXACT_NODES'
    missing=deepcopy(choices[0]);missing['months'].remove('2025-06');assert not r._period_candidate(missing)


def test_public_projection_is_content_hash_bound(tmp_path):
    payload=dict(schema_version=r.VERSION,records=[]);payload['reconciliation_sha256']=r.io.digest(payload);r.io._write(tmp_path/'readiness-reconciliation.json',payload)
    assert r.public_projection(output_root=tmp_path)==payload
    payload['records']=['tamper'];r.io._write(tmp_path/'readiness-reconciliation.json',payload)
    with pytest.raises(r.io.FusionError,match='CHANGED'):r.public_projection(output_root=tmp_path)
