"""Readiness and held-out evaluation for parameterized long-term forecast grids.

This module never reads source files, fits a model, writes a plan, or changes a
TEST population. Dates may remain unresolved in a draft; selection then refuses
to freeze. Source-derived coverage and exact lineage are separate prerequisites.
"""
from collections import defaultdict
from datetime import datetime, timedelta
import hashlib
import json
import math
import re

import numpy as np


VERSION = "long-term-forecast-evaluation-1"
FAMILIES = {"Persistence", "SeasonalNaive", "Harmonic", "Ridge", "HistGradientBoosting", "XGBoost", "LightGBM", "LSTM", "GRU", "TCN", "PatchTST", "iTransformer"}
NEURAL = {"LSTM", "GRU", "TCN", "PatchTST", "iTransformer"}
DATES = ("train_start", "train_end", "validation_start", "validation_end", "test_start", "test_end", "target_support_end")
DEFAULTS = dict(schema_version=VERSION+"-protocol", **{k:None for k in DATES},
    station_codes=[], experiment_specs=[], horizon_hours=[168,336,720], seeds=[20261209],
    origin_stride_hours=24, minimum_train_years=10, minimum_validation_years=1, minimum_test_years=1,
    minimum_qualified_train_months=120, minimum_effective_fit_months=120, minimum_month_hour_coverage=.8,
    maximum_train_gap_hours=None, minimum_unique_observations_per_hour=30, source_hourly_sampling_policies={},
    min_validation_origins=30, min_test_origins=30, min_neural_epochs=15, max_neural_epochs=300,
    test_eligibility_mode="HORIZON_SPECIFIC", training_eligibility_mode="ALL_HORIZONS_INTERSECTION",
    full_grid_mask_lookback_hours=168, feature_items=[], selection_metric="mae",
    test_novelty="RETROSPECTIVE_REVALIDATION", exposure_audit_sha256=None,
    require_full_target_tail=True, reference_experiment_keys={},
    bootstrap_block_days=30, bootstrap_replicates=500, bootstrap_seed=20261209,
    minimum_bootstrap_blocks=4, minimum_block_coverage=.8, confidence_level=.95)
_SHA = re.compile(r"^[0-9a-f]{64}$")
_CODE = re.compile(r"^[A-Z][A-Z0-9_]{1,31}$")
_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:+|=-]{0,255}$")
METRICS=("mae","rmse","bias","r2","skill_vs_persistence","skill_vs_seasonal","skill_vs_harmonic")


class LongTermEvaluationError(ValueError): pass


def _safe(v):
    if isinstance(v,np.ndarray):return v.tolist()
    if isinstance(v,np.generic):return v.item()
    if isinstance(v,dict):return {str(k):_safe(x) for k,x in v.items()}
    if isinstance(v,(tuple,list)):return [_safe(x) for x in v]
    return v


