"""Synthetic long-duration/full-grid protocol tests; never evidence of real data."""
from copy import deepcopy
from datetime import datetime,timedelta
import hashlib
import numpy as np
import pytest
from app.services.long_term_forecast_evaluation import (
    LongTermEvaluationError,build_protocol,validate_training_readiness,
    experiment_spec_sha256,common_membership_sha256,freeze_validation_selection,
    evaluate_test,paired_calendar_block_interval,digest,_months,
)


def protocol(**changes):
    specs=[dict(experiment_key=key,family=family,mode='LOCAL',features='UNIVARIATE',lookback_hours=6,target_mode='DIRECT',parameters=params)
        for key,family,params in [('Persistence','Persistence',{}),('Seasonal','SeasonalNaive',{}),('Harmonic','Harmonic',{}),
                               ('Ridge-a1','Ridge',{'alpha':1}),('Ridge-a10','Ridge',{'alpha':10})]]
    specs.append(dict(experiment_key='iTrans.pool.multi.L168.residual',family='iTransformer',mode='POOLED',features='MULTIVARIATE',lookback_hours=168,target_mode='HARMONIC_RESIDUAL',parameters={}))
    base=dict(train_start='2003-01-01 00:00:00',train_end='2016-01-01 00:00:00',validation_start='2016-01-01 00:00:00',
        validation_end='2017-01-01 00:00:00',test_start='2017-01-01 00:00:00',test_end='2020-01-01 00:00:00',target_support_end='2020-02-01 00:00:00',
        station_codes=['DT_0001','DT_0013'],experiment_specs=specs,horizon_hours=[168,336,720],feature_items=['TIDE','PRESSURE','SPEED','DIRECTION'],
        reference_experiment_keys={'persistence':'Persistence','seasonal':'Seasonal','harmonic':'Harmonic'},min_validation_origins=2,min_test_origins=2,bootstrap_replicates=100)
    return build_protocol(**{**base,**changes})


def readiness(p):
    start,end=datetime.fromisoformat(p['train_start']),datetime.fromisoformat(p['train_end']);months=[]
    for month,first,last in _months(start,end):
        bins=int((last-first).total_seconds()/3600*.9)
        months.append(dict(month=month,qualified_hour_bins=bins,finite_unique_observations=bins*30))
    return dict(source_type='OBSERVATION_EXPORT_SQL_MIN',actual_observations=True,source_sha256s=['a'*64],schema_mapping_sha256='b'*64,
        train_start=p['train_start'],train_end=p['train_end'],monthly_coverage=months,effective_fit_months=[r['month'] for r in months],
        fit_target_first_time=p['train_start'],fit_target_last_time=(end-timedelta(hours=1)).isoformat(sep=' '),longest_gap_hours=1000)


def packet(p,station,seed,h,split,n=14):
    start=datetime.fromisoformat(p['validation_start'] if split=='VALIDATION' else p['test_start'])
    # Default tests deliberately use a sparse declared daily grid; coverage stays explicit.
    origins=[start+timedelta(days=i) for i in range(n)]
    specs={s['experiment_key']:s for s in p['experiment_specs'] if s.get('status','AVAILABLE')=='AVAILABLE'}
    errors={'Persistence':4.,'Seasonal':3.,'Harmonic':2.,'Ridge-a1':.3 if split=='VALIDATION' else 2.,
            'Ridge-a10':1. if split=='VALIDATION' else 0.,'iTrans.pool.multi.L168.residual':.2 if split=='VALIDATION' else 3.}
    rows=[dict(pair_id=f'{station}-{split}-{h}-{i}',origin_time=origin.isoformat(sep=' '),target_time=(origin+timedelta(hours=h)).isoformat(sep=' '),
        actual=5.+i/100,predictions={key:5.+i/100+errors.get(key,1) for key in specs},feature_latest_time=origin.isoformat(sep=' ')) for i,origin in enumerate(origins)]
    models={}
    for key,spec in specs.items():
        neural=spec['family']=='iTransformer'
        models[key]=dict(family=spec['family'],seed=seed,spec_sha256=experiment_spec_sha256(spec),checkpoint_sha256=hashlib.sha256((station+str(seed)+key).encode()).hexdigest(),
            preprocessing_fit='TRAIN_ONLY',prediction_basis='ORIGINAL_TARGET',train_target_max_time='2015-12-31 23:00:00',
            training_station_codes=p['station_codes'] if spec['mode']=='POOLED' else [station],
            checkpoint_selection='VALIDATION_ONLY' if neural else 'TRAIN_FIT_NO_EPOCH_SELECTION',actual_epochs=20 if neural else 0,best_epoch=15 if neural else 0)
        if spec['target_mode']=='HARMONIC_RESIDUAL':models[key]['harmonic_dependency_sha256']='e'*64
    return dict(station_code=station,seed=seed,horizon_hours=h,split=split,source_identity={'station_code':station,'item_code':'TIDE_LEVEL_OTT','source_type':'OBSERVATION_EXPORT_SQL_MIN'},
        training_readiness=readiness(p),models=models,rows=rows,common_membership_sha256=common_membership_sha256(rows),
        common_mask=dict(maximum_lookback_hours=168,feature_items=p['feature_items'],model_independent=True,no_imputation=True,declared_before_test=True))


