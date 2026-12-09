"""Bounded, TRAIN-fitted ARIMA/SARIMAX with causal fixed-coefficient forecasts.

The fit series is reconstructed on the native cadence grid from TRAIN lag
windows and TRAIN targets; omitted times stay missing, never concatenated away.
At inference, each supplied finite lag window gets a fresh, model-default state
initialization and Kalman filtering with fixed TRAIN coefficients. This is a
window-conditioned forecast, not a filter of the complete historical prefix.
No known-future exogenous data or per-origin parameter refitting is supported.
"""
from __future__ import annotations

from datetime import datetime,timedelta
import copy
import hashlib
import importlib.metadata
import json
import math
import time
import warnings

import numpy as np

FORMAT='ocean-statistical-forecast-state-1'
LIMITS=dict(max_train_grid=50000,max_matrix_values=12000000,max_dimensions=8,
            max_lookback_steps=120,max_forecast_minutes=4320,max_forecast_steps=4320,
            max_states=64,maxiter=100,max_batch_state_work=200000000)
SOURCES={
    'ARIMA':'https://www.statsmodels.org/stable/generated/statsmodels.tsa.arima.model.ARIMA.html',
    'SARIMAX':'https://www.statsmodels.org/stable/generated/statsmodels.tsa.statespace.sarimax.SARIMAX.html',
    'filter':'https://www.statsmodels.org/stable/generated/statsmodels.tsa.statespace.sarimax.SARIMAX.filter.html',
    'license':'https://github.com/statsmodels/statsmodels/blob/main/LICENSE.txt',
}


def _json(value):return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf8')


def _int(value,low,high,name):
    if isinstance(value,bool) or not isinstance(value,(int,np.integer)) or not low<=int(value)<=high:
        raise ValueError(f'{name} must be an integer in [{low},{high}]')
    return int(value)


def _native(value):
    if not isinstance(value,str):raise ValueError('TRAIN origin times and train_end must be explicit native clocks')
    try:result=datetime.fromisoformat(value)
    except ValueError:raise ValueError('Invalid native clock') from None
    if result.tzinfo is not None:raise ValueError('Native source clock offsets must not be inferred or converted')
    return result


def _matrix(value,name):
    result=np.asarray(value,dtype=np.float64)
    if result.ndim!=2 or not result.size or result.size>LIMITS['max_matrix_values'] or not np.isfinite(result).all():
        raise ValueError(f'{name} must be a bounded, finite, nonempty two-dimensional matrix')
    return result


def _specification(model_id,config):
    if model_id not in ('ARIMA','SARIMAX'):raise ValueError('Only actual statsmodels ARIMA and SARIMAX are supported')
    parameters=config.get('parameters') or {}
    allowed={'order','seasonal_order','trend','maxiter','enforce_stationarity','enforce_invertibility'}
    if not isinstance(parameters,dict) or set(parameters)-allowed:raise ValueError('Unsupported statistical model parameters; exogenous regressors are not supported')
    order=parameters.get('order',[2,0,1] if model_id=='ARIMA' else [1,0,1])
    if not isinstance(order,(tuple,list)) or len(order)!=3:raise ValueError('order must be [p,d,q]')
    order=[_int(v,0,1 if i==1 else 3,'order') for i,v in enumerate(order)]
    if sum(order)>6:raise ValueError('Nonseasonal order exceeds development bound')
    seasonal=parameters.get('seasonal_order',[0,0,0,0] if model_id=='ARIMA' else [1,0,0,12])
    if not isinstance(seasonal,(tuple,list)) or len(seasonal)!=4:raise ValueError('seasonal_order must be [P,D,Q,s]')
    seasonal=[_int(v,0,48 if i==3 else 1,'seasonal_order') for i,v in enumerate(seasonal)]
    if model_id=='ARIMA' and seasonal!=[0,0,0,0]:raise ValueError('Seasonal terms belong to the explicit SARIMAX candidate')
    if any(seasonal[:3]) and seasonal[3]<2:raise ValueError('Active seasonal terms require a declared period of at least two native steps')
    if not any(seasonal[:3]) and seasonal[3]!=0:raise ValueError('Inactive seasonal_order must use period zero')
    trend=parameters.get('trend','n' if order[1] or seasonal[1] else 'c')
    if trend not in ('n','c'):raise ValueError('Only constant or no trend is supported by the time-invariant batch filter')
    if model_id=='ARIMA' and order[1] and trend!='n':raise ValueError('Integrated ARIMA requires trend n in this bounded adapter')
    stationarity=parameters.get('enforce_stationarity',True);invertibility=parameters.get('enforce_invertibility',True)
    if type(stationarity) is not bool or type(invertibility) is not bool:raise ValueError('Stationarity/invertibility settings must be booleans')
    return dict(model_id=model_id,order=order,seasonal_order=seasonal,trend=trend,
                enforce_stationarity=stationarity,enforce_invertibility=invertibility,
                maxiter=_int(parameters.get('maxiter',60),1,LIMITS['maxiter'],'maxiter'))