def digest(value):
    try:return hashlib.sha256(json.dumps(_safe(value),sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode('utf-8')).hexdigest()
    except (ValueError,TypeError) as exc:raise LongTermEvaluationError('NON_CANONICAL_CONTENT') from exc


def _int(v,low,high,name):
    if type(v) is not int or not low<=v<=high:raise LongTermEvaluationError('INVALID_'+name.upper())
    return v


def _clock(value):
    if not isinstance(value,str):raise LongTermEvaluationError('EXPLICIT_NATIVE_CLOCK_REQUIRED')
    try:at=datetime.fromisoformat(value)
    except ValueError as exc:raise LongTermEvaluationError('INVALID_NATIVE_CLOCK') from exc
    if at.tzinfo is not None:raise LongTermEvaluationError('UNVERIFIED_CLOCK_OFFSET_FORBIDDEN')
    return at


def _anniversary(at,years):
    # Declare the end-of-February anniversary convention for leap-day starts.
    try:return at.replace(year=at.year+years)
    except ValueError:return at.replace(year=at.year+years,day=28)


def _months(start,end):
    at=start.replace(day=1,hour=0,minute=0,second=0,microsecond=0)
    while at<end:
        following=at.replace(year=at.year+1,month=1) if at.month==12 else at.replace(month=at.month+1)
        yield at.strftime('%Y-%m'),max(start,at),min(end,following)
        at=following


def experiment_spec_sha256(spec):
    fields=('experiment_key','family','mode','features','lookback_hours','target_mode','parameters')
    try:return digest({k:spec[k] for k in fields})
    except KeyError as exc:raise LongTermEvaluationError('EXPERIMENT_SPECIFICATION_INCOMPLETE') from exc


def build_protocol(**overrides):
    if set(overrides)-set(DEFAULTS):raise LongTermEvaluationError('UNKNOWN_PROTOCOL_OPTION')
    return _protocol({**_safe(DEFAULTS),**_safe(overrides)})


def _sampling_policy(policy, station, p):
    """Validate a source-specific engineering rule without relaxing other sources."""
    if (not isinstance(policy,dict) or not _SHA.fullmatch(str(policy.get('evidence_sha256','')))
            or policy.get('evidence_scope')!='TRAIN_CLOCKS_ONLY'
            or policy.get('basis')!='EMPIRICAL_ANNUAL_MODAL_NATIVE_GAP'
            or policy.get('official_qc_threshold') is not False
            or policy.get('physical_sensor_validity_confirmed') is not False):
        raise LongTermEvaluationError('SOURCE_SAMPLING_TRAIN_EVIDENCE_REQUIRED')
    fraction=policy.get('fraction_of_expected_native_samples')
    if (isinstance(fraction,bool) or not isinstance(fraction,(int,float))
            or not math.isfinite(fraction) or not 0<fraction<=1):
        raise LongTermEvaluationError('SOURCE_SAMPLING_FRACTION_INVALID')
    periods=policy.get('periods')
    if not isinstance(periods,list) or not 1<=len(periods)<=100:
        raise LongTermEvaluationError('SOURCE_SAMPLING_PERIODS_REQUIRED')
    seen=set();previous=None
    for period in periods:
        if not isinstance(period,dict) or not isinstance(period.get('policy_id'),str) or not _KEY.fullmatch(period['policy_id']) or period['policy_id'] in seen:
            raise LongTermEvaluationError('SOURCE_SAMPLING_PERIOD_ID_INVALID')
        seen.add(period['policy_id']);start,end=_clock(period.get('start')),_clock(period.get('end'))
        if not start<end or any(v.minute or v.second or v.microsecond for v in (start,end)) or (previous is not None and start<previous):
            raise LongTermEvaluationError('SOURCE_SAMPLING_PERIODS_OVERLAP_OR_UNALIGNED')
        if p['train_start'] is not None and p['train_end'] is not None and not _clock(p['train_start'])<=start<end<=_clock(p['train_end']):
            raise LongTermEvaluationError('SOURCE_SAMPLING_EVIDENCE_OUTSIDE_TRAIN')
        cadence=period.get('cadence_seconds');minimum=period.get('minimum_unique_finite_clocks')
        if (isinstance(cadence,bool) or not isinstance(cadence,(int,float)) or not math.isfinite(cadence)
                or not 0<cadence<=3600 or type(minimum) is not int or minimum!=math.ceil(3600/cadence*fraction)):
            raise LongTermEvaluationError('SOURCE_SAMPLING_NATIVE_MINIMUM_MISMATCH')
        previous=end
    if policy.get('validation_test_policy_id')!=periods[-1]['policy_id']:
        raise LongTermEvaluationError('LAST_TRAIN_SAMPLING_POLICY_MUST_CARRY_FORWARD')
    if p['train_end'] is not None and _clock(periods[-1]['end'])!=_clock(p['train_end']):
        raise LongTermEvaluationError('LAST_TRAIN_SAMPLING_POLICY_MUST_REACH_TRAIN_END')
    return policy


def _protocol(protocol,require_resolved=False):
    if not isinstance(protocol,dict) or set(protocol)-set(DEFAULTS):raise LongTermEvaluationError('INVALID_PROTOCOL')
    p={**_safe(DEFAULTS),**_safe(protocol)}
    if p['schema_version']!=DEFAULTS['schema_version']:raise LongTermEvaluationError('PROTOCOL_VERSION_MISMATCH')
    for name,lo,hi in [('minimum_train_years',10,100),('minimum_validation_years',1,20),('minimum_test_years',1,20),
            ('minimum_qualified_train_months',120,1200),('minimum_effective_fit_months',120,1200),
            ('origin_stride_hours',1,168),('minimum_unique_observations_per_hour',1,3600),
            ('min_validation_origins',2,100000),('min_test_origins',2,100000),
            ('min_neural_epochs',1,300),('max_neural_epochs',1,300),('full_grid_mask_lookback_hours',1,8760),
            ('bootstrap_block_days',1,365),('bootstrap_replicates',100,2000),('bootstrap_seed',0,2**31-1),('minimum_bootstrap_blocks',2,100)]:_int(p[name],lo,hi,name)
    for name in ['minimum_month_hour_coverage','minimum_block_coverage','confidence_level']:
        if isinstance(p[name],bool) or not isinstance(p[name],(int,float)) or not math.isfinite(p[name]) or not 0<p[name]<=1:raise LongTermEvaluationError('INVALID_'+name.upper())
    if p['maximum_train_gap_hours'] is not None:
        _int(p['maximum_train_gap_hours'],1,87600,'maximum_train_gap_hours')
    if p['min_neural_epochs']>p['max_neural_epochs']:raise LongTermEvaluationError('EPOCH_BOUNDS_INVALID')
    if p['selection_metric'] not in ('mae','rmse'):raise LongTermEvaluationError('SELECTION_METRIC_INVALID')
    if p['test_eligibility_mode'] not in ('HORIZON_SPECIFIC','ALL_HORIZONS_INTERSECTION') or p['training_eligibility_mode']!='ALL_HORIZONS_INTERSECTION':raise LongTermEvaluationError('ELIGIBILITY_POLICY_INVALID')
    if p['test_novelty'] not in ('RETROSPECTIVE_REVALIDATION','NO_RECORDED_EXPOSURE_IN_AUDITED_OUTPUTS'):raise LongTermEvaluationError('UNSUPPORTED_FRESHNESS_CLAIM')
    if p['test_novelty']!='RETROSPECTIVE_REVALIDATION' and not _SHA.fullmatch(str(p['exposure_audit_sha256'])):raise LongTermEvaluationError('BOUNDED_EXPOSURE_AUDIT_REQUIRED')
    if type(p['require_full_target_tail']) is not bool:raise LongTermEvaluationError('TARGET_TAIL_POLICY_REQUIRED')
    if not isinstance(p['horizon_hours'],list) or not p['horizon_hours'] or p['horizon_hours']!=sorted(set(p['horizon_hours'])):raise LongTermEvaluationError('HORIZONS_NOT_FROZEN')
    for h in p['horizon_hours']:_int(h,1,720,'horizon_hours')
    if not isinstance(p['seeds'],list) or not p['seeds'] or len(set(p['seeds']))!=len(p['seeds']):raise LongTermEvaluationError('PREDECLARED_SEEDS_REQUIRED')
    for seed in p['seeds']:_int(seed,0,2**31-1,'seed')
    if not isinstance(p['station_codes'],list) or len(set(p['station_codes']))!=len(p['station_codes']) or any(not isinstance(s,str) or not _CODE.fullmatch(s) for s in p['station_codes']):raise LongTermEvaluationError('NATIVE_STATION_SET_INVALID')
    sampling=p['source_hourly_sampling_policies']
    if (not isinstance(sampling,dict) or any(not isinstance(s,str) or not _CODE.fullmatch(s) for s in sampling)
            or (p['station_codes'] and set(sampling)-set(p['station_codes']))):
        raise LongTermEvaluationError('SOURCE_SAMPLING_STATION_SCOPE_INVALID')
    for station,policy in sampling.items():_sampling_policy(policy,station,p)
    if not isinstance(p['feature_items'],list) or len(set(p['feature_items']))!=len(p['feature_items']):raise LongTermEvaluationError('FEATURE_UNION_INVALID')
    specs=p['experiment_specs'];seen=set()
    if not isinstance(specs,list) or len(specs)>10000:raise LongTermEvaluationError('EXPERIMENT_GRID_BOUND_EXCEEDED')
    for spec in specs:
        if (not isinstance(spec,dict) or not isinstance(spec.get('experiment_key'),str) or not _KEY.fullmatch(spec['experiment_key'])
                or spec.get('family') not in FAMILIES or spec.get('mode') not in ('LOCAL','POOLED')
                or spec.get('features') not in ('UNIVARIATE','MULTIVARIATE') or spec.get('target_mode') not in ('DIRECT','HARMONIC_RESIDUAL')
                or not isinstance(spec.get('parameters'),dict)):raise LongTermEvaluationError('INVALID_EXPERIMENT_SPECIFICATION')
        _int(spec.get('lookback_hours'),1,p['full_grid_mask_lookback_hours'],'lookback_hours')
        if spec['experiment_key'] in seen:raise LongTermEvaluationError('EXPERIMENT_KEY_REUSED')
        seen.add(spec['experiment_key'])
        if spec.get('status','AVAILABLE') not in ('AVAILABLE','BLOCKED','NOT_IMPLEMENTED'):raise LongTermEvaluationError('EXPERIMENT_STATUS_INVALID')
        if spec.get('status','AVAILABLE')!='AVAILABLE' and not spec.get('reason'):raise LongTermEvaluationError('BLOCKED_EXPERIMENT_REASON_REQUIRED')
        experiment_spec_sha256(spec)
    if any(s['features']=='MULTIVARIATE' for s in specs) and not p['feature_items']:raise LongTermEvaluationError('MULTIVARIATE_SOURCE_FEATURE_CONTRACT_UNRESOLVED')
    if not isinstance(p['reference_experiment_keys'],dict) or set(p['reference_experiment_keys'])-{'persistence','seasonal','harmonic'}:raise LongTermEvaluationError('REFERENCE_REGISTRY_INVALID')
    for key in p['reference_experiment_keys'].values():
        if key is not None and key not in seen:raise LongTermEvaluationError('REFERENCE_EXPERIMENT_NOT_IN_GRID')
    unresolved=any(p[k] is None for k in DATES) or not p['station_codes'] or not specs
    if require_resolved and unresolved:raise LongTermEvaluationError('DRAFT_PROTOCOL_DATES_STATIONS_OR_GRID_UNRESOLVED')
    if not unresolved:
        d={k:_clock(p[k]) for k in DATES}
        if not d['train_start']<d['train_end']<=d['validation_start']<d['validation_end']<=d['test_start']<d['test_end']<=d['target_support_end']:raise LongTermEvaluationError('CHRONOLOGICAL_PARTITIONS_INVALID')
        for stem,years in [('train',p['minimum_train_years']),('validation',p['minimum_validation_years']),('test',p['minimum_test_years'])]:
            if d[stem+'_end']<_anniversary(d[stem+'_start'],years):raise LongTermEvaluationError(stem.upper()+'_CALENDAR_DURATION_TOO_SHORT')
        if p['require_full_target_tail'] and d['target_support_end']<d['test_end']+timedelta(hours=max(p['horizon_hours'])):raise LongTermEvaluationError('LONGEST_HORIZON_TARGET_TAIL_NOT_PROVEN')
    active={s['experiment_key']:s for s in specs if s.get('status','AVAILABLE')=='AVAILABLE'}
    for reference,key in p['reference_experiment_keys'].items():
        if key is not None and key not in active:raise LongTermEvaluationError('REFERENCE_NOT_ACTUALLY_AVAILABLE')
    if require_resolved and not p['reference_experiment_keys'].get('persistence'):
        raise LongTermEvaluationError('EXPLICIT_PERSISTENCE_REFERENCE_REQUIRED')
    digest(p)
    return p


def validate_training_readiness(readiness,protocol, *, station_code=None):
    """Distinguish calendar span, actual hourly coverage, and actual fit coverage."""
    p=_protocol(protocol);reasons=[];summary={}
    if any(p[k] is None for k in DATES):return dict(ready=False,reasons=['DRAFT_DATES_UNRESOLVED'],summary=summary)
    r=readiness if isinstance(readiness,dict) else {}
    station=station_code if station_code is not None else r.get('station_code')
    if station_code is not None and r.get('station_code',station_code)!=station_code:
        reasons.append('TRAIN_READINESS_STATION_MISMATCH')
    if station is not None and p['station_codes'] and station not in p['station_codes']:
        reasons.append('TRAIN_READINESS_STATION_UNDECLARED')
    policies=p['source_hourly_sampling_policies'];policy=policies.get(station)
    if policies and station is None:reasons.append('SOURCE_SAMPLING_STATION_REQUIRED')
    if policy is not None and r.get('hourly_sampling_policy_sha256')!=digest(policy):
        reasons.append('FROZEN_SOURCE_SAMPLING_POLICY_MISMATCH')
    if r.get('source_type')!='OBSERVATION_EXPORT_SQL_MIN' or r.get('actual_observations') is not True:reasons.append('ACTUAL_OBSERVATION_SOURCE_LINEAGE_UNPROVEN')
    if not isinstance(r.get('source_sha256s'),list) or not r['source_sha256s'] or any(not _SHA.fullmatch(str(s)) for s in r['source_sha256s']):reasons.append('SOURCE_FILE_HASHES_REQUIRED')
    if not _SHA.fullmatch(str(r.get('schema_mapping_sha256',''))):reasons.append('SOURCE_SCHEMA_MAPPING_REQUIRED')
    start,end=_clock(p['train_start']),_clock(p['train_end'])
    if r.get('train_start')!=p['train_start'] or r.get('train_end')!=p['train_end']:reasons.append('TRAIN_READINESS_SCOPE_MISMATCH')
    month_bounds={m:(a,b) for m,a,b in _months(start,end)}
    expected={m:(b-a).total_seconds()/3600 for m,(a,b) in month_bounds.items()}
    rows=r.get('monthly_coverage',[]);monthly={}
    if not isinstance(rows,list):rows=[]
    for row in rows:
        if not isinstance(row,dict) or row.get('month') not in expected or row['month'] in monthly:
            reasons.append('TRAIN_MONTH_TABLE_INVALID');continue
        month=row['month'];hours=row.get('qualified_hour_bins');raw=row.get('finite_unique_observations')
        if type(hours) is not int or type(raw) is not int or hours<0 or hours>expected[month] or raw<0:
            reasons.append('FINITE_OBSERVATION_COVERAGE_NOT_PROVEN');continue
        if policy is None:
            if raw<hours*p['minimum_unique_observations_per_hour']:
                reasons.append('FINITE_OBSERVATION_COVERAGE_NOT_PROVEN');continue
        else:
            buckets=row.get('sampling_policy_counts');byid={v['policy_id']:v for v in policy['periods']}
            ids=set();bucket_hours=0;bucket_raw=0;required=0;invalid=False
            month_start,month_end=month_bounds[month]
            if not isinstance(buckets,list):invalid=True;buckets=[]
            for bucket in buckets:
                if (not isinstance(bucket,dict) or bucket.get('policy_id') not in byid or bucket['policy_id'] in ids):
                    invalid=True;continue
                ids.add(bucket['policy_id']);period=byid[bucket['policy_id']]
                first,last=max(month_start,_clock(period['start'])),min(month_end,_clock(period['end']))
                possible=max(0,int((last-first).total_seconds()/3600))
                n,count=bucket.get('qualified_hour_bins'),bucket.get('finite_unique_observations')
                if (possible==0 or type(n) is not int or not 0<=n<=possible or type(count) is not int
                        or count<n*period['minimum_unique_finite_clocks']):
                    invalid=True;continue
                bucket_hours+=n;bucket_raw+=count;required+=n*period['minimum_unique_finite_clocks']
            if (invalid or bucket_hours!=hours or bucket_raw!=raw or type(row.get('required_minimum_observations')) is not int
                    or row['required_minimum_observations']!=required):
                reasons.append('SOURCE_POLICY_HOURLY_MINIMUM_COUNTS_NOT_PROVEN');continue
        monthly[month]=hours/expected[month]
    qualified=[m for m,v in monthly.items() if v>=p['minimum_month_hour_coverage']]
    if len(qualified)<p['minimum_qualified_train_months']:reasons.append('FEWER_THAN_120_QUALIFIED_ACTUAL_TRAIN_MONTHS')
    effective=r.get('effective_fit_months',[])
    if not isinstance(effective,list) or len(set(effective))!=len(effective) or any(m not in expected for m in effective):reasons.append('EFFECTIVE_FIT_MONTHS_INVALID');effective=[]
    if len(effective)<p['minimum_effective_fit_months']:reasons.append('FEWER_THAN_120_MONTHS_ACTUALLY_USED_FOR_FIT')
    try:
        first,last=_clock(r.get('fit_target_first_time')),_clock(r.get('fit_target_last_time'))
        if not start<=first<=last<end or last<_anniversary(first,p['minimum_train_years']):reasons.append('ACTUAL_TRAIN_TARGET_SPAN_LESS_THAN_TEN_YEARS')
        summary.update(fit_target_first_time=r.get('fit_target_first_time'),fit_target_last_time=r.get('fit_target_last_time'))
    except LongTermEvaluationError:reasons.append('ACTUAL_TRAIN_TARGET_SPAN_UNPROVEN')
    gap=r.get('longest_gap_hours')
    if isinstance(gap,bool) or not isinstance(gap,(int,float)) or not math.isfinite(gap) or gap<0:reasons.append('TRAIN_GAP_AUDIT_REQUIRED')
    elif p['maximum_train_gap_hours'] is not None and gap>p['maximum_train_gap_hours']:reasons.append('PREDECLARED_OPTIONAL_MAXIMUM_GAP_EXCEEDED')
    summary.update(calendar_start=p['train_start'],calendar_end=p['train_end'],qualified_actual_train_months=len(qualified),effective_fit_months=len(effective),
                   month_coverage_threshold=p['minimum_month_hour_coverage'],longest_gap_hours=gap,global_gap_gate=p['maximum_train_gap_hours'],continuously_complete_observations_claimed=False,
                   hourly_sampling_policy_sha256=digest(policy) if policy is not None else None,
                   default_unique_clocks_per_hour=p['minimum_unique_observations_per_hour'],
                   sampling_threshold_basis='SOURCE_SPECIFIC_TRAIN_FROZEN_EMPIRICAL_ENGINEERING_RULE' if policy is not None else 'PREDECLARED_GLOBAL_DEFAULT',
                   physical_sensor_validity_confirmed=False)
    return dict(ready=not reasons,reasons=sorted(set(reasons)),summary=summary,readiness_sha256=digest(r))


def _metric(actual,prediction,references):
    actual=np.asarray(actual,float);prediction=np.asarray(prediction,float);error=prediction-actual
    rmse=float(np.sqrt(np.mean(error**2)));variance=float(np.sum((actual-actual.mean())**2))
    result=dict(mae=float(np.mean(np.abs(error))),rmse=rmse,bias=float(np.mean(error)),r2=1-float(np.sum(error**2))/variance if variance>0 else None,count=len(actual))
    for name in ['persistence','seasonal','harmonic']:
        reference=references.get(name)
        denominator=float(np.sqrt(np.mean((np.asarray(reference)-actual)**2))) if reference is not None else 0
        result['skill_vs_'+name]=1-rmse/denominator if reference is not None and denominator>0 else None
    if any(v is not None and not math.isfinite(v) for v in result.values()):raise LongTermEvaluationError('NONFINITE_EVALUATION_METRIC')
    return result


def _active(p):return {s['experiment_key']:s for s in p['experiment_specs'] if s.get('status','AVAILABLE')=='AVAILABLE'}


def _packet(packet,p,split):
    if not isinstance(packet,dict) or packet.get('split')!=split:raise LongTermEvaluationError('WRONG_EVALUATION_PHASE')
    station=packet.get('station_code');seed=packet.get('seed');h=packet.get('horizon_hours')
    if station not in p['station_codes'] or type(seed) is not int or seed not in p['seeds'] or h not in p['horizon_hours']:raise LongTermEvaluationError('UNDECLARED_STATION_SEED_HORIZON')
    ready=validate_training_readiness(packet.get('training_readiness'),p,station_code=station)
    if not ready['ready']:raise LongTermEvaluationError('TRAINING_NOT_READY:'+','.join(ready['reasons']))
    source=packet.get('source_identity')
    if not isinstance(source,dict) or source.get('station_code')!=station or not source.get('item_code') or source.get('source_type')!='OBSERVATION_EXPORT_SQL_MIN':raise LongTermEvaluationError('EXACT_SOURCE_IDENTITY_REQUIRED')
    mask=packet.get('common_mask')
    if (not isinstance(mask,dict) or mask.get('maximum_lookback_hours')!=p['full_grid_mask_lookback_hours'] or mask.get('feature_items')!=p['feature_items']
            or mask.get('model_independent') is not True or mask.get('no_imputation') is not True or mask.get('declared_before_test') is not True):raise LongTermEvaluationError('FULL_GRID_POPULATION_MASK_NOT_FROZEN')
    rows=packet.get('rows');minimum=p['min_validation_origins'] if split=='VALIDATION' else p['min_test_origins']
    if not isinstance(rows,list) or not minimum<=len(rows)<=100000:raise LongTermEvaluationError('INSUFFICIENT_BOUNDED_COMMON_ORIGINS')
    active=_active(p)
    if not active or len(rows)*len(active)>60000000:raise LongTermEvaluationError('EXPERIMENT_MATRIX_RESOURCE_BOUND')
    origins=[];targets=[];ids=[];actual=[];predictions={key:[] for key in active}
    start,end=(_clock(p['validation_start']),_clock(p['validation_end'])) if split=='VALIDATION' else (_clock(p['test_start']),_clock(p['test_end']))
    for row in rows:
        origin,target=_clock(row.get('origin_time')),_clock(row.get('target_time'))
        if not start<=origin<end or target!=origin+timedelta(hours=h):raise LongTermEvaluationError('EXACT_ORIGIN_TARGET_HORIZON_MISMATCH')
        boundary=_clock(p['validation_end']) if split=='VALIDATION' else _clock(p['target_support_end'])
        if target>=boundary:raise LongTermEvaluationError('TARGET_OUTSIDE_OWN_LABEL_SUPPORT')
        if (origin-start).total_seconds()%(p['origin_stride_hours']*3600):raise LongTermEvaluationError('ORIGIN_STRIDE_CHANGED_AFTER_FREEZE')
        if not isinstance(row.get('pair_id'),str) or not row['pair_id']:raise LongTermEvaluationError('EXACT_PAIR_ID_REQUIRED')
        a=row.get('actual')
        if isinstance(a,bool) or not isinstance(a,(int,float)) or not math.isfinite(a):raise LongTermEvaluationError('ACTUAL_TARGET_NOT_FINITE')
        values=row.get('predictions')
        if not isinstance(values,dict) or set(values)!=set(active):raise LongTermEvaluationError('CANDIDATE_SPECIFIC_POPULATION_OR_MISSING_PREDICTION')
        for key,value in values.items():
            if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value):raise LongTermEvaluationError('CANDIDATE_FORECAST_FAILED_NO_SILENT_PAIR_DROP')
            predictions[key].append(value)
        if row.get('feature_latest_time') is not None and _clock(row['feature_latest_time'])>origin:raise LongTermEvaluationError('FUTURE_FEATURE_INPUT')
        origins.append(origin);targets.append(target);ids.append(row['pair_id']);actual.append(a)
    if len(set(ids))!=len(ids) or any(a>=b for a,b in zip(origins,origins[1:])):raise LongTermEvaluationError('PAIR_ORDER_OR_UNIQUENESS_INVALID')
    axes=digest([dict(pair_id=i,origin_time=o.isoformat(),target_time=t.isoformat(),actual=a) for i,o,t,a in zip(ids,origins,targets,actual)])
    if packet.get('common_membership_sha256')!=axes:raise LongTermEvaluationError('FROZEN_COMMON_MEMBERSHIP_DIGEST_MISMATCH')
    models=packet.get('models')
    if not isinstance(models,dict) or set(models)!=set(active):raise LongTermEvaluationError('MODEL_CHECKPOINT_REGISTRY_MISMATCH')
    for key,spec in active.items():
        info=models[key]
        if (not isinstance(info,dict) or info.get('family')!=spec['family'] or info.get('seed')!=seed
                or info.get('spec_sha256')!=experiment_spec_sha256(spec) or not _SHA.fullmatch(str(info.get('checkpoint_sha256','')))
                or info.get('preprocessing_fit')!='TRAIN_ONLY' or info.get('prediction_basis')!='ORIGINAL_TARGET'):
            raise LongTermEvaluationError('MODEL_SPEC_SEED_CHECKPOINT_OR_ORIGINAL_TARGET_INVALID')
        if _clock(info.get('train_target_max_time'))>=_clock(p['train_end']):raise LongTermEvaluationError('TRAIN_TARGET_REACHES_VALIDATION_OR_TEST')
        expected={station} if spec['mode']=='LOCAL' else set(p['station_codes'])
        if set(info.get('training_station_codes',[]))!=expected:raise LongTermEvaluationError('LOCAL_POOLED_TRAINING_SCOPE_MISMATCH')
        if spec['family'] in NEURAL:
            epochs,best=info.get('actual_epochs'),info.get('best_epoch')
            if (type(epochs) is not int or not p['min_neural_epochs']<=epochs<=p['max_neural_epochs'] or type(best) is not int
                    or not 1<=best<=epochs or info.get('checkpoint_selection')!='VALIDATION_ONLY'):raise LongTermEvaluationError('NEURAL_CHECKPOINT_NOT_VALIDATION_ONLY')
        elif info.get('checkpoint_selection')!='TRAIN_FIT_NO_EPOCH_SELECTION':raise LongTermEvaluationError('NON_NEURAL_EPOCH_SELECTION_CLAIM_INVALID')
        if spec['target_mode']=='HARMONIC_RESIDUAL' and not _SHA.fullmatch(str(info.get('harmonic_dependency_sha256',''))):raise LongTermEvaluationError('RESIDUAL_HARMONIC_DEPENDENCY_NOT_FROZEN')
    return dict(station_code=station,seed=seed,horizon_hours=h,source_identity=_safe(source),models=_safe(models),common_mask=_safe(mask),
        readiness=ready,training_readiness_sha256=ready['readiness_sha256'],axes_sha256=axes,pair_ids=ids,origins=origins,targets=targets,
        actual=np.asarray(actual),predictions={k:np.asarray(v) for k,v in predictions.items()},
        packet_sha256=digest(packet))


