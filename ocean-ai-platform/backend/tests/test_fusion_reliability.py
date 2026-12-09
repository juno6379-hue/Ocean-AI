"""Isolated statistical contracts; these fixture values are not actual results."""
from datetime import datetime, timedelta
import numpy as np
import pytest

from app.services import fusion_reliability as r


def clocks(count=180):
    return [(datetime(2026, 1, 1) + timedelta(days=i)).isoformat(sep=' ') for i in range(count)]


def test_paired_identical_predictions_have_exact_zero_improvement_interval():
    y=np.arange(180.,dtype=float).reshape(180,1,1,1)
    p=y+np.sin(np.arange(180)).reshape(180,1,1,1)
    report=r.paired_confidence(y,p,p,clocks(),n_resamples=200)
    row=report['horizons'][0]
    assert row['rmse_improvement']==0 and row['skill_vs_persistence']==0
    assert row['improvement_interval']['low']==row['improvement_interval']['high']==0
    assert row['interpretation']=='NO_CLEAR_DIFFERENCE_WITHIN_FIXED_TEST'


def test_clear_improvement_is_paired_and_seed_deterministic():
    y=np.zeros((180,2,1,1));p=y+1;base=y+2
    a=r.paired_confidence(y,p,base,clocks(),n_resamples=200)
    b=r.paired_confidence(y,p,base,clocks(),n_resamples=200)
    assert a==b
    row=a['horizons'][0]
    assert row['rmse']==1 and row['baseline_rmse']==2
    assert row['skill_interval']['low']==row['skill_interval']['high']==.5
    assert row['interpretation']=='SUPPORTED_IMPROVEMENT_WITHIN_FIXED_TEST'


def test_fixed_seed_statistic_is_mean_of_rmse_not_ensemble_rmse():
    y=np.zeros((180,1,1,1));p=np.stack([y+1,y-3]);base=y+4
    row=r.paired_confidence(y,p,base,clocks(),n_resamples=200)['horizons'][0]
    assert row['rmse']==2 and row['skill_vs_persistence']==.5


def test_macro_station_weighting_differs_from_pooled_micro_rmse():
    y=np.zeros((180,2,1,1));p=y.copy();p[:,0]=1;p[:,1]=3
    macro=r.paired_confidence(y,p,y+4,clocks(),n_resamples=100)
    micro=r.paired_confidence(y,p,y+4,clocks(),n_resamples=100,aggregation='MICRO')
    assert macro['horizons'][0]['rmse']==2
    assert micro['horizons'][0]['rmse']==pytest.approx(np.sqrt(5))
    assert macro['aggregation']=='MACRO' and micro['aggregation']=='MICRO'


def test_calendar_gap_does_not_become_a_contiguous_block():
    dates=[datetime(2026,1,1),datetime(2026,1,2),datetime(2026,3,1)]
    blocks=r._blocks(dates,7)
    assert [a.tolist() for a in blocks]==[[0,1],[2]]
    y=np.zeros((3,1,1,1));report=r.paired_confidence(y,y+1,y+2,[d.isoformat() for d in dates],n_resamples=100)
    assert report['status']=='INSUFFICIENT_CALENDAR_BLOCKS'
    assert report['horizons'][0]['improvement_interval'] is None


def test_nodes_are_kept_together_and_unequal_block_counts_weight_by_samples():
    loss=np.array([[[[1.]],[[9.]],[[16.]]]])
    blocks=[np.array([0,1]),np.array([2])]
    weights=np.array([[1,1],[2,0],[0,2]])
    result=r._block_rmse(loss,blocks,weights)[:,0]
    np.testing.assert_allclose(result,[np.sqrt(26/3),np.sqrt(5),4])


def circle(degrees):
    theta=np.deg2rad(degrees)
    return np.stack([np.sin(theta),np.cos(theta)],axis=-1)


def test_direction_wrap_crossing_and_vector_signed_bias():
    actual=circle(np.array([[359.],[1.]]))
    pred=circle(np.array([[[1.],[359.]]]))
    m=r._metrics(actual,pred,'CIRCULAR')
    assert m['mae']==pytest.approx(2) and m['bias']==pytest.approx(0,abs=1e-12) and m['r2'] is None
    actual=np.zeros((2,1,2));pred=np.array([[[[1.,0.]], [[-1.,0.]]]])
    m=r._metrics(actual,pred,'VECTOR')
    assert m['rmse']==1 and m['component_bias']==[0,0] and m['vector_bias_norm']==0 and m['bias'] is None


def test_undefined_zero_baseline_skill_is_null():
    y=np.zeros((180,1,1,1))
    row=r.paired_confidence(y,y+1,y,clocks(),n_resamples=200)['horizons'][0]
    assert row['skill_vs_persistence'] is row['skill_interval'] is None


@pytest.mark.parametrize('bad',['nan','order','shape','zero_direction'])
def test_invalid_common_population_is_rejected(bad):
    y=np.ones((180,1,1,1));p=y.copy();base=y+1;dates=clocks()
    kind='SCALAR'
    if bad=='nan':p[0]=np.nan
    elif bad=='order':dates[1]=dates[0]
    elif bad=='shape':p=p[:-1]
    else:y=np.zeros((180,1,1,2));p=y.copy();base=y.copy();kind='CIRCULAR'
    with pytest.raises(ValueError):r.paired_confidence(y,p,base,dates,kind=kind,n_resamples=100)


def test_report_uses_target_month_and_preserves_selection_without_test_reselection():
    origins=clocks();targets=np.asarray([[(r._native(t)+timedelta(days=1)).isoformat(sep=' ')] for t in origins])
    y=np.arange(180.).reshape(180,1,1,1)
    result=r.build_report(y,{'P':y+2,'R':np.stack([y+1,y+1.5,y+.5])},'P',origins,targets,['EXACT_NATIVE'],[1440],
                         [f'pair-{i}' for i in range(180)],selected_by_horizon={'1440':'P'},n_resamples=100)
    assert not result['selection_performed'] and not result['test_reselection']
    assert all(row['validation_selected']==(row['model_key']=='P') for row in result['rows'])
    july=[row for row in result['rows'] if row['period']=='2026-07']
    assert len(july)==0
    january=[row for row in result['rows'] if row['period']=='2026-01' and row['model_key']=='R']
    assert january[0]['origins']==30 and january[0]['seed_replicates']==3
    assert all(row['calendar_basis']=='TARGET_NATIVE_VALID_TIME' for row in result['rows'])


def test_report_rejects_mismatched_exact_target_clock():
    y=np.zeros((180,1,1,1));dates=clocks()
    with pytest.raises(ValueError,match='ORIGIN_TARGET'):
        r.build_report(y,{'P':y},'P',dates,np.array(dates)[:,None],['s'],[60],list(range(180)),n_resamples=100)