def _model(values,spec):
    options=dict(order=tuple(spec['order']),trend=spec['trend'],enforce_stationarity=spec['enforce_stationarity'],enforce_invertibility=spec['enforce_invertibility'])
    if spec['model_id']=='ARIMA':
        from statsmodels.tsa.arima.model import ARIMA
        model=ARIMA(values,missing='none',**options)
    else:
        from statsmodels.tsa.statespace.sarimax import SARIMAX
        model=SARIMAX(values,seasonal_order=tuple(spec['seasonal_order']),missing='none',simple_differencing=False,use_exact_diffuse=False,**options)
    if model.k_states>LIMITS['max_states']:raise ValueError('Statistical state dimension exceeds development bound')
    return model


def _layout(config,x,y=None):
    dimensions=_int(config.get('observation_dimensions',1),1,LIMITS['max_dimensions'],'observation_dimensions')
    lookback=_int(config.get('lookback_steps',x.shape[1]//dimensions),4,LIMITS['max_lookback_steps'],'lookback_steps')
    if x.shape[1]!=dimensions*lookback:raise ValueError('Raw lag width must equal observation_dimensions * lookback_steps')
    cadence=config.get('cadence_seconds')
    if isinstance(cadence,bool) or not isinstance(cadence,(int,float)) or not math.isfinite(cadence) or cadence<=0:
        raise ValueError('Positive native cadence_seconds is required')
    microseconds=cadence*1000000
    if not math.isclose(microseconds,round(microseconds),abs_tol=1e-6,rel_tol=0):raise ValueError('Native cadence exceeds datetime precision')
    horizons=config.get('horizons_minutes',[config.get('horizon_minutes',60)])
    if not isinstance(horizons,(tuple,list)) or not 1<=len(horizons)<=10:raise ValueError('One to ten fixed horizons are required')
    horizons=[_int(h,1,LIMITS['max_forecast_minutes'],'horizon_minutes') for h in horizons]
    if len(set(horizons))!=len(horizons) or sorted(horizons)!=horizons:raise ValueError('Horizons must be unique and increasing')
    steps=np.asarray(horizons,dtype=float)*60/cadence
    if not np.allclose(steps,np.round(steps),rtol=0,atol=1e-9) or np.any(steps>LIMITS['max_forecast_steps']):
        raise ValueError('Horizons must be exact native cadence multiples within the 4320-step bound')
    width=dimensions*len(horizons)
    if y is not None and (y.shape!=(len(x),width) or config.get('target_dimensions',width)!=width):raise ValueError('Targets must be horizon-major with H * observation_dimensions columns')
    return dict(observation_dimensions=dimensions,lookback_steps=lookback,cadence_seconds=float(cadence),horizons_minutes=horizons,horizon_steps=np.round(steps).astype(int).tolist())


def reconstruct_train_series(x_train,y_train,config):
    """Validate overlapping TRAIN observations and preserve missing native slots."""
    x,y=_matrix(x_train,'TRAIN raw lag windows'),_matrix(y_train,'TRAIN actual targets')
    layout=_layout(config,x,y);d=layout['observation_dimensions'];lookback=layout['lookback_steps']
    literals=config.get('train_origin_times')
    if not isinstance(literals,(list,tuple)) or len(literals)!=len(x):raise ValueError('Exact TRAIN origin times are required for series reconstruction')
    origins=[_native(value) for value in literals];end=_native(config.get('train_end'))
    if any(a>=b for a,b in zip(origins,origins[1:])):raise ValueError('TRAIN origins must be unique and strictly increasing')
    cadence=timedelta(seconds=layout['cadence_seconds']);first=origins[0]-(lookback-1)*cadence
    offsets=[]
    for origin in origins:
        offset=(origin-first)/cadence
        if not math.isclose(offset,round(offset),rel_tol=0,abs_tol=1e-9):raise ValueError('TRAIN origins do not align with the fixed native cadence grid')
        offsets.append(int(round(offset)))
    last_offset=offsets[-1]+max(layout['horizon_steps']);last=first+last_offset*cadence
    if last>=end:raise ValueError('A TRAIN origin or target reaches the exclusive train_end boundary')
    if last_offset+1>LIMITS['max_train_grid']:raise ValueError('Reconstructed TRAIN native grid exceeds 50000 slots; select a shorter window')
    grid=np.full((last_offset+1,d),np.nan,dtype=np.float64)
    for i,offset in enumerate(offsets):
        segment=grid[offset-lookback+1:offset+1];window=x[i].reshape(lookback,d);known=np.isfinite(segment)
        if not np.array_equal(segment[known],window[known]):raise ValueError('Conflicting actual values in overlapping TRAIN lag windows')
        segment[:]=window
        for j,h in enumerate(layout['horizon_steps']):
            value=y[i,j*d:(j+1)*d];known=np.isfinite(grid[offset+h])
            if not np.array_equal(grid[offset+h,known],value[known]):raise ValueError('TRAIN targets conflict with an exact-time observed lag value')
            grid[offset+h]=value
    observed=np.isfinite(grid).all(axis=1)
    if observed.sum()<40:raise ValueError('At least 40 unique finite TRAIN native observations are required')
    if observed.mean()<.5:raise ValueError('Reconstructed TRAIN grid is more than 50 percent missing')
    fingerprint=hashlib.sha256()
    fingerprint.update(np.nan_to_num(grid,nan=0).astype('<f8').tobytes());fingerprint.update(observed.tobytes())
    fingerprint.update(_json(dict(first=first.isoformat(),last=last.isoformat(),cadence_seconds=layout['cadence_seconds'])))
    summary=dict(first_native_time=first.isoformat(sep=' '),last_native_time=last.isoformat(sep=' '),train_end=end.isoformat(sep=' '),grid_slots=len(grid),finite_observations=int(observed.sum()),missing_native_slots=int((~observed).sum()),unique_series_sha256=fingerprint.hexdigest(),reconstruction='TRAIN_LAGS_AND_TRAIN_TARGETS_OVERLAP_VERIFIED_ON_EXACT_NATIVE_GRID',missing_policy='RETAIN_NAN_GRID_SLOTS_KALMAN_MISSING_OBSERVATION_UPDATE_NO_COMPRESSION',clock_basis='NATIVE_SOURCE_CLOCK_NO_TIMEZONE_INFERENCE')
    return grid,layout,summary


def _fixed_vector(array,name):
    array=np.asarray(array,dtype=float)
    if array.ndim==1:return array
    if array.shape[-1]==1:return array[...,0]
    if not np.allclose(array,array[...,:1],rtol=0,atol=1e-14):raise ValueError(f'Time-varying {name} is outside this batch filter contract')
    return array[...,0]


def _batch_forecast(windows,params,spec,steps):
    """Reuse the same finite-window Kalman gains; never optimize at inference."""
    model=_model(windows[0],spec)
    reference=model.filter(params,transformed=True,cov_type='none')
    if reference.filter_results.nobs_diffuse:raise ValueError('Exact diffuse initialization is outside the finite-covariance batch filter contract')
    ssm=model.ssm
    z=_fixed_vector(ssm.design,'design').reshape(-1)
    transition=_fixed_vector(ssm.transition,'transition')
    selection=_fixed_vector(ssm.selection,'selection');state_cov=_fixed_vector(ssm.state_cov,'state covariance')
    state_intercept=_fixed_vector(ssm.state_intercept,'state intercept').reshape(-1)
    obs_intercept=float(_fixed_vector(ssm.obs_intercept,'observation intercept').reshape(-1)[0])
    obs_cov=float(_fixed_vector(ssm.obs_cov,'observation covariance').reshape(-1)[0])
    states=len(z)
    if len(windows)*windows.shape[1]*states*states>LIMITS['max_batch_state_work']:raise ValueError('Statistical batch state workload exceeds development bound; select fewer origins or smaller orders')
    mean=np.repeat(reference.predicted_state[:,0][None,:],len(windows),axis=0)
    covariance=reference.predicted_state_cov[:,:,0].copy();process_cov=selection@state_cov@selection.T
    for column in windows.T:
        pz=covariance@z;variance=float(z@pz+obs_cov)
        if not math.isfinite(variance) or variance<=1e-20:raise ValueError('Degenerate Kalman innovation variance; fixed filter prediction rejected')
        gain=pz/variance
        innovation=column-obs_intercept-mean@z
        mean=(mean+innovation[:,None]*gain)@transition.T+state_intercept
        covariance=transition@(covariance-np.outer(pz,pz)/variance)@transition.T+process_cov
        covariance=(covariance+covariance.T)*.5
    augmented=np.eye(states+1);augmented[:states,:states]=transition;augmented[:states,-1]=state_intercept
    result=np.empty((len(windows),len(steps)),dtype=np.float64)
    for i,h in enumerate(steps):
        power=np.linalg.matrix_power(augmented,h-1)
        result[:,i]=mean@(z@power[:states,:states])+obs_intercept+z@power[:states,-1]
    official=np.asarray(reference.forecast(max(steps)),dtype=float)[np.asarray(steps)-1]
    if not np.isfinite(result).all() or not np.allclose(result[0],official,rtol=2e-7,atol=2e-7):raise ValueError('Batch fixed-state forecast differs from official statsmodels reference')
    return result


class FixedCoefficientForecaster:
    """JSON-serializable numeric model state; no pickle or training rows retained."""
    def __init__(self,state):self._state=state;self.fit_summary=copy.deepcopy(state['fit_summary']);self.runtime=copy.deepcopy(state['runtime'])

    def to_state(self):return copy.deepcopy(self._state)

    @classmethod
    def from_state(cls,state):
        if not isinstance(state,dict) or state.get('format')!=FORMAT:raise ValueError('Invalid statistical predictor state format')
        raw=_json(state)
        if len(raw)>2*1024*1024:raise ValueError('Statistical predictor JSON state exceeds bound')
        current=importlib.metadata.version('statsmodels')
        if state.get('runtime',{}).get('statsmodels_version')!=current:raise ValueError('Statistical predictor statsmodels version mismatch')
        stored_spec=state.get('specification')
        if not isinstance(stored_spec,dict):raise ValueError('Statistical specification is required')
        spec=_specification(state.get('model_id'),{'parameters':{k:v for k,v in stored_spec.items() if k!='model_id'}})
        if spec!=state['specification']:raise ValueError('Statistical specification does not match the validated state')
        layout=state.get('layout',{});d=layout.get('observation_dimensions');lookback=layout.get('lookback_steps')
        _int(d,1,LIMITS['max_dimensions'],'observation_dimensions');_int(lookback,4,LIMITS['max_lookback_steps'],'lookback_steps')
        checked=_layout(layout,np.zeros((1,d*lookback)))
        if checked!=layout:raise ValueError('Statistical predictor layout is inconsistent')
        components=state.get('components')
        if not isinstance(components,list) or len(components)!=d:raise ValueError('Statistical component count mismatch')
        model=_model(np.zeros(max(lookback,4)),spec)
        for component in components:
            if not isinstance(component,dict) or not math.isfinite(component.get('mean',float('nan'))) or not math.isfinite(component.get('scale',float('nan'))) or component['scale']<=0:raise ValueError('Statistical TRAIN scaling state is invalid')
            params=np.asarray(component.get('parameters'),dtype=float)
            if params.shape!=(len(model.param_names),) or not np.isfinite(params).all() or component.get('parameter_names')!=model.param_names:raise ValueError('Statistical fitted parameter schema mismatch')
        return cls(json.loads(raw))

    def predict(self,x):
        windows=_matrix(x,'Prediction raw lag windows');layout=self._state['layout'];d=layout['observation_dimensions'];lookback=layout['lookback_steps']
        if windows.shape[1]!=d*lookback:raise ValueError('Prediction window differs from fitted statistical lag layout')
        windows=windows.reshape(len(windows),lookback,d)
        output=np.empty((len(windows),len(layout['horizon_steps']),d),dtype=float)
        for i,component in enumerate(self._state['components']):
            standardized=(windows[:,:,i]-component['mean'])/component['scale']
            output[:,:,i]=_batch_forecast(standardized,np.asarray(component['parameters']),self._state['specification'],layout['horizon_steps'])*component['scale']+component['mean']
        return output.reshape(len(windows),-1)


def fit_statistical_forecaster(model_id,x_train,y_train,config,progress_callback=None):
    """Fit each component's actual statsmodels MLE exactly once on TRAIN only."""
    started=time.perf_counter();spec=_specification(model_id,config)
    if config.get('device','cpu') not in ('cpu','CPU'):raise ValueError('Statistical MLE and filtering support CPU only')
    grid,layout,series_summary=reconstruct_train_series(x_train,y_train,config)
    components=[];summaries=[]
    from threadpoolctl import threadpool_limits
    with threadpool_limits(limits=1):
        for i in range(layout['observation_dimensions']):
            values=grid[:,i];mean=float(np.nanmean(values));scale=float(np.nanstd(values));scale=scale if scale>1e-12 else 1.
            normalized=(values-mean)/scale;begin=time.perf_counter()
            with warnings.catch_warnings(record=True) as captured:
                warnings.simplefilter('always');model=_model(normalized,spec)
                if np.isfinite(values).sum()<max(40,3*model.k_states):raise ValueError('Insufficient unique TRAIN observations for the statistical state dimension')
                if model_id=='ARIMA':
                    fitted=model.fit(method='statespace',method_kwargs={'maxiter':spec['maxiter'],'disp':False},cov_type='none',low_memory=True)
                else:fitted=model.fit(method='lbfgs',maxiter=spec['maxiter'],disp=False,cov_type='none',low_memory=True)
            params=np.asarray(fitted.params,dtype=float)
            if not np.isfinite(params).all():raise ValueError('statsmodels returned nonfinite fitted parameters')
            warning_rows=[dict(category=type(w.message).__name__,message=str(w.message)[:500]) for w in captured]
            ret=getattr(fitted,'mle_retvals',{})
            summary=dict(component=i,converged=bool(ret.get('converged',False)),iterations=int(ret['iterations']) if isinstance(ret.get('iterations'),(int,np.integer)) else None,fit_seconds=time.perf_counter()-begin,warnings=warning_rows,state_dimensions=int(model.k_states),aic=float(fitted.aic) if math.isfinite(fitted.aic) else None,log_likelihood=float(fitted.llf) if math.isfinite(fitted.llf) else None)
            components.append(dict(mean=mean,scale=scale,parameters=params.tolist(),parameter_names=list(model.param_names)))
            summaries.append(summary)
            if progress_callback:progress_callback(dict(stage='STATISTICAL_COMPONENT_FIT',model_id=model_id,component=i,components=layout['observation_dimensions'],converged=summary['converged'],fit_seconds=summary['fit_seconds']))
    runtime=dict(device='cpu',statsmodels_version=importlib.metadata.version('statsmodels'),numpy_version=np.__version__,license='BSD-3-Clause',source_url=SOURCES[model_id])
    fit_summary=dict(fit_seconds=time.perf_counter()-started,train_rows=len(x_train),unique_train_series=series_summary,components=summaries,converged=all(s['converged'] for s in summaries),preprocessing_fit='TRAIN_ONLY_UNIQUE_NATIVE_OBSERVATIONS_COMPONENT_SCALING',inference_policy='WINDOW_INITIALIZED_KALMAN_FILTER_FIXED_TRAIN_COEFFICIENTS_NO_PER_ORIGIN_REFIT',forecast_engine='VECTORIZED_FINITE_WINDOW_KALMAN_REFERENCE_CHECKED',target_order='HORIZON_MAJOR',exogenous_regressors='NONE',seasonal_interpretation='DECLARED_NATIVE_STEP_ENGINEERING_PERIOD_NOT_ASTRONOMICAL_OR_DAILY' if model_id=='SARIMAX' else 'NONE',limits=LIMITS.copy())
    state=dict(format=FORMAT,model_id=model_id,specification=spec,layout=layout,components=components,fit_summary=fit_summary,runtime=runtime)
    return FixedCoefficientForecaster.from_state(state)