def packets(p,split,n=14):return [packet(p,s,seed,h,split,n) for s in p['station_codes'] for seed in p['seeds'] for h in p['horizon_hours']]


def test_draft_has_no_assumed_dates_or_actual_training_claim_and_cannot_freeze():
    draft=build_protocol()
    assert draft['train_start'] is None and draft['maximum_train_gap_hours'] is None
    assert validate_training_readiness({},draft)['ready'] is False
    with pytest.raises(LongTermEvaluationError,match='DRAFT_PROTOCOL'):freeze_validation_selection([],draft)


def test_actual_ten_year_gate_checks_calendar_months_finite_coverage_effective_fit_and_target_span():
    p=protocol();r=readiness(p);result=validate_training_readiness(r,p)
    assert result['ready'] is True and result['summary']['qualified_actual_train_months']==156
    assert result['summary']['longest_gap_hours']==1000 and result['summary']['global_gap_gate'] is None
    assert result['summary']['continuously_complete_observations_claimed'] is False
    bad=deepcopy(r);bad['effective_fit_months']=bad['effective_fit_months'][:119]
    assert 'FEWER_THAN_120_MONTHS_ACTUALLY_USED_FOR_FIT' in validate_training_readiness(bad,p)['reasons']
    bad=deepcopy(r);bad['monthly_coverage']=bad['monthly_coverage'][:119]
    assert 'FEWER_THAN_120_QUALIFIED_ACTUAL_TRAIN_MONTHS' in validate_training_readiness(bad,p)['reasons']
    bad=deepcopy(r);bad['fit_target_last_time']='2010-01-01 00:00:00'
    assert 'ACTUAL_TRAIN_TARGET_SPAN_LESS_THAN_TEN_YEARS' in validate_training_readiness(bad,p)['reasons']
    bad=deepcopy(r);bad['source_type']='PRD_PREDICTED_TIDE'
    assert not validate_training_readiness(bad,p)['ready']
    with pytest.raises(LongTermEvaluationError,match='TRAIN_CALENDAR_DURATION_TOO_SHORT'):
        protocol(train_start='2010-01-01 00:00:00')


def test_max_gap_is_diagnostic_by_default_but_an_explicit_policy_is_not_silently_ignored():
    p=protocol(maximum_train_gap_hours=168)
    assert 'PREDECLARED_OPTIONAL_MAXIMUM_GAP_EXCEEDED' in validate_training_readiness(readiness(p),p)['reasons']


