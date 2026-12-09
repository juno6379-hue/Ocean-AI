"""Explicit synthetic source fixtures; no operational database or model fitting."""
from datetime import datetime,timedelta
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from app.services import fusion_dataset as d


def spec():
    return dict(schema_version=d.VERSION,nodes=[dict(source='GD_OBS_BU',station='TW_'+str(i),grain={k:None for k in d.base.DEPTH_KEYS})for i in range(3)],target_type='SCALAR',target_item='WATER_TEMP',scalar_items=['WATER_TEMP','SALINITY','AIR_PRES','WIND_SPEED','CURRENT_SPEED'],circular_items=['WIND_DIRECT','CURRENT_DIRECT'],vector_pair=dict(speed='CURRENT_SPEED',direction='CURRENT_DIRECT'),window=d.WINDOW,lookback_steps=24,horizons_minutes=[60,360,1440],origin_stride_minutes=360,seasonal_period_minutes=1440,minimum_months=dict(TRAIN=12,VALIDATION=12,TEST=6),minimum_month_fraction=.5,minimum_origins=dict(TRAIN=60,VALIDATION=30,TEST=30))


def test_typed_target_columns_are_first_and_shared_feature_set():
    s=spec();scalar,_=d.feature_schema(s)
    s.update(target_type='CIRCULAR',target_item='CURRENT_DIRECT');circle,target=d.feature_schema(s)
    assert target==['CURRENT_DIRECT_sin','CURRENT_DIRECT_cos'] and [f['key']for f in circle[:2]]==target
    s.update(target_type='VECTOR');vector,target=d.feature_schema(s)
    assert target==['CURRENT_NUMERIC_X','CURRENT_NUMERIC_Y']
    assert {f['key']for f in scalar}=={f['key']for f in circle}=={f['key']for f in vector}


def test_hourly_angles_wrap_and_vectors_use_exact_native_pairs(tmp_path):
    s=spec();start=datetime(2024,1,1);raw=[]
    for hour in range(4):
        for minute in range(30):
            clock=(start+timedelta(hours=hour,minutes=minute)).isoformat()
            values=dict(WATER_TEMP=10.,SALINITY=30.,AIR_PRES=1000.,WIND_SPEED=5.,WIND_DIRECT=350. if minute%2==0 else 10.,CURRENT_SPEED=2. if minute%2==0 else 4.,CURRENT_DIRECT=0. if minute%2==0 else 90.)
            for item,value in values.items():raw.append(dict(OBS_POST_ID='TW_0',OBS_ITEM_CODE=item,OBS_TIME=clock,OBS_VALUE=str(value),QC_FLAG='',MQC_FLAG=None))
    # Identical native duplicate is harmless; conflicting clock excludes hour 2.
    raw.append(dict(raw[0]));bad=dict(raw[30*7]);bad['OBS_VALUE']='99';raw.append(bad)
    path=tmp_path/'source.parquet';pq.write_table(pa.Table.from_pylist(raw),path)
    choices={item:dict(choice_id=item,station='TW_0',source='GD_OBS_BU',item=item,grain={k:None for k in d.base.DEPTH_KEYS})for item in d.ITEMS}
    node=dict(s['nodes'][0],choices={i:i for i in d.ITEMS})
    stat=path.stat();files=[dict(file_index=0,path=str(path),root=str(tmp_path),source='GD_OBS_BU',station=None,item=None,sha256=d.sha(path),bytes=stat.st_size,mtime_ns=stat.st_mtime_ns,available_start=start.isoformat(),available_end=(start+timedelta(hours=4)).isoformat())]
    arrays,receipt,_=d._prepare_node(node,s,start,start+timedelta(hours=5),{},files,choices,tmp_path)
    assert arrays['times'].tolist()==[(start+timedelta(hours=h)).isoformat()for h in [1,3,4]]
    key=receipt['feature_keys'];row=arrays['values'][0]
    assert abs(row[key.index('WIND_DIRECT_sin')])<1e-12
    assert row[key.index('WIND_DIRECT_cos')]==pytest.approx(np.cos(np.deg2rad(10)))
    assert row[key.index('CURRENT_NUMERIC_X')]==pytest.approx(2.)
    assert row[key.index('CURRENT_NUMERIC_Y')]==pytest.approx(1.)
    assert row[key.index('CURRENT_SPEED')]==pytest.approx(3.)
    assert receipt['policies']['CURRENT_DIRECT']['cadence_fit']=='TRAIN_CLOCKS_ONLY'
    assert receipt['policies']['CURRENT_DIRECT']['minimum_unique_finite_clocks']==30
    with gzip.open(Path(receipt['cache_directory'])/'lineage.json.gz')as stream:lineage=json.load(stream)
    assert lineage['source_qc_literals']['source_qc_raw']==[dict(literal='',rows=len(raw))]
    assert len(lineage['hourly_lineage'])==3


