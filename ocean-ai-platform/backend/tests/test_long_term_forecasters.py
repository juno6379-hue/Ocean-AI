"""Synthetic unit fixtures only; no results in this file are real-source performance."""
import copy
import json
from pathlib import Path

import numpy as np
import pytest

from app.ml.long_term_forecasters import (candidate_specs,fit_candidate,predict_candidate,
    GlobalClockHarmonic,native_seconds,HORIZONS,PROFILE)
from app.ml.prediction_adapters import PredictionAdapter,_matrix
from app.ml.prediction_adapters import _neural_model
from app.ml.itransformer_forecaster import build_itransformer
from app.services.long_term_forecast_training import run_candidate_job


def fixture_config(dimensions=3):
    rng=np.random.default_rng(17)
    train_origin=np.array(['2004-01-01T00:00:00','2005-01-01T00:00:00','2006-01-01T00:00:00',
        '2007-01-01T00:00:00','2008-01-01T00:00:00','2009-01-01T00:00:00',
        '2010-01-01T00:00:00','2011-01-01T00:00:00','2012-01-01T00:00:00',
        '2013-01-01T00:00:00','2014-01-01T00:00:00','2015-01-01T00:00:00'],dtype='datetime64[s]')
    val_origin=np.arange(np.datetime64('2016-02-01T00:00:00'),np.datetime64('2016-02-13T00:00:00'),np.timedelta64(1,'D')).astype('datetime64[s]')
    offsets=np.array(HORIZONS,dtype='timedelta64[m]')
    tx=rng.normal(size=(len(train_origin),6,dimensions));vx=rng.normal(size=(len(val_origin),6,dimensions))
    ty=np.repeat(tx[:,-1,0,None],3,axis=1);vy=np.repeat(vx[:,-1,0,None],3,axis=1)
    config=dict(source="UNIT_TEST_SYNTHETIC",training_profile=PROFILE,observation_dimensions=dimensions,lookback_steps=6,
        target_variable_indices=[0],cadence_seconds=3600,input_spacing_seconds=3600,
        horizons_minutes=list(HORIZONS),split_boundaries={'start':'2003-01-01T00:00:00',
            'train_end':'2016-01-01T00:00:00','validation_end':'2017-01-01T00:00:00'},
        train_origin_times=train_origin,train_target_times=train_origin[:,None]+offsets,
        validation_origin_times=val_origin,validation_target_times=val_origin[:,None]+offsets,
        validation_seasonal_baseline=vy.copy(),forecast_mode='DIRECT',epochs=50,
        training_options={'min_epochs':10,'patience':10})
    return tx,ty,vx,vy,config


def spec_for(family):
    return next(s for s in candidate_specs() if s['family']==family)


def test_specs_prespecify_all_twelve_families_and_seed_scope():
    primary=candidate_specs();robust=candidate_specs(seeds=(20261209,20261210,20261211))
    assert len(primary)==14 and len(robust)==24
    assert len({x['family'] for x in primary})==12
    assert {s['parameters']['alpha'] for s in primary if s['family']=='Ridge'}=={.1,1.,10.}
    assert all(s['supported_modes']==['DIRECT'] for s in primary if s['role']=='BASELINE')
    with pytest.raises(ValueError):candidate_specs(seeds=(1,1))


@pytest.mark.parametrize('family',['Ridge','Persistence','SeasonalNaive'])
def test_multivariate_input_scalar_target_roundtrip_is_actual_artifact(family,tmp_path):
    tx,ty,vx,vy,config=fixture_config()
    result=fit_candidate(spec_for(family),tx,ty,vx,vy,config,tmp_path)
    restored=predict_candidate(result['artifact'],vx,config['validation_origin_times'],
        config['validation_target_times'],seasonal_baseline=config['validation_seasonal_baseline'])
    assert restored.shape==(len(vx),3)
    np.testing.assert_allclose(restored,result['validation_predictions'],rtol=0,atol=0)
    assert result['test_used_for_training'] is False
    with pytest.raises(ValueError,match='overwrite'):
        fit_candidate(spec_for(family),tx,ty,vx,vy,config,tmp_path)


def test_global_harmonic_train_only_native_clock_station_coefficients(tmp_path):
    times=np.arange(np.datetime64('2004-01-01T00:00:00'),np.datetime64('2004-05-01T00:00:00'),np.timedelta64(1,'h'))
    seconds=native_seconds(times);features=GlobalClockHarmonic.design(seconds)
    coefficients=np.arange(features.shape[1],dtype=float)/3
    y=features@coefficients
    model=GlobalClockHarmonic().fit(times,y)
    later=times[-72:]+np.timedelta64(30,'D')
    expected=GlobalClockHarmonic.design(native_seconds(later))@coefficients
    np.testing.assert_allclose(model.predict(later),expected,atol=1e-9)
    np.testing.assert_allclose(GlobalClockHarmonic.restore(model.state()).predict(later),expected,atol=1e-9)
    assert model.fit_summary['physical_astronomical_prediction'] is False
    with pytest.raises(ValueError,match='Conflicting'):
        GlobalClockHarmonic().fit(np.r_[times,times[:1]],np.r_[y,y[:1]+10])
    with pytest.raises(ValueError,match='naive'):
        native_seconds(['2004-01-01T00:00:00Z'])


