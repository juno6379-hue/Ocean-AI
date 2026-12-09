"""Isolated simulations compare actual fixed-parameter statsmodels forecasts."""
from datetime import datetime,timedelta
import copy
import json

import numpy as np
import pytest
from statsmodels.tsa.arima.model import ARIMA
from statsmodels.tsa.statespace.sarimax import SARIMAX

from app.ml.statistical_forecasters import (FixedCoefficientForecaster,
    fit_statistical_forecaster,reconstruct_train_series)


def experiment(dimensions=1,horizons=(1,10,30),cadence=60,lookback=24,n=250,seed=67):
    rng=np.random.default_rng(seed);steps=[int(h*60/cadence) for h in horizons]
    values=np.zeros((n+lookback+max(steps)+60,dimensions))
    for i in range(2,len(values)):
        values[i]=.65*values[i-1]-.1*values[i-2]+rng.normal(0,.2,dimensions)
        if i>=12:values[i]+=.12*values[i-12]
    origins=np.arange(lookback-1,lookback-1+n)
    x=np.array([values[i-lookback+1:i+1].reshape(-1) for i in origins])
    y=np.array([values[i+np.array(steps)].reshape(-1) for i in origins])
    start=datetime(2026,7,1)
    config=dict(observation_dimensions=dimensions,lookback_steps=lookback,
                target_dimensions=dimensions*len(horizons),cadence_seconds=cadence,
                horizons_minutes=list(horizons),parameters={'maxiter':35},device='cpu',
                train_origin_times=[(start+timedelta(seconds=int(i)*cadence)).isoformat() for i in origins],
                train_end=(start+timedelta(seconds=int(origins[-1]+max(steps)+1)*cadence)).isoformat())
    return x,y,config,values,origins


def reference_forecast(state,x):
    layout=state['layout'];d=layout['observation_dimensions'];lookback=layout['lookback_steps'];steps=np.array(layout['horizon_steps']);spec=state['specification']
    result=np.empty((len(x),len(steps),d));windows=x.reshape(len(x),lookback,d)
    for row,window in enumerate(windows):
        for component,stored in enumerate(state['components']):
            values=(window[:,component]-stored['mean'])/stored['scale']
            options=dict(order=tuple(spec['order']),trend=spec['trend'],enforce_stationarity=spec['enforce_stationarity'],enforce_invertibility=spec['enforce_invertibility'])
            if state['model_id']=='ARIMA':model=ARIMA(values,missing='none',**options)
            else:model=SARIMAX(values,seasonal_order=tuple(spec['seasonal_order']),missing='none',simple_differencing=False,use_exact_diffuse=False,**options)
            filtered=model.filter(stored['parameters'],transformed=True,cov_type='none')
            result[row,:,component]=np.asarray(filtered.forecast(int(max(steps))))[steps-1]*stored['scale']+stored['mean']
    return result.reshape(len(x),-1)


@pytest.mark.parametrize('model_id',['ARIMA','SARIMAX'])
@pytest.mark.parametrize('dimensions',[1,2])
def test_real_mle_fixed_coefficient_batch_matches_official_reference(model_id,dimensions):
    x,y,cfg,*_=experiment(dimensions=dimensions)
    fitted=fit_statistical_forecaster(model_id,x,y,cfg)
    windows=x[[0,17,102,-1]]
    predicted=fitted.predict(windows)
    np.testing.assert_allclose(predicted,reference_forecast(fitted.to_state(),windows),rtol=2e-7,atol=2e-7)
    summary=fitted.fit_summary
    assert summary['preprocessing_fit'].startswith('TRAIN_ONLY')
    assert summary['target_order']=='HORIZON_MAJOR' and summary['exogenous_regressors']=='NONE'
    assert len(summary['components'])==dimensions and summary['fit_seconds']>0
    assert fitted.runtime['license']=='BSD-3-Clause'
    assert all('converged' in c and isinstance(c['warnings'],list) for c in summary['components'])


@pytest.mark.parametrize('model_id',['ARIMA','SARIMAX'])
def test_integrated_state_filter_matches_official_reference(model_id):
    x,y,cfg,*_=experiment()
    cfg['parameters']={'order':[1,1,0],'trend':'n','maxiter':25}
    if model_id=='SARIMAX':cfg['parameters']['seasonal_order']=[0,1,0,12]
    fitted=fit_statistical_forecaster(model_id,x,y,cfg)
    np.testing.assert_allclose(fitted.predict(x[[5,20,-1]]),reference_forecast(fitted.to_state(),x[[5,20,-1]]),rtol=2e-7,atol=2e-7)


def test_exact_72hour_horizon_without_future_observation_input():
    # A 30-minute native cadence reaches 72 hours at exact step 144.
    x,y,cfg,*_=experiment(horizons=(30,60,4320),cadence=1800,n=220)
    fitted=fit_statistical_forecaster('ARIMA',x,y,cfg)
    windows=x[[-1,20]];state_before=fitted.to_state()
    np.testing.assert_allclose(fitted.predict(windows),reference_forecast(state_before,windows),rtol=2e-7,atol=2e-7)
    assert fitted.to_state()==state_before
    assert state_before['layout']['horizon_steps']==[1,2,144]


