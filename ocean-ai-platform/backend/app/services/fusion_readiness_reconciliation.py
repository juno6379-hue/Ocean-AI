"""Metadata-only reconciliation of separate modern and legacy source scopes.

An exact native station literal is an entity key, not proof of physical sensor
identity. Metadata duration, prepared packets, training and approval are separate.
No source observations, TEST arrays, model fitting, DB or registry writes occur.
"""
from __future__ import annotations

from collections import Counter,defaultdict
from datetime import datetime,timezone
from pathlib import Path
import re

from app.services import all_observation_data as catalog_data
from app.services import fusion_dataset as io

ROOT=io.ROOT
LEGACY_ROOT=Path('D:/AI_Observation/outputs/long-term-forecast-20261209')
VERSION='fusion-readiness-reconciliation-1'
HEIGHT=re.compile(r'^TIDE_LEVEL_(?:OTT|VEGA|VEGA_2|MIROS|LASER|LASER_1|WLS|WLS_2)$')


def _years(channel):
    return sorted({int(m[:4])for m in channel.get('months',[])})


def _extent(channels):
    first=[c['first']for c in channels if c.get('first')];last=[c['last']for c in channels if c.get('last')]
    return dict(first=min(first)if first else None,last=max(last)if last else None,
                held_calendar_years=sorted({y for c in channels for y in _years(c)}),
                source_groups=sorted({c['source']for c in channels}))


def _period_candidate(channel):
    months=set(channel.get('months',[]));train={m for m in months if'2023-01'<=m<'2025-01'}
    val={f'2025-{m:02}'for m in range(1,13)};test={f'2026-{m:02}'for m in range(1,7)}
    return len(train)>=12 and val<=months and test<=months


def reconcile(catalog,legacy,recovered,*,prepared_profiles=()):
    if legacy.get('complete')is not True or len(legacy.get('stations',[]))!=legacy.get('station_count'):
        raise io.FusionError('LEGACY_ENTITY_UNIVERSE_INCOMPLETE')
    codes=[s['station_code']for s in legacy['stations']]
    if len(codes)!=len(set(codes)):raise io.FusionError('LEGACY_ENTITY_UNIVERSE_DUPLICATE')
    channels=defaultdict(list)
    for c in catalog['channels']:channels[c['station']].append(c)
    rows=[]
    for old in sorted(legacy['stations'],key=lambda s:s['station_code']):
        code=old['station_code'];modern=channels[code]
        numeric_height=[c for c in modern if HEIGHT.fullmatch(c['item'])and c.get('numeric_rows',0)>0]
        pressure=[c for c in modern if c['item']=='TIDE_PRES']
        restored=recovered.get(code)
        if restored:
            category='LEGACY_TARGET_ONLY_RECOVERED_10Y';actions=['RUN_SEPARATE_ONE_NODE_TARGET_ONLY_STUDY_AFTER_ITS_OWN_FROZEN_SELECTION_AND_TEST_GATE','KEEP_OLD_MULTIVARIATE_STATUS_UNCHANGED']
        elif old['readiness_status']=='READY':
            category='LEGACY_MULTIVARIATE_READY_FROZEN_10Y';actions=['CONTINUE_EXISTING_FROZEN_LONG_TERM_CAMPAIGN','DO_NOT_MERGE_NEW_POPULATIONS_WITH_OLD_COMPARISON']
        elif numeric_height and old.get('channel_profiles'):
            category='MODERN_SOURCE_PRESENT_BUT_LONG_DURATION_UNPROVEN';actions=['REVIEW_LEGACY_TARGET_COVERAGE_AND_SENSOR_CODE_BRIDGE','MODERN_SHORT_TRACK_IS_SEPARATE_FROM_TEN_YEAR_REQUIREMENT']
        elif numeric_height:
            category='TIDE_NUMERIC_PRESENT_BRIDGE_PENDING';actions=['VERIFY_EXACT_NATIVE_TIDE_CODE_UNIT_CLOCK_DATUM_SENSOR_BRIDGE','PREPARE_MODERN_SHORT_TRACK_IF_COMMON_HOUR_MASK_PASSES','ACQUIRE_OR_VERIFY_TEN_YEAR_ARCHIVE_SEPARATELY']
        elif modern:
            category='ONLY_OTHER_ITEMS_PRESENT';actions=['USE_SUPPORTED_OTHER_TARGETS_IN_THEIR_OWN_TYPED_STUDY','DO_NOT_INFER_TIDE_HEIGHT_FROM_STATION_PREFIX_OR_TIDE_PRESSURE']
        else:
            category='NO_RECONCILED_MODERN_SOURCE';actions=['FIND_ADDITIONAL_UNMATERIALIZED_SOURCES_OR_MAP_EXACT_CODES_WITH_EVIDENCE','ABSENCE_APPLIES_ONLY_TO_THIS_RECONCILED_CATALOG']
        source_details=[]
        for source in sorted({c['source']for c in modern}):
            selected=[c for c in modern if c['source']==source]
            source_details.append(dict(source=source,channels=len(selected),items=sorted({c['item']for c in selected}),
                numeric_rows=sum(c.get('numeric_rows',0)for c in selected),metadata_short_period_candidates=sum(_period_candidate(c)for c in selected),**_extent(selected)))
        rows.append(dict(station_code=code,classification=category,old_status=old['readiness_status'],
            old_source_family=old['source_family'],old_reason_codes=list(old.get('reason_codes',[])),
            old_target=old.get('item_code'),old_effective_fit_months=old.get('effective_training_months'),
            old_source_qualified_train_hours=old.get('train_qualified_hours'),
            exact_modern_channels=len(modern),modern_tide_height_numeric_channels=len(numeric_height),
            pressure_based_tide_code_is_not_height=bool(pressure),source_details=source_details,
            held_extent=_extent(modern),metadata_short_period_candidates=sum(_period_candidate(c)for c in modern),
            metadata_period_is_not_qualified_training=True,physical_identity_or_alias_approved=False,
            original_multivariate_gate_cleared=False,source_absence_scope='RECONCILED_CATALOG_ONLY_NOT_GLOBAL_SOURCE_ABSENCE',
            recovered_target_only=restored,required_actions=actions))
    old_counts=Counter(s['readiness_status']for s in legacy['stations'])
    crossing=defaultdict(Counter)
    for row in rows:crossing[(row['old_reason_codes']or['READY'])[0]][row['classification']]+=1
    return dict(schema_version=VERSION,station_entity_count=len(rows),modern_channel_count=len(catalog['channels']),
        modern_exact_native_items=catalog['summary']['items'],inventory_sha256=catalog['inventory_sha256'],
        legacy_old_status_counts=dict(old_counts),legacy_old_primary_reason_counts=dict(Counter((s.get('reason_codes')or['READY'])[0]for s in legacy['stations'])),classification_counts=dict(Counter(r['classification']for r in rows)),old_reason_to_new_classification={k:dict(v)for k,v in crossing.items()},
        records=rows,prepared_modern_profiles=list(prepared_profiles),recovered_legacy_target_only_count=len(recovered),
        native_code_equality_is_not_physical_identity=True,source_absence_scope='MANIFEST_RECONCILED_PARQUET_CATALOG_ONLY',
        all_long_term_blockers_removed=False,original_gate_statuses_modified=False,module_model_fits_performed=0,
        operational_or_source_approval_writes=0)