def common_membership_sha256(rows):
    """The shared scalar target axis, independent of a model's feature subset."""
    return digest([dict(pair_id=r['pair_id'],origin_time=_clock(r['origin_time']).isoformat(),target_time=_clock(r['target_time']).isoformat(),actual=r['actual']) for r in rows])


def _packets(packets,p,split):
    if not isinstance(packets,list) or not packets:raise LongTermEvaluationError('PACKETS_REQUIRED')
    values=[_packet(v,p,split) for v in packets];keys={(v['station_code'],v['seed'],v['horizon_hours']) for v in values}
    expected={(s,seed,h) for s in p['station_codes'] for seed in p['seeds'] for h in p['horizon_hours']}
    if keys!=expected or len(keys)!=len(values):raise LongTermEvaluationError('FROZEN_STATION_SEED_HORIZON_POPULATION_INCOMPLETE')
    grouped=defaultdict(list)
    for v in values:grouped[(v['station_code'],v['horizon_hours'])].append(v)
    for group in grouped.values():
        first=group[0]
        if any(v['axes_sha256']!=first['axes_sha256'] or v['source_identity']!=first['source_identity'] or v['training_readiness_sha256']!=first['training_readiness_sha256'] for v in group):raise LongTermEvaluationError('SEEDS_CHANGE_SOURCE_OR_EFFECTIVE_SAMPLE_POPULATION')
    if split=='TEST' and p['test_eligibility_mode']=='ALL_HORIZONS_INTERSECTION':
        for station in p['station_codes']:
            for seed in p['seeds']:
                axes=[v['origins'] for v in values if v['station_code']==station and v['seed']==seed]
                if any(v!=axes[0] for v in axes):raise LongTermEvaluationError('DECLARED_ALL_HORIZON_ORIGIN_INTERSECTION_CHANGED')
    return sorted(values,key=lambda v:(v['station_code'],v['horizon_hours'],v['seed']))


