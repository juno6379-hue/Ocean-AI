"""Before-TEST paired direct contrasts of frozen real fusion candidates.

No model is fitted or selected here. Confidence arithmetic intentionally reuses
the frozen paired_confidence implementation; independent oracles are separate.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import uuid

import numpy as np

from app.services import fusion_benchmark as benchmark
from app.services import fusion_reliability as reliability


ROOT = Path('D:/AI_Observation/outputs/fusion-study-20261209/contrasts')
VERSION = 'fusion-direct-contrasts-1'
PLAN_VERSION = 'fusion-direct-contrast-pretest-plan-1'
ID = re.compile(r'fusion-[0-9a-f]{24}')
MARKERS = dict(source='ACTUAL', is_sample=False, development_only=True,
    production_eligible=False, operational_writes=0, model_registry_writes=0,
    final_qc_writes=0, training_queue_writes=0)
PROTOCOL = dict(selection='PREDECLARED_BEFORE_TEST_NO_MODEL_RESELECTION',
    statistic='EQUAL_STATION_MEAN_RMSE_OVER_THREE_FIXED_TRAINED_SEEDS',
    primary_block_days=7, sensitivity_block_days=[3,14], bootstrap_replicates=2000,
    seed=20261209, confidence_level=.95, minimum_nonempty_blocks=8,
    sampling='PAIRED_NONOVERLAPPING_NATIVE_CALENDAR_BLOCKS_ALL_NODES_ALL_FIXED_SEEDS',
    interpretation='POSITIVE_IMPROVEMENT_MEANS_REFERENCE_RMSE_MINUS_CANDIDATE_RMSE',
    skill_definition='ONE_MINUS_CANDIDATE_RMSE_DIVIDED_BY_REFERENCE_RMSE',
    pointwise_interval=True, familywise_error_control_claimed=False,
    mathematics='REUSES_FROZEN_FUSION_RELIABILITY_PAIRED_CONFIDENCE_NOT_AN_INDEPENDENT_ORACLE',
    test_used_for_selection=False, test_reselection=False, physical_approved=False)


class ContrastError(ValueError):
    def __init__(self,code): self.code=code; super().__init__(code)


def _require(ok,code):
    if not ok: raise ContrastError(code)


def _sha(path):
    with Path(path).open('rb') as stream: return hashlib.file_digest(stream,'sha256').hexdigest()


def _read(path): return json.loads(Path(path).read_bytes())
def _binary(value): return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
def _digest(value): return hashlib.sha256(_binary(value)).hexdigest()


def _safe(path,root):
    root=Path(root).absolute(); path=Path(path).absolute()
    _require(path.is_relative_to(root),'CONTRAST_PATH_OUTSIDE_ROOT')
    for part in (root,*reversed(path.parents),path):
        if part.exists():
            _require(not part.is_symlink() and not getattr(part,'is_junction',lambda:False)(),'CONTRAST_REPARSE_REJECTED')
    _require(path.resolve().is_relative_to(root.resolve()),'CONTRAST_PATH_OUTSIDE_ROOT')
    return path


def _write_immutable(path,value,root):
    path=_safe(path,root); path.parent.mkdir(parents=True,exist_ok=True); data=_binary(value)
    if path.exists():
        _require(path.read_bytes()==data,'CONTRAST_IMMUTABLE_RECORD_CHANGED')
    else:
        # Publish closed complete bytes with an exclusive hard link. Unlike
        # POSIX rename/replace, linking never overwrites an existing record.
        temporary=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
        try:
            with temporary.open('xb') as stream:
                stream.write(data);stream.flush();os.fsync(stream.fileno())
            try:os.link(temporary,path)
            except FileExistsError:_require(path.read_bytes()==data,'CONTRAST_IMMUTABLE_RECORD_CHANGED')
        finally:
            if temporary.exists():temporary.unlink()
    return _sha(path)


def _source_hashes():
    backend=Path(__file__).parents[2]
    paths=[Path(__file__),Path(reliability.__file__),backend/'app/scripts/fusion_direct_contrasts.py']
    return {p.relative_to(backend).as_posix():_sha(p) for p in paths}


def _verify_sources(plan):
    _require(_source_hashes()==plan['source_sha256'],'CONTRAST_IMPLEMENTATION_CHANGED')


def _campaign_folder(cid,root):
    _require(isinstance(cid,str) and ID.fullmatch(cid) is not None,'CONTRAST_CAMPAIGN_ID_INVALID')
    root=Path(root or benchmark.ROOT)
    return _safe(root/cid,root)


def _group(plan,*,family,scope,feature_set,alpha=None):
    matches=[s for s in plan['candidates'] if s['family']==family and s['scope']==scope and s['feature_set']==feature_set
             and (alpha is None or s['parameters'].get('alpha')==alpha)]
    _require(len(matches)==3 and sorted(s['seed'] for s in matches)==plan['protocol']['seeds'],'CONTRAST_FIXED_THREE_SEED_GROUP_REQUIRED')
    ids={s['group_id'] for s in matches}
    _require(len(ids)==1,'CONTRAST_GROUP_IDENTITY_AMBIGUOUS')
    return dict(group_id=next(iter(ids)),model_ids=[s['model_id'] for s in sorted(matches,key=lambda s:s['seed'])])


def definitions(plan):
    result=[]
    def add(cid,category,candidate,reference):
        _require(candidate['group_id']!=reference['group_id'],'CONTRAST_IDENTICAL_GROUPS')
        result.append(dict(contrast_id=cid,category=category,candidate_group_id=candidate['group_id'],
            reference_group_id=reference['group_id'],candidate_model_ids=candidate['model_ids'],reference_model_ids=reference['model_ids']))
    for alpha in (.1,1.,10.):
        tag=f'{alpha:g}'
        for scope in ('LOCAL','POOLED'):
            add(f'ridge-alpha-{tag}-{scope.lower()}-multi-vs-uni','MULTIVARIATE_EFFECT',
                _group(plan,family='Ridge',scope=scope,feature_set='MULTIVARIATE',alpha=alpha),
                _group(plan,family='Ridge',scope=scope,feature_set='UNIVARIATE',alpha=alpha))
        for features in ('UNIVARIATE','MULTIVARIATE'):
            add(f'ridge-alpha-{tag}-{features.lower()}-pooled-vs-local','POOLING_EFFECT',
                _group(plan,family='Ridge',scope='POOLED',feature_set=features,alpha=alpha),
                _group(plan,family='Ridge',scope='LOCAL',feature_set=features,alpha=alpha))
    for candidate,reference in (('TemporalGNN','TemporalGRU'),('STGCN','TemporalCNN_NoGraph')):
        for features in ('UNIVARIATE','MULTIVARIATE'):
            add(f'{candidate.lower()}-{features.lower()}-graph-vs-nograph','GRAPH_EFFECT',
                _group(plan,family=candidate,scope='POOLED',feature_set=features),
                _group(plan,family=reference,scope='POOLED',feature_set=features))
    _require(len(result)==16 and len({r['contrast_id'] for r in result})==16,'CONTRAST_DEFINITION_COUNT')
    return result


def _plan(root,expected=None):
    root=Path(root or ROOT); path=_safe(root/'plan.json',root)
    _require(path.is_file(),'CONTRAST_PRETEST_PLAN_NOT_FOUND')
    value=_read(path)
    _require(value['schema_version']==PLAN_VERSION,'CONTRAST_PRETEST_PLAN_VERSION')
    if expected is not None: _require(_sha(path)==expected,'CONTRAST_PLAN_SHA_CHANGED')
    _verify_sources(value)
    return path,value


def freeze(campaign_ids,*,benchmark_root=None,output_root=None):
    """Seal all direct contrasts before *any* selected campaign opens TEST."""
    output_root=Path(output_root or ROOT)
    _require(len(campaign_ids)==5 and len(set(campaign_ids))==5,'CONTRAST_FIVE_PRIMARY_CAMPAIGNS_REQUIRED')
    path=_safe(output_root/'plan.json',output_root)
    if path.exists():
        _,existing=_plan(output_root)
        _require({p['campaign_id'] for p in existing['campaigns']}==set(campaign_ids),'CONTRAST_CAMPAIGN_SET_CHANGED')
        return dict(plan_id=existing['plan_id'],plan_sha256=_sha(path),campaigns=[p['campaign_id'] for p in existing['campaigns']],contrasts_per_campaign=16)
    entries=[]
    for cid in sorted(campaign_ids):
        folder=_campaign_folder(cid,benchmark_root); state=_read(_safe(folder/'status.json',folder)); plan=_read(_safe(folder/'plan.json',folder))
        _require(state.get('test_evaluated') is False and state.get('selection_frozen') is False and not (folder/'selector.json').exists(),'CONTRAST_TEST_ALREADY_OPEN_OR_SELECTOR_FROZEN')
        _require(_sha(folder/'plan.json')==state['plan_sha256'],'CONTRAST_CAMPAIGN_PLAN_CHANGED')
        _require(_sha(folder/'environment.json')==plan['environment_sha256'],'CONTRAST_CAMPAIGN_ENVIRONMENT_CHANGED')
        if 'environment_sha256' in state:_require(state['environment_sha256']==plan['environment_sha256'],'CONTRAST_CAMPAIGN_ENVIRONMENT_CHANGED')
        _require(plan['protocol']['seeds']==[20261209,20261210,20261211],'CONTRAST_SEEDS_CHANGED')
        entries.append(dict(campaign_id=cid,plan_sha256=state['plan_sha256'],environment_sha256=plan['environment_sha256'],
            dataset_id=plan['dataset_id'],dataset_manifest_sha256=plan['dataset_manifest_sha256'],
            metadata={k:plan['metadata'][k] for k in ('node_ids','horizons_minutes','target_components','target_type','clock_basis')},
            fixed_seeds=plan['protocol']['seeds'],contrasts=definitions(plan),
            pretest_observation=dict(status_sha256=_sha(folder/'status.json'),test_evaluated=False,selection_frozen=False,
                completed_candidates=state.get('completed_candidates'),observed_at_utc=datetime.now(timezone.utc).isoformat())))
    body=dict(schema_version=PLAN_VERSION,created_at_utc=datetime.now(timezone.utc).isoformat(),campaigns=entries,
        protocol=PROTOCOL,source_sha256=_source_hashes(),markers=MARKERS,
        model_fits=0,selector_writes=0,test_opened_during_freeze=False,
        limitations=['Direct contrasts apply to these fixed model groups, three code nodes and source-native dataset population.',
            'Graph versus NoGraph removes the complete graph block including learned self/neighbor projections; model capacity differs, so this is a temporal-backbone ablation, not an isolated causal edge effect.',
            'Source units, geographic direction, sensor lifecycle and receive-time causality remain unapproved.',
            'Pointwise intervals do not control the familywise error of all 16 contrasts.'])
    body['plan_id']='fusion-contrasts-'+_digest(body)[:24]
    value=_write_immutable(path,body,output_root)
    for entry in entries:
        folder=_campaign_folder(entry['campaign_id'],benchmark_root);state=_read(folder/'status.json')
        _require(state.get('test_evaluated') is False and not(folder/'selector.json').exists(),'CONTRAST_PRETEST_FREEZE_RACE')
    return dict(plan_id=body['plan_id'],plan_sha256=value,campaigns=[p['campaign_id'] for p in entries],contrasts_per_campaign=16)


def _bound(cid,expected_plan_sha256,expected_report_sha256,benchmark_root,output_root):
    plan_path,plan=_plan(output_root,expected_plan_sha256)
    entries=[e for e in plan['campaigns'] if e['campaign_id']==cid]
    _require(len(entries)==1,'CONTRAST_CAMPAIGN_NOT_PREDECLARED');entry=entries[0]
    folder=_campaign_folder(cid,benchmark_root);state=_read(_safe(folder/'status.json',folder))
    _require(state.get('test_evaluated') is True and state.get('selection_frozen') is True,'CONTRAST_TEST_NOT_READY')
    report_path=_safe(folder/'report.json',folder);report=_read(report_path)
    _require(_sha(report_path)==state['report_sha256']==expected_report_sha256,'CONTRAST_REPORT_STALE_OR_CHANGED')
    _require(_sha(folder/'plan.json')==entry['plan_sha256']==report['plan_sha256'],'CONTRAST_CAMPAIGN_PLAN_CHANGED')
    _require(_sha(folder/'environment.json')==entry['environment_sha256']==report['environment_sha256'],'CONTRAST_CAMPAIGN_ENVIRONMENT_CHANGED')
    for name,value in _read(folder/'environment.json')['source_sha256'].items():
        backend=Path(__file__).parents[2]
        _require(_sha(_safe(backend/name,backend))==value,'CONTRAST_FROZEN_MODEL_SOURCE_CHANGED')
    selector_path=_safe(folder/'selector.json',folder);selector=_read(selector_path)
    _require(_sha(selector_path)==report['selector_sha256'],'CONTRAST_SELECTOR_CHANGED')
    _require(plan_path.stat().st_mtime_ns<=selector_path.stat().st_mtime_ns,'CONTRAST_PLAN_NOT_SEALED_BEFORE_SELECTOR')
    _require(selector['test_used'] is False and selector['all_candidates_closed'] is True and report['test_used_for_selection'] is False,'CONTRAST_TEST_RESELECTION_REJECTED')
    _require(report['dataset_id']==entry['dataset_id'] and report['dataset_manifest_sha256']==entry['dataset_manifest_sha256'],'CONTRAST_DATASET_CHANGED')
    _require(report['selected_by_horizon']==selector['selected_by_horizon'] and report['selected_by_node_horizon']==selector['selected_by_node_horizon'],'CONTRAST_SELECTOR_REPORT_CHANGED')
    comparison_path=_safe(folder/report['comparison']['name'],folder)
    _require(_sha(comparison_path)==report['comparison']['sha256'],'CONTRAST_COMPARISON_CHANGED')
    bplan=_read(folder/'plan.json');data_root=Path(bplan['data_root']);dataset=_safe(data_root/entry['dataset_id'],data_root)
    _require(_sha(dataset/'manifest.json')==entry['dataset_manifest_sha256'],'CONTRAST_DATASET_MANIFEST_CHANGED')
    _require(_sha(dataset/'test-release.json')==report['test_release_sha256'],'CONTRAST_TEST_RELEASE_CHANGED')
    release=_read(dataset/'test-release.json')
    _require(release['selector_sha256']==report['selector_sha256'] and release['dataset_manifest_sha256']==entry['dataset_manifest_sha256'],'CONTRAST_TEST_RELEASE_BINDING_CHANGED')
    return plan,entry,folder,report,comparison_path


def evaluate(campaign_id,*,expected_plan_sha256,expected_report_sha256,benchmark_root=None,output_root=None):
    output_root=Path(output_root or ROOT)
    plan,entry,folder,report,comparison_path=_bound(campaign_id,expected_plan_sha256,expected_report_sha256,benchmark_root,output_root)
    with np.load(comparison_path,allow_pickle=False) as stored:
        arrays={k:stored[k].copy() for k in stored.files}
    actual=arrays['actual'];ids=arrays['model_ids'].tolist();predictions=arrays['predictions'];meta=entry['metadata']
    _require(len(ids)==len(set(ids)) and predictions.shape[0]==len(ids),'CONTRAST_MODEL_POPULATION_INVALID')
    groups={g['group_id']:g for g in report['groups']};rows=[]
    for contrast in entry['contrasts']:
        # Missing/failed fixed candidates are explicit, never replaced by another
        # alpha, lucky seed, graph baseline or TEST-ranked configuration.
        for side in ('candidate','reference'):
            group=groups.get(contrast[side+'_group_id'])
            _require(group and group['status']=='SUCCEEDED' and group['model_ids']==contrast[side+'_model_ids'],'CONTRAST_PREDECLARED_GROUP_INCOMPLETE_OR_CHANGED')
        candidate=np.stack([predictions[ids.index(mid)] for mid in contrast['candidate_model_ids']])
        reference=np.stack([predictions[ids.index(mid)] for mid in contrast['reference_model_ids']])
        for index,station in [(None,'ALL_NODES_MACRO'),*enumerate(meta['node_ids'])]:
            node=slice(None) if index is None else slice(index,index+1)
            for days in (7,3,14):
                # Numerical reuse is explicit, not an independent CI validation.
                record=reliability.paired_confidence(actual[:,node],candidate[:,:,node],reference[:,:,node],arrays['origin_times'],
                    kind=meta['target_type'],block_days=days,n_resamples=2000,seed=20261209,confidence=.95,minimum_blocks=8,aggregation='MACRO')
                for h in record['horizons']:
                    rows.append(dict(contrast_id=contrast['contrast_id'],category=contrast['category'],station=station,
                        candidate_group_id=contrast['candidate_group_id'],reference_group_id=contrast['reference_group_id'],
                        horizon_minutes=meta['horizons_minutes'][h['index']],block_days=days,
                        nonempty_calendar_blocks=record['nonempty_calendar_blocks'],origins=record['original_origins'],fixed_seeds=entry['fixed_seeds'],
                        reference_rmse=h['baseline_rmse'],candidate_rmse=h['rmse'],rmse_improvement=h['rmse_improvement'],
                        skill_vs_reference=h['skill_vs_persistence'],improvement_interval=h['improvement_interval'],skill_interval=h['skill_interval'],
                        interpretation=h['interpretation'],pointwise_interval=True,familywise_error_control_claimed=False))
    result=dict(schema_version=VERSION,campaign_id=campaign_id,report_sha256=expected_report_sha256,
        dataset_id=entry['dataset_id'],dataset_manifest_sha256=entry['dataset_manifest_sha256'],
        contrast_plan_sha256=expected_plan_sha256,plan_sha256=entry['plan_sha256'],environment_sha256=entry['environment_sha256'],
        selector_sha256=report['selector_sha256'],comparison_sha256=report['comparison']['sha256'],
        target_type=meta['target_type'],target_components=meta['target_components'],node_ids=meta['node_ids'],horizons_minutes=meta['horizons_minutes'],
        clock_basis=meta['clock_basis'],contrasts=entry['contrasts'],rows=rows,protocol=PROTOCOL,markers=MARKERS,pretest_frozen=True,
        source_sha256=plan['source_sha256'],model_fits=0,test_reselection=False,
        limitations=plan['limitations'])
    path=output_root/'results'/(campaign_id+'.json');value=_write_immutable(path,result,output_root)
    receipt=dict(campaign_id=campaign_id,result_sha256=value,contrast_plan_sha256=expected_plan_sha256,report_sha256=expected_report_sha256)
    _write_immutable(path.with_suffix('.receipt.json'),receipt,output_root)
    return dict(campaign_id=campaign_id,result_sha256=value,contrast_plan_sha256=expected_plan_sha256,report_sha256=expected_report_sha256,
                rows=len(rows),contrasts=len(entry['contrasts']))


def public_result(campaign_id,*,benchmark_root=None,output_root=None):
    """Read-only current-report-bound aggregate projection. Never computes TEST."""
    output_root=Path(output_root or ROOT);plan_path,plan=_plan(output_root)
    folder=_campaign_folder(campaign_id,benchmark_root);state=_read(_safe(folder/'status.json',folder))
    _bound(campaign_id,_sha(plan_path),state.get('report_sha256'),benchmark_root,output_root)
    path=_safe(output_root/'results'/(campaign_id+'.json'),output_root)
    _require(path.is_file(),'CONTRAST_RESULT_NOT_READY')
    receipt_path=_safe(path.with_suffix('.receipt.json'),output_root)
    _require(receipt_path.is_file(),'CONTRAST_RESULT_NOT_READY')
    receipt=_read(receipt_path)
    _require(receipt.get('result_sha256')==_sha(path) and receipt.get('campaign_id')==campaign_id
        and receipt.get('contrast_plan_sha256')==_sha(plan_path) and receipt.get('report_sha256')==state['report_sha256'],'CONTRAST_RESULT_SHA_CHANGED')
    result=_read(path)
    _require(result['schema_version']==VERSION and result['campaign_id']==campaign_id and result['report_sha256']==state['report_sha256']
        and result['contrast_plan_sha256']==_sha(plan_path) and result['source_sha256']==plan['source_sha256'],'CONTRAST_RESULT_BINDING_CHANGED')
    # Aggregate-only payload: no model coefficients, paths, capabilities or raw rows.
    allowed={'schema_version','campaign_id','report_sha256','dataset_id','dataset_manifest_sha256','contrast_plan_sha256','plan_sha256',
        'environment_sha256','selector_sha256','comparison_sha256','target_type','target_components','node_ids','horizons_minutes','clock_basis',
        'contrasts','rows','protocol','markers','source_sha256','model_fits','test_reselection','limitations','pretest_frozen'}
    _require(set(result)==allowed,'CONTRAST_UNEXPECTED_PUBLIC_FIELDS')
    return dict(result,result_sha256=_sha(path))