def test_json_roundtrip_has_no_pickle_or_fit_observations_and_version_is_checked():
    x,y,cfg,*_=experiment()
    fitted=fit_statistical_forecaster('SARIMAX',x,y,cfg)
    state=json.loads(json.dumps(fitted.to_state(),allow_nan=False))
    restored=FixedCoefficientForecaster.from_state(state)
    np.testing.assert_allclose(fitted.predict(x[-3:]),restored.predict(x[-3:]),rtol=0,atol=0)
    assert set(state)=={'format','model_id','specification','layout','components','fit_summary','runtime'}
    assert all(set(component)=={'mean','scale','parameters','parameter_names'} for component in state['components'])
    broken=copy.deepcopy(state);broken['runtime']['statsmodels_version']='unverified-version'
    with pytest.raises(ValueError,match='version mismatch'):FixedCoefficientForecaster.from_state(broken)
    broken=copy.deepcopy(state);broken['components'][0]['parameters']=[1.]
    with pytest.raises(ValueError,match='parameter schema'):FixedCoefficientForecaster.from_state(broken)


def test_train_native_reconstruction_keeps_missing_time_slots_and_rejects_overlap_conflicts():
    x,y,cfg,values,origins=experiment(horizons=(1,),n=220,lookback=12)
    keep=np.r_[np.arange(60),np.arange(100,len(x))]
    cfg['train_origin_times']=[cfg['train_origin_times'][i] for i in keep]
    grid,layout,summary=reconstruct_train_series(x[keep],y[keep],cfg)
    assert summary['missing_native_slots']>0 and np.isnan(grid).any()
    assert len(grid)>summary['finite_observations'] and summary['grid_slots']==len(grid)
    np.testing.assert_array_equal(grid[0],values[0])
    bad=x[keep].copy();bad[1,0]+=1
    with pytest.raises(ValueError,match='overlapping TRAIN lag'):reconstruct_train_series(bad,y[keep],cfg)
    fitted=fit_statistical_forecaster('ARIMA',x[keep],y[keep],cfg)
    assert fitted.fit_summary['unique_train_series']['missing_native_slots']==summary['missing_native_slots']


def test_training_targets_must_stay_before_explicit_boundary():
    x,y,cfg,*_=experiment()
    cfg['train_end']=cfg['train_origin_times'][-1]
    with pytest.raises(ValueError,match='train_end boundary'):fit_statistical_forecaster('ARIMA',x,y,cfg)


def test_train_only_scale_and_params_ignore_validation_arrays_and_predict_batch_order():
    x,y,cfg,*_=experiment()
    a=fit_statistical_forecaster('ARIMA',x,y,cfg)
    cfg['x_validation']=np.full((3,x.shape[1]),1e9);cfg['y_validation']=np.full((3,y.shape[1]),-1e9)
    b=fit_statistical_forecaster('ARIMA',x,y,cfg)
    assert a.to_state()['components']==b.to_state()['components']
    windows=x[[17,99,-1]];original=a.predict(windows)
    np.testing.assert_allclose(original[::-1],a.predict(windows[::-1]),rtol=2e-7,atol=2e-7)
    altered=windows.copy();altered[-1]*=10
    np.testing.assert_allclose(original[:2],a.predict(altered)[:2],rtol=0,atol=0)


def test_predict_never_calls_statsmodels_fit(monkeypatch):
    x,y,cfg,*_=experiment();fitted=fit_statistical_forecaster('ARIMA',x,y,cfg)
    def forbidden(*args,**kwargs):raise AssertionError('Inference attempted parameter refitting')
    monkeypatch.setattr(ARIMA,'fit',forbidden);monkeypatch.setattr(SARIMAX,'fit',forbidden)
    assert np.isfinite(fitted.predict(x[-3:])).all()


@pytest.mark.parametrize('change,match',[
    ({'horizons_minutes':[1,10],'cadence_seconds':300},'exact native cadence'),
    ({'horizons_minutes':[4320],'cadence_seconds':30},'4320-step'),
    ({'parameters':{'order':[8,0,0]}},'order must be'),
    ({'parameters':{'seasonal_order':[1,1,1,48]}},'state dimension'),
    ({'parameters':{'maxiter':1000}},'maxiter must be'),
    ({'parameters':{'trend':'t'}},'time-invariant'),
    ({'parameters':{'exog':[1,2,3]}},'exogenous'),
    ({'device':'cuda'},'CPU only'),
])
def test_explicit_resource_and_semantic_bounds(change,match):
    x,y,cfg,*_=experiment();cfg.update(change)
    with pytest.raises(ValueError,match=match):fit_statistical_forecaster('SARIMAX',x,y,cfg)


def test_missing_origin_metadata_and_native_clock_misalignment_are_rejected():
    x,y,cfg,*_=experiment();bad=copy.deepcopy(cfg);bad.pop('train_origin_times')
    with pytest.raises(ValueError,match='origin times'):fit_statistical_forecaster('ARIMA',x,y,bad)
    bad=copy.deepcopy(cfg);bad['train_origin_times'][8]='2026-07-01T00:31:01'
    with pytest.raises(ValueError,match='native cadence grid'):fit_statistical_forecaster('ARIMA',x,y,bad)
    bad=copy.deepcopy(cfg);bad['train_origin_times'][0]+='+09:00'
    with pytest.raises(ValueError,match='offsets'):fit_statistical_forecaster('ARIMA',x,y,bad)