def _references(packet,p):
    return {name:packet['predictions'].get(key) if key else None for name,key in p['reference_experiment_keys'].items()}


def _slice_key(spec):return tuple(spec[k] for k in ('family','mode','features','lookback_hours','target_mode'))


def freeze_validation_selection(validation_packets,protocol):
    p=_protocol(protocol,True);packets=_packets(validation_packets,p,'VALIDATION');active=_active(p)
    grouped=defaultdict(list)
    for packet in packets:grouped[(packet['station_code'],packet['horizon_hours'])].append(packet)
    choices=[]
    for (station,h),values in sorted(grouped.items()):
        scores={key:[_metric(v['actual'],v['predictions'][key],_references(v,p)) for v in values] for key in active}
        averages={key:{m:float(np.mean([r[m] for r in stats if r[m] is not None])) if any(r[m] is not None for r in stats) else None for m in METRICS} for key,stats in scores.items()}
        def rank(key):return (averages[key][p['selection_metric']],averages[key]['rmse'],key)
        slices=defaultdict(list)
        for key,spec in active.items():slices[_slice_key(spec)].append(key)
        selected_slices=[dict(family=s[0],mode=s[1],features=s[2],lookback_hours=s[3],target_mode=s[4],experiment_key=min(keys,key=rank),configuration_keys=sorted(keys)) for s,keys in sorted(slices.items())]
        choices.append(dict(station_code=station,horizon_hours=h,configuration_choices=selected_slices,
            selected_experiment_key=min([s['experiment_key'] for s in selected_slices],key=rank),validation_seed_mean_scores=averages,
            selection_scope='SAME_STATION_HORIZON_VALIDATION_SEED_MEAN_ONLY'))
    contexts=[dict(station_code=v['station_code'],seed=v['seed'],horizon_hours=v['horizon_hours'],source_identity=v['source_identity'],models=v['models'],
        common_mask=v['common_mask'],training_readiness_sha256=v['training_readiness_sha256'],validation_pair_ids=v['pair_ids'],
        latest_validation_target=max(v['targets']).isoformat(),validation_packet_sha256=v['packet_sha256']) for v in packets]
    blocked=[s for s in p['experiment_specs'] if s.get('status','AVAILABLE')!='AVAILABLE']
    result=dict(schema_version=VERSION+'-selector',protocol=p,protocol_sha256=digest(p),choices=choices,contexts=contexts,
        validation_packets_sha256=digest([v['packet_sha256'] for v in packets]),test_outcomes_used=False,
        comparison_complete=not blocked,blocked_experiments=blocked,test_novelty=p['test_novelty'])
    return {**result,'selector_sha256':digest(result)}


