"""Synthetic lifecycle and no-leakage checks; actual-source evidence is separate."""
from datetime import datetime, timedelta
import json
import subprocess
import sys
import numpy as np
import pytest
from app.ml.prediction_adapters import available_models, fit_model, load_model


def data():
    rng=np.random.default_rng(27)
    series=np.column_stack([np.sin(np.arange(330)/9)+rng.normal(0,.05,330),np.cos(np.arange(330)/11)])
    origins=np.arange(23,183)
    x=np.array([series[i-23:i+1].reshape(-1) for i in origins])
    y=np.array([series[[i+1,i+10,i+30]].reshape(-1) for i in origins])
    def stamp(i):return (datetime(2026,7,1)+timedelta(minutes=int(i))).isoformat(sep=' ')
    config=dict(lookback_steps=24,observation_dimensions=2,target_dimensions=6,cadence_seconds=60,
        horizons_minutes=[1,10,30],train_origin_times=list(map(stamp,origins)),train_end=stamp(214),
        epochs=2,seed=27,device='cpu',parameters={},x_validation=np.array([series[i-23:i+1].reshape(-1) for i in range(214,234)]),y_validation=np.array([series[[i+1,i+10,i+30]].reshape(-1) for i in range(214,234)]))
    tx=np.array([series[i-23:i+1].reshape(-1) for i in range(280,300)])
    return x,y,tx,config


@pytest.mark.parametrize('model_id',['ARIMA','SARIMAX','TFT','iTransformer'])
def test_shared_adapter_extension_actual_fit_save_load_and_future_causality(model_id,tmp_path):
    x,y,tx,config=data()
    config['parameters']=dict(maxiter=40) if model_id in {'ARIMA','SARIMAX'} else dict(hidden_size=8,batch_size=64,n_heads=2)
    if model_id=='iTransformer':config['parameters']['n_layers']=1
    if model_id=='SARIMAX':config['parameters']['seasonal_order']=[1,0,0,12]
    fitted=fit_model(model_id,x,y,config)
    prediction=fitted.predict(tx)
    assert prediction.shape==(20,6) and np.isfinite(prediction).all()
    entry=next(m for m in available_models() if m['id']==model_id)
    assert entry['status']=='AVAILABLE' and entry['task']=='FORECASTING'
    saved=fitted.save_artifact(tmp_path/(model_id+'.artifact'))
    restored=load_model(saved['path'],expected_sha256=saved['sha256'])
    np.testing.assert_allclose(restored.predict(tx),prediction,rtol=1e-6,atol=1e-6)
    # Prediction is independent per origin: later observed windows cannot revise an earlier forecast.
    np.testing.assert_allclose(restored.predict(tx[:1]),prediction[:1],rtol=1e-5,atol=1e-5)
    changed=tx.copy();changed[1:]+=1000
    np.testing.assert_allclose(restored.predict(changed)[:1],prediction[:1],rtol=1e-5,atol=1e-5)
    assert fitted.fit_summary['preprocessing_fit'].startswith('TRAIN_ONLY')
    if model_id in {'TFT','iTransformer'}:
        assert fitted.fit_summary['actual_epochs']==2
        assert fitted.fit_summary['architecture_details']
    else:
        assert fitted.model.to_state() and fitted.fit_summary
    # A fresh interpreter must use the same artifact, not an in-memory class/fit.
    values=tmp_path/'lags.npy';np.save(values,tx[:2],allow_pickle=False)
    program='import json,numpy as np;from app.ml.prediction_adapters import load_model;print(json.dumps(load_model('+repr(saved['path'])+',expected_sha256='+repr(saved['sha256'])+').predict(np.load('+repr(str(values))+',allow_pickle=False)).tolist()))'
    completed=subprocess.run([sys.executable,'-c',program],capture_output=True,text=True,check=True,timeout=60)
    np.testing.assert_allclose(np.array(json.loads(completed.stdout)),prediction[:2],rtol=1e-6,atol=1e-6)