def test_seed_mean_validation_hyperparameters_are_frozen_and_test_cannot_choose_best_alpha():
    p=protocol(seeds=[1,2,3]);val=packets(p,'VALIDATION');test=packets(p,'TEST')
    frozen=freeze_validation_selection(val,p);report=evaluate_test(test,frozen,p)
    assert report['test_winner_reselected'] is False
    assert all(c['selected_experiment_key']=='iTrans.pool.multi.L168.residual' for c in frozen['choices'])
    assert all(next(c for c in r['configuration_choices'] if c['family']=='Ridge')['experiment_key']=='Ridge-a1' for r in frozen['choices'])
    ridge=next(r for r in report['experiment_metrics'] if r['experiment_key']=='Ridge-a1')
    assert ridge['metrics']['mae']==pytest.approx(2)
    assert report['seed_uncertainty']['status']=='DESCRIPTIVE_VARIATION'
    assert all(r['independent_observation_count'] is None for r in report['aggregate'])


def test_primary_one_seed_is_not_reported_as_seed_confidence_or_full_calendar_coverage():
    p=protocol();report=evaluate_test(packets(p,'TEST'),freeze_validation_selection(packets(p,'VALIDATION'),p),p)
    assert report['seed_uncertainty']['status']=='NOT_ESTIMABLE'
    assert report['event_evaluation']['status']=='NOT_EVALUATED'
    assert report['test_novelty']=='RETROSPECTIVE_REVALIDATION'
    assert all(r['continuously_complete_test_observations_claimed'] is False and r['eligible_origin_fraction']<1 for r in report['coverage'])
    assert 'NOT_INSTANTANEOUS_TIDE' in report['target_definition']


def test_horizon_specific_eligibility_keeps_short_horizon_pairs_without_candidate_specific_shrinking():
    p=protocol();val=packets(p,'VALIDATION');test=packets(p,'TEST')
    for pkt in test:
        if pkt['horizon_hours']==720:
            pkt['rows']=pkt['rows'][:-3];pkt['common_membership_sha256']=common_membership_sha256(pkt['rows'])
    report=evaluate_test(test,freeze_validation_selection(val,p),p)
    assert {r['eligible_origins'] for r in report['coverage'] if r['horizon_hours']==168}=={14}
    assert {r['eligible_origins'] for r in report['coverage'] if r['horizon_hours']==720}=={11}
    p=protocol(test_eligibility_mode='ALL_HORIZONS_INTERSECTION')
    with pytest.raises(LongTermEvaluationError,match='ALL_HORIZON_ORIGIN_INTERSECTION'):
        evaluate_test(test,freeze_validation_selection(packets(p,'VALIDATION'),p),p)


@pytest.mark.parametrize('alter,error',[
    (lambda r:r['rows'][0]['predictions'].pop('Ridge-a1'),'MISSING_PREDICTION'),
    (lambda r:r['rows'][0]['predictions'].update({'Ridge-a1':float('nan')}),'FORECAST_FAILED'),
    (lambda r:r['models']['Ridge-a1'].update(train_target_max_time='2016-01-01 00:00:00'),'TRAIN_TARGET_REACHES'),
    (lambda r:r['models']['iTrans.pool.multi.L168.residual'].update(prediction_basis='RESIDUAL_ONLY'),'ORIGINAL_TARGET_INVALID'),
    (lambda r:r['models']['iTrans.pool.multi.L168.residual'].pop('harmonic_dependency_sha256'),'HARMONIC_DEPENDENCY'),
    (lambda r:r['models']['iTrans.pool.multi.L168.residual'].update(training_station_codes=['DT_0001']),'POOLED_TRAINING_SCOPE'),
    (lambda r:r['common_mask'].update(no_imputation=False),'POPULATION_MASK'),
    (lambda r:r['rows'][0].update(feature_latest_time='2016-01-02 00:00:00'),'FUTURE_FEATURE_INPUT'),
])
def test_source_model_future_and_full_grid_population_contracts_reject_invalid_packets(alter,error):
    p=protocol();vals=packets(p,'VALIDATION');alter(vals[0])
    with pytest.raises(LongTermEvaluationError,match=error):freeze_validation_selection(vals,p)