def _mean_metrics(rows):
    return {m:float(np.mean([r[m] for r in rows if r[m] is not None])) if any(r[m] is not None for r in rows) else None for m in METRICS}


def evaluate_test(test_packets,frozen_selector,protocol):
    p=_protocol(protocol,True)
    if not isinstance(frozen_selector,dict) or frozen_selector.get('selector_sha256')!=digest({k:v for k,v in frozen_selector.items() if k!='selector_sha256'}):raise LongTermEvaluationError('FROZEN_SELECTOR_DIGEST_MISMATCH')
    if frozen_selector.get('protocol_sha256')!=digest(p) or frozen_selector.get('test_outcomes_used') is not False:raise LongTermEvaluationError('SELECTOR_PROTOCOL_MISMATCH_OR_TEST_SELECTION')
    packets=_packets(test_packets,p,'TEST');active=_active(p)
    contexts={(c['station_code'],c['horizon_hours'],c['seed']):c for c in frozen_selector['contexts']}
    choices={(c['station_code'],c['horizon_hours']):c for c in frozen_selector['choices']}
    experiment_metrics=[];calendar_metrics=[];coverage=[];by_h_exp=defaultdict(list)
    for v in packets:
        context=contexts[(v['station_code'],v['horizon_hours'],v['seed'])]
        for key in ['source_identity','models','common_mask','training_readiness_sha256']:
            if v[key]!=context[key]:raise LongTermEvaluationError('TEST_SOURCE_CHECKPOINT_OR_FROZEN_MASK_CHANGED')
        if set(v['pair_ids'])&set(context['validation_pair_ids']) or _clock(context['latest_validation_target'])>=min(v['origins']):raise LongTermEvaluationError('VALIDATION_NOT_DISJOINT_AND_STRICTLY_BEFORE_TEST')
        references=_references(v,p);chosen=choices[(v['station_code'],v['horizon_hours'])]
        selected_keys={c['experiment_key'] for c in chosen['configuration_choices']}
        planned=math.ceil((_clock(p['test_end'])-_clock(p['test_start'])).total_seconds()/(p['origin_stride_hours']*3600))
        coverage.append(dict(station_code=v['station_code'],seed=v['seed'],horizon_hours=v['horizon_hours'],planned_origins=planned,eligible_origins=len(v['actual']),
            missing_or_excluded_origins=planned-len(v['actual']),first_origin=min(v['origins']).isoformat(),last_origin=max(v['origins']).isoformat(),
            first_target=min(v['targets']).isoformat(),last_target=max(v['targets']).isoformat(),eligibility_mode=p['test_eligibility_mode'],
            observed_origin_months=sorted({t.strftime('%Y-%m') for t in v['origins']}),observed_target_months=sorted({t.strftime('%Y-%m') for t in v['targets']}),
            eligible_origin_fraction=len(v['actual'])/planned,continuously_complete_test_observations_claimed=False))
        for key,spec in active.items():
            measured=_metric(v['actual'],v['predictions'][key],references)
            experiment_metrics.append(dict(station_code=v['station_code'],seed=v['seed'],horizon_hours=v['horizon_hours'],experiment_key=key,
                **{k:spec[k] for k in ('family','mode','features','lookback_hours','target_mode')},metrics=measured,
                validation_selected_configuration=key in selected_keys,validation_selected_policy=key==chosen['selected_experiment_key']))
            by_h_exp[(v['horizon_hours'],key)].append((v,measured))
            groups=defaultdict(list)
            for i,t in enumerate(v['targets']):
                groups[('MONTH',t.strftime('%Y-%m'))].append(i);groups[('YEAR',str(t.year))].append(i)
                groups[('SEASON',str(t.year)+'-'+('WINTER' if t.month in (12,1,2) else 'SPRING' if t.month in (3,4,5) else 'SUMMER' if t.month in (6,7,8) else 'AUTUMN'))].append(i)
            for (level,period),indices in groups.items():
                indices=np.asarray(indices,int)
                calendar_metrics.append(dict(station_code=v['station_code'],seed=v['seed'],horizon_hours=v['horizon_hours'],experiment_key=key,
                    level=level,period=period,calendar_basis='TARGET_VALID_TIME',metrics=_metric(v['actual'][indices],v['predictions'][key][indices],{name:arr[indices] if arr is not None else None for name,arr in references.items()})))
    aggregate=[]
    for (h,key),items in sorted(by_h_exp.items()):
        stations=defaultdict(list)
        for v,m in items:stations[v['station_code']].append(m)
        macro=_mean_metrics([_mean_metrics(rows) for rows in stations.values()])
        actual=np.concatenate([v['actual'] for v,_ in items]);prediction=np.concatenate([v['predictions'][key] for v,_ in items])
        refs={name:np.concatenate([v['predictions'][ref] for v,_ in items]) if ref else None for name,ref in p['reference_experiment_keys'].items()}
        aggregate.append(dict(horizon_hours=h,experiment_key=key,macro=macro,micro=_metric(actual,prediction,refs),station_count=len(stations),seed_count=len(p['seeds']),
            prediction_count=len(actual),independent_observation_count=None,macro_weighting='EQUAL_STATION_AFTER_EQUAL_SEED_METRIC_MEAN',micro_role='POOLED_DIAGNOSTIC'))
    seed_variation=[]
    if len(p['seeds'])>1:
        groups=defaultdict(list)
        for row in experiment_metrics:groups[(row['station_code'],row['horizon_hours'],row['experiment_key'])].append(row['metrics']['mae'])
        seed_variation=[dict(station_code=s,horizon_hours=h,experiment_key=key,mae_std=float(np.std(vals,ddof=1))) for (s,h,key),vals in sorted(groups.items())]
    result=dict(schema_version=VERSION+'-report',protocol_sha256=digest(p),selector_sha256=frozen_selector['selector_sha256'],
        status='COMPLETE_GRID_EVALUATED' if frozen_selector['comparison_complete'] else 'PARTIAL_GRID_BLOCKED',
        comparison_complete=frozen_selector['comparison_complete'],blocked_experiments=frozen_selector['blocked_experiments'],test_winner_reselected=False,
        experiment_metrics=experiment_metrics,calendar_metrics=calendar_metrics,aggregate=aggregate,coverage=coverage,
        validation_choices=frozen_selector['choices'],seed_uncertainty=dict(status='DESCRIPTIVE_VARIATION' if seed_variation else 'NOT_ESTIMABLE',
            reason=None if seed_variation else 'SINGLE_PREDECLARED_PRIMARY_SEED',seeds=p['seeds'],rows=seed_variation,independent_sample_size_increased=False),
        temporal_uncertainty=dict(status='PAIRED_INTERVAL_FUNCTION_AVAILABLE',function='paired_calendar_block_interval',selection_scope='PREDECLARE_PAIRS_OR_USE_VALIDATION_SELECTION_ONLY'),
        target_definition='AVAILABLE_FINITE_UNIQUE_OBSERVATION_ARITHMETIC_HOUR_MEAN_END_LABEL_NOT_INSTANTANEOUS_TIDE',
        availability_basis='NATIVE_RETROSPECTIVE_ROW_RECEIVE_MIN_NOT_CHANNEL_RECEIPT_PROOF',test_novelty=p['test_novelty'],
        event_evaluation=dict(status='NOT_EVALUATED',reason='VERIFIED_EVENT_THRESHOLD_OR_LABELS_NOT_PROVIDED'),
        global_train_gap_claim='REPORTED_NOT_ASSUMED_CONTINUOUS',operational_writes=0,production_approved=False)
    return {**result,'report_sha256':digest(result)}


