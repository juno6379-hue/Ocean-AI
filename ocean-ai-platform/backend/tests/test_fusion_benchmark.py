"""Explicit synthetic packets exercising real adapter lifecycle; no source claims."""
from datetime import datetime,timedelta
from pathlib import Path
from types import SimpleNamespace
import json

import numpy as np
import pytest

from app.services import fusion_benchmark as b
from app.services import fusion_dataset as actual_data


def packet(start,count,kind):
    origins=[start+timedelta(hours=6*i) for i in range(count)];N=3;D=1 if kind=='SCALAR' else 2;F=D+1
    x=np.zeros((count,N,2,F));y=np.zeros((count,N,3,D))
    for o in range(count):
        for n in range(N):
            for lag in range(2):
                phase=(o*13+n*27+lag*2)*np.pi/180
                x[o,n,lag,:D]=[float(o+n+lag)] if D==1 else [np.sin(phase),np.cos(phase)]
                x[o,n,lag,D]=float(o/10+n)
            for h,minutes in enumerate([60,360,1440]):
                phase=(o*13+n*27+2+minutes/60)*np.pi/180
                y[o,n,h]=[float(o+n+1+minutes/6000)] if D==1 else [np.sin(phase),np.cos(phase)]
    return dict(x=x,y=y,seasonal=y.copy(),origin_times=np.array([t.isoformat() for t in origins]),
        target_times=np.array([[(t+timedelta(minutes=h)).isoformat() for h in [60,360,1440]] for t in origins]),
        pair_ids=np.array(['explicit-synthetic-'+start.isoformat()+'-'+str(i) for i in range(count)]))


@pytest.fixture
def setup(tmp_path,monkeypatch):
    def build(kind='SCALAR'):
        root=tmp_path/kind;data_root=root/'data';dataset_id='fusion-'+'1'*24;directory=data_root/dataset_id;directory.mkdir(parents=True)
        D=1 if kind=='SCALAR' else 2;target=['TEMP'] if D==1 else ['SIN','COS'];F=D+1
        graph=b.save_npz(directory/'graph.npz',adjacency=np.ones((3,3))/3,distance_km=np.ones((3,3)))
        packets={'TRAIN':packet(datetime(2024,1,2),8,kind),'VALIDATION':packet(datetime(2025,1,2),7,kind),'TEST':packet(datetime(2026,1,2),6,kind)}
        splits={}
        for split in ('TRAIN','VALIDATION'):
            p=packets[split];splits[split]={'rows':len(p['x']),'coverage':[{'month':'SYNTHETIC_ONLY','qualified':True}],
                'arrays':{'sha256':'a'*64},'membership':{'sha256':b.digest(p['pair_ids'].tolist())}}
        nodes=[dict(station='SYNTHETIC_'+str(i),source='SYNTHETIC_TEST_ONLY',grain={},coordinates={'latitude':33.+i,'longitude':126.+i},coordinate_evidence={'synthetic':True}) for i in range(3)]
        manifest=dict(dataset_id=dataset_id,graph=graph,target_type=kind,nodes=nodes,node_count=3,component_count=D,
            target_components=target,features=[{'key':key,'item':key,'unit':None,'representation':'SYNTHETIC_ONLY'} for key in [*target,'COVARIATE']],
            clock_basis='SYNTHETIC_NATIVE',splits=splits,spec={'lookback_steps':2,'horizons_minutes':[60,360,1440],
                'numeric_direction_convention':'SYNTHETIC_NUMERIC_DEGREES_SIN_COS',
                'window':dict(start='2023-01-01T00:00:00',train_end='2025-01-01T00:00:00',validation_end='2026-01-01T00:00:00',end='2026-07-01T00:00:00')})
        manifest_sha=b.save(directory/'manifest.json',manifest,immutable=True);events=[]
        def load(dataset,split,**options):
            assert dataset==dataset_id and options['expected_manifest_sha256']==manifest_sha
            if split=='TEST':
                assert options.get('allow_test') is True and (directory/'test-release.json').is_file()
            events.append('LOAD_'+split);return {k:v.copy() for k,v in packets[split].items()}
        def release(dataset,**options):
            assert options['expected_manifest_sha256']==manifest_sha
            assert b.sha(options['selector_path'])==options['selector_sha256']
            selector=b.read(options['selector_path']);assert selector['all_candidates_closed'] and selector['test_used'] is False
            assert all(v['status'] in {'SUCCEEDED','BLOCKED','FAILED'} for v in selector['candidate_manifests'].values())
            for value in selector['candidate_manifests'].values():assert b.sha(value['path'])==value['sha256']
            events.append('MATERIALIZE_TEST');value={'split':{'rows':6,'coverage':[{'qualified':True}]},'selector_sha256':options['selector_sha256']}
            b.save(directory/'test-release.json',value,immutable=True);return value
        provider=SimpleNamespace(ROOT=data_root,__file__=actual_data.__file__,load_split=load,materialize_test=release)
        monkeypatch.setattr(b,'data',lambda:provider)
        def reliability(folder,plan,test,predictions,ids,groups,selected,by_node,comparison,selector_sha):
            value={'dataset_manifest_sha256':manifest_sha,'comparison_sha256':comparison['sha256'],'report':{'status':'SYNTHETIC_CONTROLLER_TEST_ONLY'}}
            return b.save(folder/'reliability.json',value,immutable=True)
        monkeypatch.setattr(b,'_reliability',reliability)
        campaign=b.create_campaign(dataset_id,manifest_sha,model_ids=['Persistence'],root=root/'campaigns',data_root=data_root)
        return SimpleNamespace(root=root/'campaigns',data_root=data_root,cid=campaign['campaign_id'],events=events,packets=packets,manifest=manifest)
    return build


