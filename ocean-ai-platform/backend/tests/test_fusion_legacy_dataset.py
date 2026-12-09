"""Synthetic cached annual fixtures, separate from all actual model runs."""
import numpy as np
import pytest
from app.services import fusion_legacy_dataset as d


def test_streamed_prefix_omits_test_boundary_values(tmp_path):
    path=tmp_path/'annual.npz';means=np.arange(20,dtype=np.float64).reshape(5,4);means[-1]=999999
    np.savez_compressed(path,hour_end_serial=np.arange(10,15),means=means)
    serial,values=d.pretest_array(path,14,2)
    assert serial.tolist()==[10,11,12,13]and values.tolist()==[2,6,10,14]
    assert 999999 not in values


def test_object_array_header_is_rejected_without_unpickling(tmp_path):
    path=tmp_path/'bad.npz';np.savez_compressed(path,hour_end_serial=np.arange(2),means=np.asarray([[{},{}],[{},{}]],dtype=object))
    with pytest.raises(d.data.FusionError,match='SCHEMA_INVALID'):d.pretest_array(path,2,0)


@pytest.fixture
def source(tmp_path,monkeypatch):
    root=tmp_path/'legacy';root.mkdir();archives=root/'arrays';archives.mkdir();raw=root/'raw';raw.mkdir()
    monkeypatch.setattr(d.old,'_verified_plan',lambda _:None)
    station='DT_0027';item='TIDE_LEVEL_OTT';target=d.old.TIDES.index(item);receipts=[]
    p=dict(train_start='2003-01-01 00:00:00',train_end='2016-01-01 00:00:00',validation_end='2017-01-01 00:00:00',test_origin_end='2020-01-01 00:00:00',target_tail_end='2020-01-31 00:00:00',min_month_coverage=.8)
    for year in range(2003,2017):
        first=d.old._serial(str(year)+'-01-01 00:00:00')+1;last=d.old._serial(str(year+1)+'-01-01 00:00:00')+1
        serial=np.arange(first,last);means=np.full((len(serial),7),np.nan);means[:,target]=np.sin(serial/24)
        if year==2016:means[-1,target]=999999
        path=archives/(str(year)+'.npz');np.savez_compressed(path,hour_end_serial=serial,means=means)
        original=raw/(str(year)+'.txt');original.write_text('SYNTHETIC_SOURCE_NOT_OBSERVATIONS',encoding='utf-8');st=original.stat()
        r=dict(year=year,station_code=station,channel_names=d.old.TIDES,arrays=dict(path=str(path),sha256=d.data.sha(path)),source=dict(relative=original.name,bytes=st.st_size,mtime_ns=st.st_mtime_ns,sha256=d.data.sha(original)))
        r['receipt_sha256']=d.old.digest(r);receipts.append(r)
    plan=dict(plan_sha256='a'*64,policy=p,source_root=str(raw));d.data._write(root/'active-data-plan.json',plan)
    saved=dict(plan_sha256='a'*64,summary=dict(readiness_status='UNIVARIATE_ONLY_SEPARATE_STUDY_REQUIRED',item_code=item,target_array_index=target),receipts=receipts)
    d.data._write(root/'station-DT_0027-private.json',saved)
    return root,archives,station


def test_target_only_recovery_keeps_covariate_nan_and_purges_all_targets(source,tmp_path):
    root,_,station=source;result=d.prepare_station(station,legacy_root=root,output_root=tmp_path/'out');m=result['manifest']
    assert m['status']=='READY_TRAIN_VALIDATION'and m['effective_target_fit_months']>=120
    assert m['qualified_source_train_months']==156 and m['node_count']==1
    assert not m['test_values_decoded']and not m['test_packet_written']
    assert m['original_multivariate_status_preserved']=='UNIVARIATE_ONLY_SEPARATE_STUDY_REQUIRED'
    for split,part in m['splits'].items():
        directory=tmp_path/'out'/result['dataset_id']/split
        with np.load(directory/part['arrays']['name'],allow_pickle=False)as packet:
            assert packet['x'].shape[1:]==(1,168,1)and packet['y'].shape[1:]==(1,3,1)
            assert 999999 not in packet['x']and 999999 not in packet['y']
            assert np.isfinite(packet['x']).all()and np.isfinite(packet['y']).all()
            end='2016-01-01 00:00:00'if split=='TRAIN'else'2017-01-01 00:00:00'
            assert max(packet['target_times'].reshape(-1))<end


def test_cache_tampering_blocks_before_any_dataset_publication(source,tmp_path):
    root,archives,station=source
    with (archives/'2003.npz').open('ab')as stream:stream.write(b'tamper')
    with pytest.raises(d.data.FusionError,match='CACHE_SHA_CHANGED'):
        d.prepare_station(station,legacy_root=root,output_root=tmp_path/'out')
    assert not(tmp_path/'out').exists()