def paired_calendar_block_interval(test_packets,experiment_a,experiment_b,horizon_hours,protocol):
    """Paired calendar blocks shared by every station; average seeds before sampling."""
    p=_protocol(protocol,True);packets=_packets(test_packets,p,'TEST')
    if experiment_a not in _active(p) or experiment_b not in _active(p) or horizon_hours not in p['horizon_hours']:raise LongTermEvaluationError('UNDECLARED_PAIRED_COMPARISON')
    groups=defaultdict(list)
    for v in packets:
        if v['horizon_hours']==horizon_hours:groups[v['station_code']].append(v)
    block_hours=max(p['bootstrap_block_days']*24,horizon_hours,p['full_grid_mask_lookback_hours'])
    anchor=_clock(p['test_start'])+timedelta(hours=horizon_hours)
    planned_end=_clock(p['test_end'])+timedelta(hours=horizon_hours)
    count=int((planned_end-anchor).total_seconds()//(block_hours*3600));expected=block_hours/p['origin_stride_hours']
    block_values={};station_diffs=[]
    for station,values in groups.items():
        first=values[0];error=np.mean(np.stack([np.abs(v['predictions'][experiment_a]-v['actual'])-np.abs(v['predictions'][experiment_b]-v['actual']) for v in values]),axis=0)
        station_diffs.append(float(error.mean()));blocks=defaultdict(list)
        for t,value in zip(first['targets'],error):
            index=int((t-anchor).total_seconds()//(block_hours*3600))
            if 0<=index<count:blocks[index].append(float(value))
        block_values[station]={i:float(np.mean(vals)) for i,vals in blocks.items() if len(vals)/expected>=p['minimum_block_coverage']}
    common=set.intersection(*(set(v) for v in block_values.values())) if block_values else set()
    result=dict(experiment_a=experiment_a,experiment_b=experiment_b,horizon_hours=horizon_hours,
        metric='PAIRED_MAE_A_MINUS_B',negative_favors_a=True,all_origins_station_macro_difference=float(np.mean(station_diffs)),
        calendar_block_hours=block_hours,planned_complete_blocks=count,common_qualified_blocks=len(common),seeds_averaged_first=True,
        stations_resampled_jointly=True,population_generalization_established=False)
    if len(common)<p['minimum_bootstrap_blocks']:
        return {**result,'confidence_interval':dict(status='NOT_ESTIMABLE',reason='INSUFFICIENT_COMMON_COMPLETE_CALENDAR_BLOCKS')}
    block_means=np.mean(np.array([[v[i] for i in sorted(common)] for v in block_values.values()]),axis=0)
    rng=np.random.default_rng(p['bootstrap_seed']);replicates=block_means[rng.integers(0,len(common),size=(p['bootstrap_replicates'],len(common)))].mean(axis=1)
    tail=(1-p['confidence_level'])/2
    return {**result,'confidence_interval':dict(status='CONDITIONAL_FIXED_STATION_CALENDAR_BLOCK_BOOTSTRAP',level=p['confidence_level'],
        lower=float(np.quantile(replicates,tail)),upper=float(np.quantile(replicates,1-tail)),seed=p['bootstrap_seed'],
        replicates=p['bootstrap_replicates'],complete_block_point_estimate=float(np.mean(block_means)),
        not_a_forecast_prediction_interval=True)}