@pytest.mark.parametrize('kind',['SCALAR','CIRCULAR','VECTOR'])
def test_real_local_pooled_uni_multi_three_seed_roundtrip_and_typed_chart(setup,kind):
    s=setup(kind);result=b.run_campaign(s.cid,root=s.root)
    assert result['status']=='SUCCEEDED' and result['total_candidates']==12
    assert result['completed_candidates']==12 and result['selection_frozen'] and result['test_evaluated']
    assert s.events.index('MATERIALIZE_TEST')<s.events.index('LOAD_TEST')
    assert set(model['scope'] for model in result['models'])=={'LOCAL','POOLED'}
    assert set(model['feature_set'] for model in result['models'])=={'UNIVARIATE','MULTIVARIATE'}
    assert set(model['seed'] for model in result['models'])==set(b.SEEDS)
    groups={g['group_id']:g for g in result['groups']}
    for values in result['selected_by_node_horizon'].values():
        assert all(len(groups[gid]['model_ids'])==3 for gid in values.values())
    chart=b.compare(s.cid,result['report_sha256'],node_index=1,horizon_hours=6,root=s.root,limit=2)
    assert chart['total_rows']==6 and chart['returned_rows']==2
    assert chart['node_id']=='SYNTHETIC_1' and chart['selection_basis']=='VALIDATION_ONLY'
    assert chart['snapshot_sha256'] and result['dataset']['window']==s.manifest['spec']['window']
    full=b.compare(s.cid,result['report_sha256'],node_index=1,horizon_hours=6,root=s.root)
    assert chart['metrics']==full['metrics']
    assert all(value['samples']==6 for value in chart['metrics'])
    assert all(datetime.fromisoformat(row['target_time'])-datetime.fromisoformat(row['origin_time'])==timedelta(hours=6) for row in chart['rows'])
    if kind=='CIRCULAR':assert 0<=chart['rows'][0]['display_actual']<360
    if kind=='VECTOR':assert len(chart['rows'][0]['display_actual'])==2
    assert str(s.root) not in json.dumps(result)
    assert b.get_reliability(s.cid,root=s.root)['report']['status']=='SYNTHETIC_CONTROLLER_TEST_ONLY'


