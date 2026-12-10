"""Independent numerical oracles for new ragged global streaming algorithms."""
import copy
import numpy as np
import pytest
from sklearn.linear_model import Ridge

from app.services import fusion_expansion_models as stream


def metadata(features=3, dimensions=1, horizons=2, kind='SCALAR'):
    keys=['TARGET_'+str(i)for i in range(dimensions)]+['COV_'+str(i)for i in range(features-dimensions)]
    return dict(representation=kind,node_ids=['RAGGED_ROW'],source_ids=['SYNTHETIC_TEST_ONLY_GLOBAL_DOMAIN'],
                feature_ids=keys,target_components=keys[:dimensions],horizons_minutes=[60*(i+1)for i in range(horizons)],
                cadence_seconds=3600,direction_convention='SYNTHETIC_NUMERICAL_X_Y_NOT_PHYSICAL_UV',
                all_node_ids=['A','B'],synthetic_only=True)


def data(rows=821):
    rng=np.random.default_rng(217)
    x=rng.normal(size=(rows,1,4,3));x[:,:,:,2]=7.
    y=np.stack([x[:,0,-1,0]*2+x[:,0,0,1]+2,x[:,0,-2,0]*.5-3],axis=1)[:,None,:,None]
    vx=rng.normal(size=(31,1,4,3));vx[:,:,:,2]=7.
    vy=np.stack([vx[:,0,-1,0]*2+vx[:,0,0,1]+2,vx[:,0,-2,0]*.5-3],axis=1)[:,None,:,None]
    return x,y,vx,vy


@pytest.mark.parametrize('alpha',[.1,1.,10.])
def test_streamed_ridge_matches_sklearn_center_scale_intercept_and_alpha(tmp_path,alpha):
    x,y,vx,vy=data();fit=stream.fit('Ridge',x,y,vx,vy,['A']*27+['B']*4,metadata(),tmp_path,
        parameters={'alpha':alpha},config={'synthetic_only':True})
    xx=x.reshape(len(x),-1);yy=y.reshape(len(y),-1)
    xm=xx.mean(0);xs=xx.std(0);xs[xs<1e-12]=1.;ym=yy.mean(0);ys=yy.std(0);ys[ys<1e-12]=1.
    oracle=Ridge(alpha=alpha).fit((xx-xm)/xs,(yy-ym)/ys)
    expected=(oracle.predict((vx.reshape(len(vx),-1)-xm)/xs)*ys+ym).reshape(vy.shape)
    assert np.max(np.abs(fit['validation_predictions']-expected))<1e-10
    assert np.max(np.abs(fit['model'].arrays['x_mean']-xm))<1e-12
    assert np.array_equal(fit['model'].arrays['x_scale'].reshape(4,3)[:,2],np.ones(4))
    loaded=stream.load(fit['artifact'],metadata=metadata())
    assert np.allclose(loaded.predict(vx,batch_size=1),expected,rtol=1e-12,atol=1e-12)
    assert np.allclose(loaded.predict(vx,batch_size=17),loaded.predict(vx),rtol=1e-12,atol=1e-12)


def test_population_moments_merge_all_rows_without_first_batch_sampling():
    rng=np.random.default_rng(2);x=rng.normal(size=(1001,1,4,3));x[512:]+=20
    count,mean,scale=stream.moments(x,batch_size=77)
    assert count==1001
    assert np.allclose(mean,x.reshape(1001,-1).mean(0),atol=1e-12)
    assert np.allclose(scale,x.reshape(1001,-1).std(0),atol=1e-12)


def test_validation_changes_do_not_change_train_moments_or_ridge_coefficients(tmp_path):
    x,y,vx,vy=data(70)
    one=stream.fit('Ridge',x,y,vx,vy,['A']*27+['B']*4,metadata(),tmp_path/'one',config={'synthetic_only':True})
    two=stream.fit('Ridge',x,y,vx*200,vy+5000,['A']*27+['B']*4,metadata(),tmp_path/'two',config={'synthetic_only':True})
    for key in one['model'].arrays:
        assert np.array_equal(one['model'].arrays[key],two['model'].arrays[key])


def test_node_macro_validation_is_not_dominated_by_high_row_count_node():
    errors=np.asarray([1.]*100+[100.])
    assert stream.node_macro_loss(errors,['A']*100+['B'])==50.5
    assert stream.node_macro_loss(errors,['A']*100+['B'])!=float(errors.mean())


def test_circular_359_to_1_wrapping_and_undefined_near_zero(tmp_path):
    from app.ml.fusion import evaluate
    angle=np.deg2rad([359.,1.,358.,2.,357.,3.])
    values=np.stack([np.sin(angle),np.cos(angle)],axis=1)
    x=np.repeat(values[:,None,None,:],4,axis=2);y=np.repeat(values[:,None,None,:],2,axis=2)
    meta=metadata(features=2,dimensions=2,kind='CIRCULAR')
    fit=stream.fit('Persistence',x,y,x,y,['A']*3+['B']*3,meta,tmp_path,config={'synthetic_only':True})
    prediction=fit['model'].predict(x)
    assert np.allclose(np.linalg.norm(prediction,axis=-1),1.)
    actual=values[:1,None,None,:];forecast=values[1:2,None,None,:]
    metric=evaluate(actual,forecast,actual,{**meta,'horizons_minutes':[60]})['global']
    assert abs(metric['mae']-2.)<1e-10
    with pytest.raises(ValueError,match='UNDEFINED_ZERO_DIRECTION'):
        fit['model'].predict(np.zeros_like(x))