def test_common_population_exact_horizons_no_compression_and_target_first():
    s=spec();start=datetime(2024,1,1);times=[start+timedelta(hours=h)for h in range(24*8)]
    node=[]
    for i in range(3):
        kept=[t for t in times if not(i==1 and t==start+timedelta(hours=73))]
        node.append(dict(times=np.asarray([t.isoformat()for t in kept]),values=np.asarray([[float((t-start).total_seconds()/3600),i]for t in kept])))
    arrays,receipt=d.build_windows(node,['OTHER','WATER_TEMP'],['WATER_TEMP'],s,'TRAIN')
    assert arrays['x'].shape[1:]==(3,24,2) and arrays['y'].shape[1:]==(3,3,1)
    for index,row in enumerate(receipt['membership']):
        origin=datetime.fromisoformat(row['origin_time'])
        assert all(datetime.fromisoformat(t)<=origin for t in row['feature_times']+row['seasonal_times'])
        assert [datetime.fromisoformat(t)-origin for t in row['target_times']]==[timedelta(minutes=h)for h in s['horizons_minutes']]
        assert all(datetime.fromisoformat(t)!=start+timedelta(hours=73)for t in row['feature_times']+row['target_times'])
        assert arrays['x'][index,:, -1,0].tolist()==[0.,1.,2.]
    # All variants change only selected columns, never the shared eligible mask.
    alt,other=d.build_windows(node,['OTHER','WATER_TEMP'],['OTHER'],s,'TRAIN')
    assert np.array_equal(arrays['pair_ids'],alt['pair_ids'])
    assert receipt['coverage']==other['coverage']


def test_months_are_hour_bin_start_not_hour_end():
    s=spec();start=datetime(2024,1,1);times=np.asarray([(start+timedelta(hours=h)).isoformat()for h in range(1,25*24)])
    arrays=[dict(times=times,values=np.ones((len(times),1)))for _ in range(3)]
    _,report=d.build_windows(arrays,['WATER_TEMP'],['WATER_TEMP'],s,'TRAIN')
    jan=next(r for r in report['coverage']if r['month']=='2024-01')
    assert jan['qualified_joint_hours']==len(times)


def test_graph_uses_coordinates_not_invented_grid():
    nodes=[dict(station=str(i),coordinates=dict(latitude=35+i,longitude=125+i))for i in range(3)]
    a,dist=d.graph(nodes)
    assert a.shape==dist.shape==(3,3) and np.array_equal(np.diag(a),np.zeros(3))
    assert np.allclose(a.sum(axis=1),1) and np.allclose(dist,dist.T)


def test_object_arrays_and_changed_immutable_arrays_are_rejected(tmp_path):
    with pytest.raises(d.FusionError,match='OBJECT'):d._npz(tmp_path/'bad.npz',x=np.asarray([dict(a=1)],dtype=object))
    d._npz(tmp_path/'good.npz',x=np.ones((2,3)))
    with pytest.raises(d.FusionError,match='IMMUTABLE'):d._npz(tmp_path/'good.npz',x=np.zeros((2,3)))


def test_test_values_cannot_be_opened_before_selector(tmp_path):
    dataset_id='fusion-'+'a'*24;folder=tmp_path/dataset_id;folder.mkdir();d._write(folder/'manifest.json',dict(splits={}))
    with pytest.raises(d.FusionError,match='TEST_NOT_RELEASED'):
        d.load_split(dataset_id,'TEST',expected_manifest_sha256=d.sha(folder/'manifest.json'),output_root=tmp_path,allow_test=True)