def test_checkpoint_mask_source_and_selector_tampering_are_rejected_after_freeze():
    p=protocol();frozen=freeze_validation_selection(packets(p,'VALIDATION'),p);test=packets(p,'TEST')
    changed=deepcopy(frozen);changed['choices'][0]['selected_experiment_key']='Ridge-a10'
    with pytest.raises(LongTermEvaluationError,match='DIGEST_MISMATCH'):evaluate_test(test,changed,p)
    test[0]['models']['Ridge-a1']['checkpoint_sha256']='f'*64
    with pytest.raises(LongTermEvaluationError,match='CHECKPOINT_OR_FROZEN_MASK_CHANGED'):evaluate_test(test,frozen,p)


def test_blocked_experiments_are_kept_as_incomplete_full_grid_not_faked_as_done():
    p=protocol();blocked=dict(experiment_key='GRU.blocked',family='GRU',mode='LOCAL',features='UNIVARIATE',lookback_hours=72,target_mode='DIRECT',parameters={},status='NOT_IMPLEMENTED',reason='Synthetic missing adapter case')
    p=protocol(experiment_specs=p['experiment_specs']+[blocked])
    report=evaluate_test(packets(p,'TEST'),freeze_validation_selection(packets(p,'VALIDATION'),p),p)
    assert report['status']=='PARTIAL_GRID_BLOCKED' and report['comparison_complete'] is False
    assert report['blocked_experiments'][0]['experiment_key']=='GRU.blocked'


def test_longest_target_tail_and_unfounded_freshness_claim_are_rejected_before_test():
    with pytest.raises(LongTermEvaluationError,match='TARGET_TAIL_NOT_PROVEN'):protocol(target_support_end='2020-01-01 00:00:00')
    with pytest.raises(LongTermEvaluationError,match='FRESHNESS_CLAIM'):protocol(test_novelty='COMPLETELY_FRESH')
    with pytest.raises(LongTermEvaluationError,match='EXPOSURE_AUDIT_REQUIRED'):protocol(test_novelty='NO_RECORDED_EXPOSURE_IN_AUDITED_OUTPUTS')


def test_joint_calendar_blocks_preserve_station_and_seed_pairing_and_are_not_forecast_intervals():
    p=protocol(horizon_hours=[168]);test=packets(p,'TEST',n=365)
    result=paired_calendar_block_interval(test,'Ridge-a1','Ridge-a10',168,p)
    assert result['stations_resampled_jointly'] is True and result['seeds_averaged_first'] is True
    assert result['common_qualified_blocks']==12
    assert result['confidence_interval']['status']=='CONDITIONAL_FIXED_STATION_CALENDAR_BLOCK_BOOTSTRAP'
    assert result['confidence_interval']['not_a_forecast_prediction_interval'] is True
    assert result==paired_calendar_block_interval(test,'Ridge-a1','Ridge-a10',168,p)
    short=paired_calendar_block_interval(packets(p,'TEST',n=14),'Ridge-a1','Ridge-a10',168,p)
    assert short['confidence_interval']['status']=='NOT_ESTIMABLE'


def test_no_input_packet_or_protocol_mutation():
    p=protocol();v=packets(p,'VALIDATION');t=packets(p,'TEST');old=deepcopy((p,v,t))
    evaluate_test(t,freeze_validation_selection(v,p),p)
    assert (p,v,t)==old


def sampling_policy():
    """Synthetic TRAIN-only regimes; not evidence for an actual IE station."""
    return dict(evidence_sha256='c'*64,evidence_scope='TRAIN_CLOCKS_ONLY',
        basis='EMPIRICAL_ANNUAL_MODAL_NATIVE_GAP',fraction_of_expected_native_samples=.5,
        official_qc_threshold=False,physical_sensor_validity_confirmed=False,
        periods=[dict(policy_id='early600s',start='2003-01-01 00:00:00',end='2013-01-01 00:00:00',
                      cadence_seconds=600,minimum_unique_finite_clocks=3),
                 dict(policy_id='last60s',start='2013-01-01 00:00:00',end='2016-01-01 00:00:00',
                      cadence_seconds=60,minimum_unique_finite_clocks=30)],
        validation_test_policy_id='last60s')


