"""Independent sums-of-squares oracle for ragged calendar resampling."""
from datetime import datetime,timedelta
import numpy as np
import pytest

from app.services import fusion_expansion_reliability as r


def dataset(kind='SCALAR'):
    times=[];nodes=[]
    for day in range(84):
        for node in ['A','B']:
            if node=='B'and day%3==0:continue
            times.append(datetime(2026,1,1)+timedelta(days=day));nodes.append(node)
    D=1 if kind=='SCALAR'else 2
    actual=np.zeros((len(times),1,1,D));prediction=np.zeros((2,*actual.shape));baseline=np.zeros_like(actual)
    if kind=='CIRCULAR':
        actual[...,1]=1;baseline[...,0]=np.sin(np.deg2rad(20));baseline[...,1]=np.cos(np.deg2rad(20))
        for seed in range(2):prediction[seed,...,0]=np.sin(np.deg2rad(5+seed));prediction[seed,...,1]=np.cos(np.deg2rad(5+seed))
    else:
        baseline[:]=2
        prediction[0,...]=1;prediction[1,...]=.5
        for i,node in enumerate(nodes):
            if node=='B':prediction[:,i]*=2
    origins=np.array([t.isoformat()for t in times]);targets=np.array([[(t+timedelta(hours=1)).isoformat()]for t in times]);pairs=np.array(['p'+str(i)for i in range(len(times))])
    return actual,{'base':baseline,'m':prediction},origins,targets,np.asarray(nodes),pairs


@pytest.mark.parametrize('kind',['SCALAR','CIRCULAR','VECTOR'])
def test_ragged_node_macro_and_paired_calendar_ci_match_independent_weight_oracle(kind):
    actual,pred,origins,targets,nodes,pairs=dataset(kind)
    result=r.build_report(actual,pred,'base',origins,targets,nodes,[60],pairs,kind=kind,
                          selected_by_horizon={'60':'m'},selected_by_station_horizon={n:{'60':'m'}for n in ['A','B']},n_resamples=100)
    primary=next(v for v in result['node_macro_intervals']if v['group_id']=='m'and v['block_days']==7)
    if kind=='CIRCULAR':error=np.rad2deg(np.arctan2(pred['m'][...,0],pred['m'][...,1]))[:,:,0,0]
    elif kind=='VECTOR':error=np.linalg.norm(pred['m']-actual[None],axis=-1)[:,:,0,0]
    else:error=(pred['m']-actual[None])[...,0][:,:,0,0]
    squared=error**2
    point=np.mean([np.sqrt(squared[:,nodes==n].mean(axis=1)).mean()for n in ['A','B']])
    assert primary['rmse']==pytest.approx(point,abs=1e-12)
    blocks=np.asarray([datetime.fromisoformat(t).toordinal()//7 for t in origins]);unique=np.unique(blocks)
    rng=np.random.default_rng(20261209);values=[]
    for _ in range(100):
        draw=rng.choice(unique,size=len(unique),replace=True)
        weights=np.asarray([sum(t==b for b in draw)for t in blocks])
        if any(weights[nodes==n].sum()==0 for n in ['A','B']):continue
        values.append(np.mean([np.sqrt((squared[:,nodes==n]*weights[nodes==n]).sum(axis=1)/weights[nodes==n].sum()).mean()for n in ['A','B']]))
    assert primary['rmse_ci']==pytest.approx(np.quantile(values,[.025,.975]),abs=1e-12)
    assert primary['nodes']==2 and primary['seed_replicates']==2
    assert result['per_node']['A']['schema_version']=='fusion-paired-calendar-block-reliability-1'


def test_repeated_global_origins_allowed_but_duplicate_origin_within_node_rejected():
    actual,pred,origins,targets,nodes,pairs=dataset()
    origins[1]=origins[0];targets[1]=targets[0]
    with pytest.raises(ValueError,match='NODE_ORIGIN'):r.build_report(actual,pred,'base',origins,targets,nodes,[60],pairs,n_resamples=100)


def test_incomplete_block_support_is_not_reported_as_available_ci():
    actual,pred,origins,targets,nodes,pairs=dataset()
    take=np.arange(10)
    result=r.build_report(actual[take],{k:(v[:,take]if v.ndim==5 else v[take])for k,v in pred.items()},'base',origins[take],targets[take],nodes[take],[60],pairs[take],n_resamples=100)
    assert all(v['status']=='INSUFFICIENT_CALENDAR_BLOCKS'and v['rmse_ci']is None for v in result['node_macro_intervals'])