def test_stale_manifest_rejected_before_array_access(tmp_path):
    dataset_id='fusion-'+'b'*24;folder=tmp_path/dataset_id;folder.mkdir();d._write(folder/'manifest.json',dict(splits={}))
    with pytest.raises(d.FusionError,match='MANIFEST_CHANGED'):
        d.load_split(dataset_id,'TRAIN',expected_manifest_sha256='0'*64,output_root=tmp_path)


def test_closed_selector_and_bound_artifact_precede_all_synthetic_test_reads(tmp_path,monkeypatch):
    dataset_id='fusion-'+'c'*24;folder=tmp_path/dataset_id;folder.mkdir();s=spec()
    keys=[f['key']for f in d.feature_schema(s)[0]];start=datetime(2025,12,30);finish=datetime(2026,7,1)
    times=np.asarray([(start+timedelta(hours=h)).isoformat()for h in range(int((finish-start).total_seconds()/3600))])
    arrays=dict(times=times,values=np.ones((len(times),len(keys))));policies={'synthetic':'fixed'};calls=[]
    msha=d._write(folder/'manifest.json',dict(spec=s,node_receipts=[dict(policies=policies)for _ in s['nodes']]))
    monkeypatch.setattr(d.base,'public_catalog',lambda:{})
    monkeypatch.setattr(d.base,'_private_assets',lambda *_:[])
    monkeypatch.setattr(d,'_validate_spec',lambda *_:{})
    def prepared(*args):
        calls.append(args[0]['station']);return arrays,dict(policies=policies,feature_keys=keys),[]
    monkeypatch.setattr(d,'_prepare_node',prepared)
    root=Path('D:/AI_Observation/outputs/fusion-benchmarks');root.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix='isolated-synthetic-selector-',dir=root)as private:
        private=Path(private);result=private/'result.json';artifact=private/'artifact.bin'
        artifact.write_bytes(b'ISOLATED_SYNTHETIC_ARTIFACT_NOT_A_MODEL');rsha=d._write(result,dict(dataset_id=dataset_id,dataset_manifest_sha256=msha,status='SUCCEEDED'))
        psha=d._write(private/'plan.json',dict(candidates=['synthetic']))
        selector=dict(dataset_id=dataset_id,dataset_manifest_sha256=msha,selection_basis='VALIDATION_ONLY',test_used=False,all_candidates_closed=False,plan_sha256=psha,candidate_manifests=dict(synthetic=dict(path=str(result),sha256=rsha,status='SUCCEEDED')),artifacts=dict(synthetic=[dict(path=str(artifact),sha256=d.sha(artifact))]))
        spath=private/'selector.json';ssha=d._write(spath,selector)
        with pytest.raises(d.FusionError,match='NOT_CLOSED'):
            d.materialize_test(dataset_id,expected_manifest_sha256=msha,selector_path=spath,selector_sha256=ssha,output_root=tmp_path)
        assert calls==[]
        selector['all_candidates_closed']=True;selector['artifacts']['synthetic'][0]['sha256']='0'*64;ssha=d._write(spath,selector)
        with pytest.raises(d.FusionError,match='ARTIFACT_CHANGED'):
            d.materialize_test(dataset_id,expected_manifest_sha256=msha,selector_path=spath,selector_sha256=ssha,output_root=tmp_path)
        assert calls==[]
        selector['artifacts']['synthetic'][0]['sha256']=d.sha(artifact);ssha=d._write(spath,selector)
        release=d.materialize_test(dataset_id,expected_manifest_sha256=msha,selector_path=spath,selector_sha256=ssha,output_root=tmp_path)
        assert len(calls)==3 and release['test_used_for_fit_or_selection']is False
        packet=d.load_split(dataset_id,'TEST',expected_manifest_sha256=msha,allow_test=True,output_root=tmp_path)
        assert packet['x'].shape[1:]==(3,24,11)and packet['y'].shape[1:]==(3,3,1)
        with pytest.raises(d.FusionError,match='TEST_NOT_RELEASED'):
            d.load_split(dataset_id,'TEST',expected_manifest_sha256=msha,output_root=tmp_path)
