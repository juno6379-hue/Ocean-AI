"""Synthetic holdout publication provenance; no fixture metrics are actual fits."""
import hashlib
import json
import pytest
from app.scripts import publish_fusion_model_reports as p


def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(value),encoding='utf-8')


@pytest.fixture
def packet(tmp_path):
    root=tmp_path/'holdouts';evidence=tmp_path/'evidence';hid='holdout-'+'a'*24;did='fusion-'+'b'*24
    folder=root/hid;folds=[]
    for index,node in enumerate(['A','B','C']):
        metrics=[dict(candidate_id=f'ridge-{i}',artifact_sha256=hashlib.sha256(f'{node}-{i}'.encode()).hexdigest(),metrics={'per_horizon':[]})for i in range(6)]
        selection={'60':'ridge-0'};selector=folder/f'fold-{index}/selector.json'
        write(selector,dict(heldout_node=node,selected_by_horizon=selection,candidates=[dict(candidate_id=m['candidate_id'],spec={'alpha':1,'feature_set':'UNIVARIATE'})for m in metrics]))
        folds.append(dict(heldout_node=node,heldout_index=index,selector_sha256=p.sha(selector),selected_by_horizon=selection,
            candidate_metrics=metrics,selected_policy_metrics={'per_horizon':[]},comparison={'name':f'fold-{index}/test-predictions.npz','sha256':'f'*64}))
    write(folder/'pretest-closed.json',{'folds':[{k:f[k]for k in ('heldout_node','heldout_index','selector_sha256','selected_by_horizon')}for f in folds]})
    pretest=p.sha(folder/'pretest-closed.json')
    report=dict(dataset_id=did,dataset_manifest_sha256='c'*64,pretest_sha256=pretest,primary_test_release_sha256='d'*64,
        folds=folds,test_reselection=False,protocol={'heldout_train_validation_values_used':False},scope='HELDOUT_FIT_SELECTION_EXCLUDED_OWN_PAST_ALLOWED')
    write(folder/'report.json',report)
    write(root/'actual-pretest-completion.json',{'studies':[dict(dataset_id=did,holdout_id=hid,pretest_sha256=pretest)]})
    proof=dict(status='PASS',holdout_id=hid,report_sha256=p.sha(folder/'report.json'),metrics_verified=True,
        coefficients_verified=True,fits_performed=0,actual_model_reloads=18,artifact_sha256s=sorted(m['artifact_sha256']for f in folds for m in f['candidate_metrics']),
        pretest_sha256=pretest,primary_test_release_sha256='d'*64)
    path=evidence/f'independent-holdout-{hid}.json';write(path,proof)
    case=dict(independently_verified=True,campaign_id='fusion-'+'e'*24,test_release_sha256='d'*64,dataset=dict(dataset_id=did,manifest_sha256='c'*64,
        node_ids=['A','B','C'],target_type='SCALAR',target_components=['WATER_TEMP']))
    return root,evidence,case,proof,path,folder


def test_holdout_publication_is_bound_and_removes_private_prediction_paths(packet):
    root,evidence,case,_,_,_=packet
    value=p.collect_holdouts([case],evidence,holdout_root=root)
    assert len(value)==1 and len(value[0]['folds'])==3
    assert value[0]['review']['fresh_json_coefficient_reloads']==18
    assert all('comparison'not in f and len(f['candidate_definitions'])==6 for f in value[0]['folds'])
    assert 'test-predictions.npz'not in json.dumps(value)


@pytest.mark.parametrize('field,value',[('report_sha256','0'*64),('coefficients_verified',False),('actual_model_reloads',17),('artifact_sha256s',[])])
def test_holdout_proof_requires_all_eighteen_fresh_artifacts_and_same_report(packet,field,value):
    root,evidence,case,proof,path,_=packet;proof[field]=value;write(path,proof)
    with pytest.raises(ValueError,match='INDEPENDENT_BINDING'):p.collect_holdouts([case],evidence,holdout_root=root)


def test_unreviewed_or_unavailable_holdout_never_counts_as_complete(packet):
    root,evidence,case,_,path,_=packet;path.unlink()
    assert p.collect_holdouts([case],evidence,holdout_root=root)==[]
    case['independently_verified']=False
    assert p.collect_holdouts([case],evidence,holdout_root=root/'missing')==[]


def test_posttest_selector_replacement_cannot_rewrite_frozen_holdout_selection(packet):
    root,evidence,case,proof,path,folder=packet
    report=p.read(folder/'report.json');report['folds'][0]['selected_by_horizon']={'60':'ridge-1'}
    write(folder/'report.json',report);proof['report_sha256']=p.sha(folder/'report.json');write(path,proof)
    with pytest.raises(ValueError,match='PRETEST_SELECTOR_CHANGED'):p.collect_holdouts([case],evidence,holdout_root=root)


def test_holdout_cannot_attach_a_different_release_of_the_same_dataset(packet):
    root,evidence,case,_,_,_=packet;case['test_release_sha256']='0'*64
    with pytest.raises(ValueError,match='INDEPENDENT_BINDING'):p.collect_holdouts([case],evidence,holdout_root=root)