def source_sampling_readiness(p):
    r=readiness(p);policy=p['source_hourly_sampling_policies']['IE_0060']
    r.update(station_code='IE_0060',hourly_sampling_policy_sha256=digest(policy))
    for row in r['monthly_coverage']:
        period=policy['periods'][0 if row['month']<'2013-01' else 1]
        count=row['qualified_hour_bins']*period['minimum_unique_finite_clocks']
        row.update(finite_unique_observations=count,required_minimum_observations=count,
            sampling_policy_counts=[dict(policy_id=period['policy_id'],qualified_hour_bins=row['qualified_hour_bins'],finite_unique_observations=count)])
    return r


def test_source_specific_train_cadence_regimes_do_not_weaken_dt_default_thirty():
    p=protocol(station_codes=['IE_0060','DT_0001'],source_hourly_sampling_policies={'IE_0060':sampling_policy()})
    r=source_sampling_readiness(p);result=validate_training_readiness(r,p)
    assert result['ready'] and result['summary']['qualified_actual_train_months']==156
    assert result['summary']['default_unique_clocks_per_hour']==30
    assert result['summary']['sampling_threshold_basis']=='SOURCE_SPECIFIC_TRAIN_FROZEN_EMPIRICAL_ENGINEERING_RULE'
    dt=readiness(p);dt['station_code']='DT_0001'
    for row in dt['monthly_coverage']:row['finite_unique_observations']=row['qualified_hour_bins']*3
    assert 'FINITE_OBSERVATION_COVERAGE_NOT_PROVEN' in validate_training_readiness(dt,p)['reasons']


@pytest.mark.parametrize('alter',[
    lambda r:r.update(hourly_sampling_policy_sha256='f'*64),
    lambda r:r['monthly_coverage'][0]['sampling_policy_counts'][0].update(policy_id='last60s'),
    lambda r:r['monthly_coverage'][0]['sampling_policy_counts'][0].update(finite_unique_observations=0),
    lambda r:r['monthly_coverage'][0].update(required_minimum_observations=0),
    lambda r:r['monthly_coverage'][0].pop('sampling_policy_counts'),
])
def test_source_sampling_policy_counts_and_evidence_cannot_be_bypassed(alter):
    p=protocol(station_codes=['IE_0060'],source_hourly_sampling_policies={'IE_0060':sampling_policy()})
    r=source_sampling_readiness(p);alter(r)
    assert not validate_training_readiness(r,p)['ready']


@pytest.mark.parametrize('alter,error',[
    (lambda q:q.update(evidence_scope='ALL_SOURCE_CLOCKS'),'TRAIN_EVIDENCE'),
    (lambda q:q.update(validation_test_policy_id='early600s'),'CARRY_FORWARD'),
    (lambda q:q['periods'][1].update(end='2017-01-01 00:00:00'),'OUTSIDE_TRAIN'),
    (lambda q:q['periods'][1].update(minimum_unique_finite_clocks=3),'MINIMUM_MISMATCH'),
    (lambda q:q.update(physical_sensor_validity_confirmed=True),'TRAIN_EVIDENCE'),
])
def test_source_policy_is_train_only_and_carries_last_train_rule_without_approval_claim(alter,error):
    q=sampling_policy();alter(q)
    with pytest.raises(LongTermEvaluationError,match=error):
        protocol(station_codes=['IE_0060'],source_hourly_sampling_policies={'IE_0060':q})


def test_source_sampling_readiness_requires_station_scope_and_cannot_spoof_packet_station():
    p=protocol(station_codes=['IE_0060','DT_0001'],source_hourly_sampling_policies={'IE_0060':sampling_policy()})
    r=source_sampling_readiness(p)
    assert 'TRAIN_READINESS_STATION_MISMATCH' in validate_training_readiness(r,p,station_code='DT_0001')['reasons']
    r.pop('station_code')
    assert 'SOURCE_SAMPLING_STATION_REQUIRED' in validate_training_readiness(r,p)['reasons']