def _unit_reference(choice):
    prefix=choice['station'].split('_')[0]+'.sql'
    return sorted({e['unit_literal']for e in choice.get('unit_evidence',[])if e.get('sql')==prefix and e.get('unit_literal')})


def candidate_plan(catalog,*,maximum_nodes=12):
    if type(maximum_nodes)is not int or not 3<=maximum_nodes<=12:raise io.FusionError('METADATA_PLAN_NODE_CAP_INVALID')
    index={(c['source'],c['station'],c['item'],io.digest(c['grain'])):c for c in catalog['channels']}
    grouped=defaultdict(list);excluded=[]
    for choice in catalog['channels']:
        scalar=choice.get('scalar_forecast_eligible')is True
        direction=choice.get('representation')=='CIRCULAR_DEGREES'
        if not(scalar or direction):continue
        if not _period_candidate(choice):
            excluded.append(dict(choice_id=choice['choice_id'],reason='METADATA_FIXED_PERIOD_INSUFFICIENT'));continue
        units=_unit_reference(choice)
        if not units:
            excluded.append(dict(choice_id=choice['choice_id'],reason='EXACT_FAMILY_SQL_UNIT_REFERENCE_NOT_AVAILABLE'));continue
        if len(units)!=1 or direction and units!=['deg']:
            excluded.append(dict(choice_id=choice['choice_id'],reason='UNIT_OR_DIRECTION_REFERENCE_AMBIGUOUS'));continue
        covariance=[]
        for item in ('AIR_PRES','WIND_SPEED','WIND_DIRECT'):
            c=index.get((choice['source'],choice['station'],item,io.digest(choice['grain'])))
            if c and item!=choice['item']and _period_candidate(c)and _unit_reference(c):
                covariance.append(dict(item=item,choice_id=c['choice_id'],unit_reference=_unit_reference(c),representation=c['representation']))
        key=io.digest(dict(source=choice['source'],item=choice['item'],grain=choice['grain'],unit_reference=units,clock_basis=choice['clock_basis'],covariance=[{k:v for k,v in c.items()if k!='choice_id'}for c in covariance]))
        grouped[key].append(dict(choice_id=choice['choice_id'],station=choice['station'],source=choice['source'],item=choice['item'],grain=choice['grain'],unit_reference=units,clock_basis=choice['clock_basis'],covariates=covariance))
    plans=[]
    for key,nodes in sorted(grouped.items()):
        nodes.sort(key=lambda n:n['station'])
        for start in range(0,len(nodes),maximum_nodes):
            selected=nodes[start:start+maximum_nodes]
            status='METADATA_CANDIDATE_REQUIRES_ACTUAL_HOUR_MASK_VALIDATION'if len(selected)>=3 else'BLOCKED_FEWER_THAN_THREE_EXACT_NODES'
            if not selected[0]['covariates']and len(selected)>=3:status='UNIVARIATE_ONLY_METADATA_CANDIDATE'
            plans.append(dict(plan_id='fusion-plan-'+io.digest(dict(group=key,nodes=[n['choice_id']for n in selected]))[:24],status=status,nodes=selected,
                source=selected[0]['source'],target_item=selected[0]['item'],grain=selected[0]['grain'],unit_reference=selected[0]['unit_reference'],
                no_source_depth_unit_or_native_code_merge=True,physical_unit_or_clock_approval=False,
                actual_packet_prepared=False,model_trained=False,graph_coordinates_and_geometry_require_separate_validation=True))
    return dict(schema_version='fusion-broad-metadata-candidate-plan-1',inventory_sha256=catalog['inventory_sha256'],
        metadata_only=True,not_a_preparation_or_training_result=True,maximum_nodes_per_group=maximum_nodes,
        plans=plans,excluded=excluded,plan_status_counts=dict(Counter(p['status']for p in plans)),
        source_observations_or_test_arrays_opened=0,model_fits=0)