def test_training_rejects_test_monitor_too_short_source_and_cross_boundary_targets(tmp_path):
    tx,ty,vx,vy,config=fixture_config()
    bad=copy.deepcopy(config);bad['test_metrics']={'rmse':0}
    with pytest.raises(ValueError,match='TEST'):
        fit_candidate(spec_for('Ridge'),tx,ty,vx,vy,bad,tmp_path)
    bad=copy.deepcopy(config);bad['split_boundaries']['start']='2009-01-01T00:00:00'
    with pytest.raises(ValueError,match='ten years'):
        fit_candidate(spec_for('Ridge'),tx,ty,vx,vy,bad,tmp_path)
    bad=copy.deepcopy(config);bad['train_target_times'][-1,-1]=np.datetime64('2016-01-01T00:00:00')
    with pytest.raises(ValueError,match='exact target clocks'):
        fit_candidate(spec_for('Ridge'),tx,ty,vx,vy,bad,tmp_path)


@pytest.mark.parametrize('family',['LSTM','GRU','TCN','PatchTST','iTransformer'])
def test_research_30day_three_feature_tide_output_fit_reload_without_expanding_lab(family,tmp_path):
    tx,ty,vx,vy,c=fixture_config()
    config={k:v for k,v in c.items() if k in {'training_profile','observation_dimensions','lookback_steps',
        'target_variable_indices','cadence_seconds','input_spacing_seconds','horizons_minutes','epochs','training_options'}}
    config.update(seed=123,parameters={'hidden_size':8,'batch_size':8},x_validation=vx.reshape(len(vx),-1),y_validation=vy)
    if family in {'PatchTST','iTransformer'}:config['parameters'].update(n_heads=2,n_layers=1)
    if family=='PatchTST':config['parameters'].update(patch_len=2,stride=1)
    adapter=PredictionAdapter(family,config).fit(tx.reshape(len(tx),-1),ty)
    predicted=adapter.predict(vx.reshape(len(vx),-1));receipt=adapter.save_artifact(tmp_path/(family+'.adapter'))
    restored=PredictionAdapter.load_artifact(receipt['path'],expected_sha256=receipt['sha256'])
    np.testing.assert_allclose(predicted,restored.predict(vx.reshape(len(vx),-1)),rtol=0,atol=0)
    assert adapter.fit_summary['training_profile']==PROFILE
    assert adapter.fit_summary['actual_epochs']>=10
    assert adapter.fit_summary['test_used_for_training'] is False
    if family=='iTransformer':
        metadata=adapter.fit_summary['architecture_details']
        assert metadata['target_variable_indices']==[0]
        assert metadata['variate_tokens']==3
        with pytest.raises(ValueError,match='4320'):
            build_itransformer(input_dimensions=1,output_dimensions=3,lookback_steps=6,
                horizons_minutes=list(HORIZONS),cadence_seconds=3600)


def test_research_large_rows_profile_does_not_expand_generic_lab_limits():
    a=np.zeros((100001,1))
    with pytest.raises(ValueError,match='resource bounds'):_matrix(a,'generic')
    assert _matrix(a,'long',profile=PROFILE).shape==a.shape
    a[-1,0]=np.nan
    with pytest.raises(ValueError,match='NaN'):_matrix(a,'long',profile=PROFILE)


def test_worker_complete_resume_verifies_manifest_model_and_validation_hashes(tmp_path):
    tx,ty,vx,vy,c=fixture_config()
    train={k:c['train_'+k] for k in ['origin_times','target_times']};train.update(x=tx,y=ty)
    val={k:c['validation_'+k] for k in ['origin_times','target_times']};val.update(x=vx,y=vy)
    config={k:v for k,v in c.items() if not k.startswith(('train_','validation_'))}
    job={'schema_version':'long-term-model-job-1','job_id':'unit-ridge','spec':spec_for('Ridge'),'config':config}
    first=run_candidate_job(job,train,val,tmp_path)
    second=run_candidate_job(job,train,val,tmp_path)
    assert first['status']=='SUCCEEDED' and first['test_opened'] is False
    assert second['resumed_verified'] is True
    p=Path(first['artifact']['path']);p.write_bytes(p.read_bytes()+b' ')
    with pytest.raises(ValueError,match='altered'):
        run_candidate_job(job,train,val,tmp_path)