def test_bounded_pause_has_no_test_access_and_resume_reuses_saved_models(setup,monkeypatch):
    s=setup();first=b.run_campaign(s.cid,root=s.root,max_candidates=1)
    assert first['status']=='PAUSED' and first['completed_candidates']==1 and 'LOAD_TEST' not in s.events
    path=next((s.root/s.cid/'models').glob('*/0/model.fusion'))
    binary=path.read_bytes();mtime=path.stat().st_mtime_ns
    b.run_campaign(s.cid,root=s.root,max_candidates=1)
    assert path.read_bytes()==binary and path.stat().st_mtime_ns==mtime
    second=b.get_campaign(s.cid,root=s.root)
    assert second['completed_candidates']==2 and not second['selection_frozen']
    chart=b.compare(s.cid,second['validation_snapshot_sha256'],split='VALIDATION',root=s.root,node_index=0,horizon_hours=1)
    assert chart['total_rows']==7 and all(v['samples']==7 for v in chart['metrics'])


def test_test_cannot_be_loaded_before_all_candidates_and_selector(setup):
    s=setup();value=b.run_campaign(s.cid,root=s.root,max_candidates=1)
    with pytest.raises(b.FusionBenchmarkError,match='TEST_NOT_READY'):
        b.compare(s.cid,'0'*64,root=s.root)
    assert not value['test_evaluated'] and 'MATERIALIZE_TEST' not in s.events


@pytest.mark.parametrize('part',['target','origin','pair'])
def test_packet_chronology_and_common_population_guards(setup,part):
    s=setup();p={k:v.copy() for k,v in s.packets['TRAIN'].items()}
    if part=='target':p['target_times'][0,0]='2025-01-01T00:00:00'
    if part=='origin':p['origin_times'][0]='2025-01-01T00:00:00'
    if part=='pair':p['pair_ids'][1]=p['pair_ids'][0]
    with pytest.raises(b.FusionBenchmarkError):b.validate_packet(p,s.manifest,'TRAIN')


def test_tampered_saved_artifact_never_silently_retrains(setup):
    s=setup();b.run_campaign(s.cid,root=s.root,max_candidates=1)
    path=next((s.root/s.cid/'models').glob('*/0/model.fusion'));path.write_bytes(path.read_bytes()+b'corrupt')
    with pytest.raises(ValueError):b.run_campaign(s.cid,root=s.root,max_candidates=1)
    assert b.get_campaign(s.cid,root=s.root)['status']=='FAILED' and 'MATERIALIZE_TEST' not in s.events


def test_metric_pagination_and_scope_revision_guards(setup):
    s=setup();value=b.run_campaign(s.cid,root=s.root)
    with pytest.raises(b.FusionBenchmarkError,match='REPORT_STALE'):
        b.compare(s.cid,'1'*64,root=s.root)
    with pytest.raises(b.FusionBenchmarkError,match='SCOPE_INVALID'):
        b.compare(s.cid,value['report_sha256'],root=s.root,node_index=3)
    with pytest.raises(b.FusionBenchmarkError,match='MODELS_INVALID'):
        b.compare(s.cid,value['report_sha256'],model_ids=['unknown'],root=s.root)


def test_config_projected_without_test_or_protocol_metadata(setup):
    s=setup();b.run_campaign(s.cid,root=s.root,max_candidates=1)
    path=next((s.root/s.cid/'models').glob('*/result.json'));r=b.read(path)
    assert r['dataset_id'] and r['dataset_manifest_sha256']
    artifact=r['artifacts'][0];loaded=b.models().load_model(artifact)
    assert loaded.manifest['config']['min_epochs']==30 and loaded.manifest['config']['patience']==20
    assert set(loaded.manifest['spec']['config']) <= {'seed','max_epochs','min_epochs','patience','learning_rate','batch_size','hidden_size','cadence_seconds','horizons_minutes','target_dimensions'}