def test_vector_signed_components_euclidean_loss_and_bias_are_preserved():
    from app.ml.fusion import evaluate
    actual=np.asarray([[0.,0.],[1.,1.]])[:,None,None,:]
    predicted=np.asarray([[3.,4.],[2.,1.]])[:,None,None,:]
    meta=metadata(features=2,dimensions=2,horizons=1,kind='VECTOR_UV')
    value=evaluate(actual,predicted,actual,meta)['global']
    assert value['mae']==3. and abs(value['rmse']-np.sqrt(13))<1e-12
    assert value['component_bias']==[2.,2.] and value['bias']is None


@pytest.mark.parametrize('method',['LSTM','GRU','iTransformer','TemporalGRU','TemporalCNN_NoGraph'])
def test_actual_batch_stream_gradient_checkpoint_loss_and_fresh_reload(tmp_path,method):
    import torch
    torch.set_num_threads(1)
    x,y,vx,vy=data(29);vx=vx[:11];vy=vy[:11];nodes=np.asarray(['A']*9+['B']*2)
    config=dict(synthetic_only=True,max_epochs=3,min_epochs=2,patience=2,batch_size=4,hidden_size=8,seed=42)
    result=stream.fit(method,x,y,vx,vy,nodes,metadata(),tmp_path/method,config=config,
                      train_row_node_ids=['A']*20+['B']*9)
    summary=result['training_summary'];assert summary['actual_epochs']>=2
    assert summary['gradient_maxabs']>0 and summary['best_parameter_change_maxabs']>0
    model=stream.load(result['artifact']);errors=[]
    model.network.eval()
    with torch.no_grad():
        for index in stream.batches(len(vx),4):
            bx=(vx[index].reshape(-1,12)-model.arrays['x_mean'])/model.arrays['x_scale']
            by=(vy[index].reshape(-1,2)-model.arrays['y_mean'])/model.arrays['y_scale']
            tensor=torch.as_tensor(bx.reshape(-1,1,4,3)if model.input4d else bx.reshape(-1,4,3),dtype=torch.float32)
            prediction=model.network(tensor).reshape(len(bx),-1)
            errors.extend(((prediction-torch.as_tensor(by,dtype=torch.float32))**2).mean(1).numpy().tolist())
    oracle=stream.node_macro_loss(np.asarray(errors),nodes)
    assert abs(oracle-summary['best_validation_loss'])<1e-12
    assert np.allclose(model.predict(vx,batch_size=4),result['validation_predictions'],rtol=1e-6,atol=1e-6)
    assert model.manifest['training_rows_by_node']=={'A':20,'B':9}


def test_test_inputs_and_unrecognized_configuration_are_rejected(tmp_path):
    x,y,vx,vy=data(20)
    with pytest.raises(ValueError,match='UNKNOWN_STREAM_TRAINING_CONFIGURATION'):
        stream.fit('Ridge',x,y,vx,vy,['A']*31,metadata(),tmp_path,config={'x_test':[]})
    with pytest.raises(TypeError):
        stream.fit('Ridge',x,y,vx,vy,['A']*31,metadata(),tmp_path,x_test=vx)


def test_artifact_and_metadata_tampering_fail_closed(tmp_path):
    x,y,vx,vy=data(20)
    fitted=stream.fit('Ridge',x,y,vx,vy,['A']*31,metadata(),tmp_path,config={'synthetic_only':True})
    altered=copy.deepcopy(metadata());altered['feature_ids'][0]='DIFFERENT_SOURCE_TARGET'
    with pytest.raises(ValueError,match='METADATA_CHANGED'):stream.load(fitted['artifact'],metadata=altered)
    path=__import__('pathlib').Path(fitted['artifact']['path']);path.write_bytes(path.read_bytes()+b'tampered')
    with pytest.raises(ValueError,match='ARTIFACT_CHANGED'):stream.load(fitted['artifact'])