def build(*, output_root=ROOT,inventory_root=None,legacy_root=LEGACY_ROOT):
    output=Path(output_root);legacy_root=Path(legacy_root);catalog=catalog_data.public_catalog(inventory_root)
    legacy_path=io._safe(legacy_root/'all-station-readiness.json',legacy_root);legacy=io._read(legacy_path)
    recovery_path=output/'legacy-recovery/recovery-receipt.json';recovery=io._read(recovery_path);restored={}
    for row in recovery['rows']:
        if row['status']!='READY_TRAIN_VALIDATION':continue
        path=io._safe(output/'legacy-recovery'/row['dataset_id']/'manifest.json',output)
        if io.sha(path)!=row['manifest_sha256']:raise io.FusionError('RECOVERED_MANIFEST_SHA_CHANGED')
        m=io._read(path)
        if m['station']!=row['station']or m['status']!='READY_TRAIN_VALIDATION'or m['effective_target_fit_months']<120 or m['test_values_decoded']is not False:
            raise io.FusionError('RECOVERED_TARGET_ONLY_SCOPE_CHANGED')
        first,last=map(datetime.fromisoformat,(m['actual_fit_target_first'],m['actual_fit_target_last']))
        if first.tzinfo is not None or last.tzinfo is not None or (last.year,last.month,last.day)<(first.year+10,first.month,first.day):
            raise io.FusionError('RECOVERED_ACTUAL_TRAIN_SPAN_BELOW_TEN_YEARS')
        restored[row['station']]=dict(dataset_id=row['dataset_id'],manifest_sha256=row['manifest_sha256'],item=m['item'],
            qualified_source_train_months=m['qualified_source_train_months'],effective_target_fit_months=m['effective_target_fit_months'],
            actual_fit_target_first=m['actual_fit_target_first'],actual_fit_target_last=m['actual_fit_target_last'],
            splits={s:r['rows']for s,r in m['splits'].items()},test_materialized=False,model_trained=False,
            scope='SEPARATE_ONE_NODE_TARGET_ONLY_NOT_OLD_MULTIVARIATE_POPULATION')
    prepared_path=output/'actual-preparation.json';prepared=io._read(prepared_path)
    profiles=[]
    for row in prepared['profiles']:
        if row['status']!='READY_TRAIN_VALIDATION':continue
        path=io._safe(output/row['dataset_id']/'manifest.json',output)
        if io.sha(path)!=row['manifest_sha256']:raise io.FusionError('PREPARED_MODERN_MANIFEST_CHANGED')
        profiles.append(row)
    result=reconcile(catalog,legacy,restored,prepared_profiles=profiles)
    result.update(created_at_utc=datetime.now(timezone.utc).isoformat(),legacy_readiness_sha256=io.sha(legacy_path),
        recovered_receipt_sha256=io.sha(recovery_path),producer_source_sha256=io.sha(__file__))
    result['reconciliation_sha256']=io.digest(result)
    io._write(output/'readiness-reconciliation.json',result)
    plans=candidate_plan(catalog);plans['plan_sha256']=io.digest(plans);io._write(output/'broad-metadata-candidate-plan.json',plans)
    return result,plans


def public_projection(*, output_root=ROOT):
    path=io._safe(Path(output_root)/'readiness-reconciliation.json',output_root)
    if not path.is_file():raise io.FusionError('READINESS_RECONCILIATION_NOT_PREPARED',503)
    result=io._read(path)
    if result.get('reconciliation_sha256')!=io.digest({k:v for k,v in result.items()if k!='reconciliation_sha256'}):
        raise io.FusionError('READINESS_RECONCILIATION_CHANGED')
    return result


if __name__=='__main__':
    import json
    result,plans=build()
    print(json.dumps(dict(station_entities=result['station_entity_count'],classifications=result['classification_counts'],
                          metadata_plan_status=plans['plan_status_counts'],model_fits=0)))