@pytest.mark.parametrize('family',['HistGradientBoosting','XGBoost','LightGBM'])
def test_existing_actual_tree_adapters_keep_scalar_long_term_output(family,tmp_path):
    tx,ty,vx,vy,config=fixture_config()
    result=fit_candidate(spec_for(family),tx,ty,vx,vy,config,tmp_path)
    assert np.isfinite(result['validation_predictions']).all()
    np.testing.assert_allclose(predict_candidate(result['artifact'],vx,
        config['validation_origin_times'],config['validation_target_times']),
        result['validation_predictions'],atol=0,rtol=0)


def test_harmonic_direct_and_residual_replay_share_only_train_reference(tmp_path):
    tx,ty,vx,vy,c=fixture_config()
    clock=np.arange(np.datetime64('2004-01-01T00:00:00'),np.datetime64('2004-05-01T00:00:00'),np.timedelta64(1,'h'))
    columns=GlobalClockHarmonic.design(native_seconds(clock))
    c.update(harmonic_train_times=clock,harmonic_train_values=columns@np.linspace(0,1,columns.shape[1]))
    direct=fit_candidate(spec_for('Harmonic'),tx,ty,vx,vy,c,tmp_path/'harmonic')
    c['forecast_mode']='HARMONIC_RESIDUAL'
    residual=fit_candidate(spec_for('Ridge'),tx,ty,vx,vy,c,tmp_path/'residual')
    np.testing.assert_allclose(predict_candidate(residual['artifact'],vx,c['validation_origin_times'],
        c['validation_target_times']),residual['validation_predictions'],atol=0,rtol=0)
    h=json.loads(Path(direct['artifact']['path']).read_bytes())
    r=json.loads(Path(residual['artifact']['path']).read_bytes())
    assert h['harmonic']==r['harmonic']
    assert h['harmonic']['fit_summary']['test_used_for_training'] is False
    bad=copy.deepcopy(c);bad['harmonic_train_times']=clock.copy();bad['harmonic_train_times'][-1]=np.datetime64('2016-01-01T00:00:00')
    with pytest.raises(ValueError,match='outside actual TRAIN'):
        fit_candidate(spec_for('Ridge'),tx,ty,vx,vy,bad,tmp_path/'bad')


def test_pooled_harmonic_does_not_mix_station_coefficients():
    times=np.arange(np.datetime64('2004-01-01T00:00:00'),np.datetime64('2004-05-01T00:00:00'),np.timedelta64(1,'h'))
    a=np.sin(np.arange(len(times))*.1)
    clocks=np.r_[times,times];values=np.r_[a,a+1000]
    stations=np.array(['DT_0001']*len(times)+['DT_0013']*len(times))
    model=GlobalClockHarmonic().fit(clocks,values,stations)
    prediction=model.predict(np.array([times[-1],times[-1]]),['DT_0001','DT_0013'])
    assert prediction[1]-prediction[0]==pytest.approx(1000,abs=1e-8)
    with pytest.raises(ValueError,match='no TRAIN coefficients'):
        model.predict(times[:1],['DT_9999'])


def test_validation_target_inside_period_is_not_sufficient_if_origin_precedes_release(tmp_path):
    tx,ty,vx,vy,c=fixture_config()
    origin=np.datetime64('2015-12-31T00:00:00')
    c['validation_origin_times'][0]=origin
    c['validation_target_times'][0]=origin+np.array(HORIZONS,dtype='timedelta64[m]')
    with pytest.raises(ValueError,match='causal release boundary'):
        fit_candidate(spec_for('Ridge'),tx,ty,vx,vy,c,tmp_path)


@pytest.mark.parametrize('family',['LSTM','GRU','TCN','PatchTST','iTransformer'])
def test_actual_past_covariate_effect_and_patchtst_independence_are_honest(family):
    import torch
    torch.manual_seed(17)
    config={'training_profile':PROFILE,'target_variable_indices':[0],
        'horizons_minutes':list(HORIZONS),'cadence_seconds':3600}
    parameters={'n_heads':2,'n_layers':1} if family in {'PatchTST','iTransformer'} else {}
    if family=='PatchTST':parameters.update(patch_len=2,stride=1)
    model=_neural_model(family,3,3,8,6,parameters,config).eval()
    x=torch.randn(4,6,3,requires_grad=True)
    prediction=model(x);prediction.sum().backward()
    covariate_gradient=x.grad[:,:,1:]
    changed=x.detach().clone();changed[:,:,1:]+=torch.randn(4,6,2)*10
    altered=model(changed).detach()
    if family=='PatchTST':
        assert torch.equal(prediction.detach(),altered)
        assert torch.count_nonzero(covariate_gradient)==0
        assert model.model_metadata['multivariate_covariates_used'] is False
        assert model.model_metadata['effective_features']==['TIDE']
    else:
        assert torch.count_nonzero(covariate_gradient)>0
        assert not torch.equal(prediction.detach(),altered)