@pytest.mark.parametrize('method',['LSTM','GRU','iTransformer','TemporalGRU','TemporalCNN_NoGraph'])
def test_circular_streaming_loss_checkpoint_and_direction_norm(tmp_path,method):
    import torch
    rng=np.random.default_rng(12);angles=np.deg2rad(np.linspace(350,371,45)%360)
    values=np.stack([np.sin(angles),np.cos(angles)],axis=1)
    x=rng.normal(size=(45,1,4,3));x[:,:,:,:2]=values[:,None,None,:]
    y=np.stack([values, np.roll(values,1,axis=0)],axis=1)[:,None,:,:]
    tx,ty,vx,vy=x[:30],y[:30],x[30:],y[30:];nodes=np.asarray(['A']*12+['B']*3)
    meta=metadata(features=3,dimensions=2,kind='CIRCULAR')
    result=stream.fit(method,tx,ty,vx,vy,nodes,meta,tmp_path/method,
        config=dict(synthetic_only=True,max_epochs=2,min_epochs=1,patience=2,batch_size=4,hidden_size=8,seed=25))
    model=stream.load(result['artifact']);assert np.allclose(np.linalg.norm(model.predict(vx),axis=-1),1.,atol=1e-12)
    assert np.array_equal(model.arrays['y_mean'],np.zeros(4))and np.array_equal(model.arrays['y_scale'],np.ones(4))
    losses=[]
    with torch.no_grad():
        for index in stream.batches(len(vx),4):
            bx=(vx[index].reshape(-1,12)-model.arrays['x_mean'])/model.arrays['x_scale']
            tensor=torch.as_tensor(bx.reshape(-1,1,4,3)if model.input4d else bx.reshape(-1,4,3),dtype=torch.float32)
            pred=model.network(tensor).reshape(-1,2,2);pred=pred/torch.linalg.vector_norm(pred,dim=-1,keepdim=True).clamp_min(1e-12)
            truth=torch.as_tensor(vy[index].reshape(-1,2,2),dtype=torch.float32)
            losses.extend(((pred-truth)**2).reshape(len(bx),-1).mean(1).numpy().tolist())
    assert abs(stream.node_macro_loss(losses,nodes)-result['training_summary']['best_validation_loss'])<1e-12


def test_vector_neural_streaming_keeps_both_signed_components(tmp_path):
    rng=np.random.default_rng(8);x=rng.normal(size=(40,1,4,3));y=np.stack([x[:,0,-1,:2]+1,x[:,0,-2,:2]-2],axis=1)[:,None]
    meta=metadata(features=3,dimensions=2,kind='VECTOR_UV')
    fitted=stream.fit('GRU',x[:28],y[:28],x[28:],y[28:],['A']*8+['B']*4,meta,tmp_path,
        config=dict(synthetic_only=True,max_epochs=2,min_epochs=1,batch_size=4,hidden_size=8))
    result=stream.load(fitted['artifact']).predict(x[28:])
    assert result.shape==(12,1,2,2)and np.isfinite(result).all()
    assert not np.allclose(np.linalg.norm(result,axis=-1),1.)


@pytest.mark.parametrize('kind,dimensions',[('SCALAR',1),('CIRCULAR',2),('VECTOR_UV',2)])
def test_seasonal_24h_uses_exact_past_target_clock_and_24h_equals_persistence(tmp_path,kind,dimensions):
    rng=np.random.default_rng(24);x=rng.normal(size=(12,1,24,dimensions));meta=metadata(features=dimensions,dimensions=dimensions,horizons=3,kind=kind)
    meta['horizons_minutes']=[60,360,1440]
    if kind=='CIRCULAR':
        angle=np.linspace(350,370,24)*np.pi/180;x[:,:,:,0]=np.sin(angle);x[:,:,:,1]=np.cos(angle)
    y=x[:,:,[0,5,23],:]
    fit=stream.fit('SeasonalNaive',x,y,x,y,['A']*9+['B']*3,meta,tmp_path,config={'synthetic_only':True})
    prediction=stream.load(fit['artifact']).predict(x)
    assert np.allclose(prediction,y,rtol=1e-12,atol=1e-12)
    assert np.allclose(prediction[:,:,2],x[:,:,-1,:],rtol=1e-12,atol=1e-12)
    assert not list(tmp_path.glob('train-scaled-*'))


def test_missing_seasonal_past_window_fails_without_future_substitution(tmp_path):
    x,y,vx,vy=data(20)
    with pytest.raises(ValueError,match='SEASONAL_REFERENCE_NOT_IN_EXACT_PAST_WINDOW'):
        stream.fit('SeasonalNaive',x,y,vx,vy,['A']*31,metadata(),tmp_path,config={'synthetic_only':True})


def test_hgb_matches_frozen_full_fit_and_does_not_duplicate_train_cache(tmp_path):
    from app.ml.fusion import fit_model
    x,y,vx,vy=data(45);meta=metadata();cfg=dict(seed=23,synthetic_only=True,max_epochs=2,min_epochs=1,hidden_size=8)
    streamed=stream.fit('HistGradientBoosting',x,y,vx,vy,['A']*27+['B']*4,meta,tmp_path/'new',parameters={'max_iter':8},config=cfg)
    frozen=fit_model(dict(model_id='HistGradientBoosting',scope='POOLED',parameters={'max_iter':8},config=cfg),x,y,vx,vy,meta,tmp_path/'frozen')
    assert np.allclose(streamed['validation_predictions'],frozen['validation_predictions'],rtol=1e-12,atol=1e-12)
    assert not list((tmp_path/'new').glob('train-scaled-*'))
