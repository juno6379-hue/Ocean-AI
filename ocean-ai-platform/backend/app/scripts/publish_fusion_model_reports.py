"""Publish verified aggregate fusion results; never copy rows, weights or tokens."""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re

from app.services import fusion_benchmark as benchmark
from app.services import fusion_workspace as workspace


VERSION='fusion-publication-1'
EVIDENCE=Path('D:/AI_Observation/outputs/fusion-study-20261209')
MAX_ROWS=10_000
HOLDOUT_ROOT=Path('D:/AI_Observation/outputs/fusion-station-holdouts')


def sha(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def read(path):return json.loads(Path(path).read_bytes())


def training_times(model):
    nodes=model['training_summary'].get('node_summaries',[])
    def total(*keys):
        values=[next((n['training_summary'][k] for k in keys if n['training_summary'].get(k)is not None),None)for n in nodes]
        return sum(values)if values and all(isinstance(v,(int,float))and not isinstance(v,bool)and v>=0 for v in values)else None
    return dict(candidate_elapsed_seconds=model['elapsed_seconds'],
        fit_call_seconds_sum=total('fit_seconds','training_seconds'),
        epoch_training_wall_seconds_sum=total('training_wall_seconds'))


def reviewed(campaign, evidence, report=None):
    path=Path(evidence)/('independent-fusion-campaign-'+campaign['campaign_id']+'.json')
    if not path.is_file():return None
    proof=read(path)
    if (proof.get('status')!='PASS' or proof.get('campaign_id')!=campaign['campaign_id']
        or proof.get('report_sha256')!=campaign['report_sha256']
        or any(proof.get(k)is not True for k in ('selector_verified','metrics_verified','test_not_used_in_fit'))):
        raise ValueError('FUSION_INDEPENDENT_REVIEW_BINDING_MISMATCH')
    if report is not None:
        artifacts=sorted(a['sha256'] for m in report['models'] for a in m['artifacts'])
        if (proof.get('model_count')!=len(report['models'])
            or proof.get('planned_candidate_count')!=campaign['total_candidates']
            or proof.get('artifact_count')!=len(artifacts)
            or proof.get('actual_fresh_reloads')!=len(artifacts)
            or proof.get('artifact_sha256s')!=artifacts):
            raise ValueError('FUSION_INDEPENDENT_REVIEW_ARTIFACT_COVERAGE_MISMATCH')
    return dict(name=path.name,sha256=sha(path),checks=proof.get('checks'),
                actual_fresh_reloads=proof.get('actual_fresh_reloads'),
                hyperparameter_summary=proof.get('hyperparameter_summary',{}))


def reviewed_confidence(campaign,evidence,reliability_sha256):
    path=Path(evidence)/('independent-fusion-confidence-http-'+campaign['campaign_id']+'.json')
    if not path.is_file():return None
    proof=read(path)
    if (proof.get('status')!='PASS' or proof.get('campaign_id')!=campaign['campaign_id']
        or proof.get('report_sha256')!=campaign['report_sha256']
        or proof.get('reliability_sha256')!=reliability_sha256
        or any(proof.get(k)is not True for k in ('stratified_verified','confidence_verified','contrasts_verified'))):
        raise ValueError('FUSION_CONFIDENCE_REVIEW_BINDING_MISMATCH')
    return dict(name=path.name,sha256=sha(path),checks=proof.get('checks'),
        contrast_result_sha256=proof.get('contrast_result_sha256'),contrast_rows=proof.get('contrast_rows'))


def collect_holdouts(cases,evidence,*,holdout_root=None):
    verified={c['dataset']['dataset_id']:c for c in cases if c['independently_verified']}
    if not verified:return []
    root=Path(holdout_root or HOLDOUT_ROOT);completion=root/'actual-pretest-completion.json'
    if not completion.is_file():return []
    result=[]
    for study in read(completion)['studies']:
        if study['dataset_id']not in verified:continue
        hid=study['holdout_id']
        if not re.fullmatch(r'holdout-[0-9a-f]{24}',hid):raise ValueError('HOLDOUT_PUBLICATION_ID_INVALID')
        folder=root/hid;report_path=folder/'report.json';proof_path=Path(evidence)/('independent-holdout-'+hid+'.json')
        if not report_path.is_file()or not proof_path.is_file():continue
        report=read(report_path);proof=read(proof_path);case=verified[study['dataset_id']]
        artifacts=sorted(m['artifact_sha256']for fold in report['folds']for m in fold['candidate_metrics'])
        if (proof.get('status')!='PASS' or proof.get('holdout_id')!=hid
            or proof.get('report_sha256')!=sha(report_path)
            or any(proof.get(k)is not True for k in ('metrics_verified','coefficients_verified'))
            or proof.get('fits_performed')!=0 or proof.get('actual_model_reloads')!=18
            or len(artifacts)!=18 or proof.get('artifact_sha256s')!=artifacts
            or any(proof.get(k)!=report.get(k)for k in ('pretest_sha256','primary_test_release_sha256'))
            or report['primary_test_release_sha256']!=case.get('test_release_sha256')
            or sha(folder/'pretest-closed.json')!=study['pretest_sha256']or report['pretest_sha256']!=study['pretest_sha256']
            or report['dataset_id']!=study['dataset_id']or report['dataset_manifest_sha256']!=case['dataset']['manifest_sha256']
            or report.get('test_reselection')is not False):
            raise ValueError('HOLDOUT_PUBLICATION_INDEPENDENT_BINDING_MISMATCH')
        folds=[]
        pretest_folds={f['heldout_index']:f for f in read(folder/'pretest-closed.json')['folds']}
        if {f['heldout_node']for f in report['folds']}!=set(case['dataset']['node_ids'])or len(report['folds'])!=3:
            raise ValueError('HOLDOUT_PUBLICATION_NODE_POPULATION_CHANGED')
        for fold in report['folds']:
            frozen=pretest_folds.get(fold['heldout_index'],{})
            if any(frozen.get(k)!=fold.get(k)for k in ('heldout_node','selector_sha256','selected_by_horizon')):
                raise ValueError('HOLDOUT_PUBLICATION_PRETEST_SELECTOR_CHANGED')
            selector=folder/('fold-'+str(fold['heldout_index']))/'selector.json'
            if sha(selector)!=fold['selector_sha256']:raise ValueError('HOLDOUT_PUBLICATION_SELECTOR_CHANGED')
            selected=read(selector)
            if selected['selected_by_horizon']!=fold['selected_by_horizon']or selected['heldout_node']!=fold['heldout_node']:
                raise ValueError('HOLDOUT_PUBLICATION_SELECTOR_CONTEXT_CHANGED')
            public={k:v for k,v in fold.items()if k!='comparison'}
            public['private_prediction_sha256']=fold['comparison']['sha256']
            public['candidate_definitions']=[{k:m[k]for k in ('candidate_id','spec')}for m in selected['candidates']]
            folds.append(public)
        result.append(dict(holdout_id=hid,campaign_id=case['campaign_id'],dataset_id=study['dataset_id'],
            dataset_manifest_sha256=case['dataset']['manifest_sha256'],report_sha256=sha(report_path),
            pretest_sha256=report['pretest_sha256'],primary_test_release_sha256=report['primary_test_release_sha256'],
            target_type=case['dataset']['target_type'],target_components=case['dataset']['target_components'],
            protocol=report['protocol'],scope=report['scope'],folds=folds,physical_approved=False,
            deterministic_seed_variability='NOT_APPLICABLE',test_reselection=False,
            review=dict(name=proof_path.name,sha256=sha(proof_path),checks=proof.get('checks'),
                fresh_json_coefficient_reloads=18,direct_coefficient_replay=True),operational_writes=0))
    return result


def collect(*, root=None, evidence=EVIDENCE):
    output=[];stratified=[];confidence=[];cases=[]
    for summary in benchmark.list_campaigns(root=root)['campaigns']:
        c=benchmark.get_campaign(summary['campaign_id'],root=root)
        case={k:c.get(k)for k in ('campaign_id','status','phase','plan_sha256','environment_sha256','protocol',
            'total_candidates','completed_candidates','failed_candidates','selection_frozen','test_evaluated',
            'report_sha256','current_model_id','training')}
        case['dataset']=c['dataset'];case['independently_verified']=False
        environment=benchmark.folder(c['campaign_id'],root)/'environment.json'
        if sha(environment)!=c['environment_sha256']:raise ValueError('FUSION_PUBLICATION_ENVIRONMENT_CHANGED')
        case['execution_environment']={k:v for k,v in read(environment).items() if k in
            ('python','libraries','cpu_threads','training_only_scaling','source_sha256','models')}
        if c['test_evaluated']:
            proof=reviewed(c,evidence)
            if proof is None:case['review_status']='INDEPENDENT_REVIEW_PENDING_SCORES_NOT_PUBLISHED'
            else:
                directory=benchmark.folder(c['campaign_id'],root)
                report_path=directory/'report.json'
                if sha(report_path)!=c['report_sha256']:raise ValueError('FUSION_PUBLICATION_REPORT_CHANGED')
                report=read(report_path);proof=reviewed(c,evidence,report)
                view=workspace.reliability(c['campaign_id'],root=root);analysis=view['analysis']
                confidence_review=reviewed_confidence(c,evidence,view['reliability_sha256'])
                case['confidence_independent_review']=confidence_review or {'status':'PENDING_NOT_PUBLISHED'}
                if (report['selected_by_node_horizon']!=c['selected_by_node_horizon']
                    or report['selected_by_horizon']!=c['selected_by_horizon']
                    or report['dataset_id']!=c['dataset']['dataset_id']
                    or report['dataset_manifest_sha256']!=c['dataset']['manifest_sha256']):
                    raise ValueError('FUSION_PUBLICATION_CACHED_SELECTION_OR_DATASET_CHANGED')
                case.update(independently_verified=True,review_status='PASS',review=proof,
                    selected_by_horizon=report['selected_by_horizon'],
                    selected_by_node_horizon=report['selected_by_node_horizon'],groups=report['groups'],
                    test_release_sha256=report['test_release_sha256'],
                    selection_metric='TYPED_VALIDATION_MAE_MEAN_OVER_ALL_THREE_PREDECLARED_SEEDS')
                plans={m['model_id']:m for m in read(directory/'plan.json')['candidates']}
                identity=dict(campaign_id=c['campaign_id'],dataset_id=report['dataset_id'],
                    dataset_manifest_sha256=report['dataset_manifest_sha256'],report_sha256=c['report_sha256'],
                    target_type=c['dataset']['target_type'],target_components_json=json.dumps(c['dataset']['target_components']),
                    clock_basis=c['dataset']['clock_basis'],source_units_approved=False,
                    selector_sha256=report['selector_sha256'],comparison_sha256=report['comparison']['sha256'])
                for model in report['models']:
                    spec=plans[model['model_id']]
                    traces=[dict(node_id=n['node_id'],**{k:n['training_summary'].get(k)for k in
                        ('actual_epochs','epochs_completed','epochs_requested','best_epoch','stop_reason',
                         'sufficient_training','sufficiently_trained','converged','fit_seconds','training_seconds')})
                        for n in model['training_summary'].get('node_summaries',[])]
                    for node in model['test']['per_node']:
                        for metric in node['per_horizon']:
                            validation_node=next(n for n in model['validation']['per_node']if n['node_id']==node['node_id'])
                            validation=next(v for v in validation_node['per_horizon']if v['horizon_minutes']==metric['horizon_minutes'])
                            output.append(dict(**identity,model_id=model['model_id'],group_id=spec['group_id'],
                                family=spec['family'],scope=spec['scope'],feature_set=spec['feature_set'],seed=spec['seed'],
                                parameters_json=json.dumps(spec['parameters'],sort_keys=True),station=node['node_id'],
                                horizon_minutes=metric['horizon_minutes'],split='TEST',samples=metric['samples'],
                                validation_samples=validation['samples'],validation_mae=validation['mae'],
                                validation_rmse=validation['rmse'],
                                mae=metric['mae'],rmse=metric['rmse'],bias=metric.get('bias'),r2=metric.get('r2'),
                                component_bias_json=json.dumps(metric.get('component_bias')),
                                unit=metric.get('unit','NATIVE_NUMERIC_UNAPPROVED'),
                                metric_semantics_version=model['test']['metric_semantics_version'],
                                error_definition=metric['error_definition'],bias_definition=metric['bias_definition'],
                                skill_vs_persistence=metric.get('skill_vs_persistence'),
                                validation_selected_group=report['selected_by_node_horizon'][node['node_id']][str(metric['horizon_minutes'])]==spec['group_id'],
                                train_origins=model['train_rows'],validation_origins=model['validation_rows'],
                                fit_nodes_per_artifact=1 if spec['scope']=='LOCAL'else len(c['dataset']['node_ids']),
                                fit_origin_node_pairs_per_artifact=model['train_rows']*(1 if spec['scope']=='LOCAL'else len(c['dataset']['node_ids'])),
                                validation_origin_node_pairs_per_artifact=model['validation_rows']*(1 if spec['scope']=='LOCAL'else len(c['dataset']['node_ids'])),
                                **training_times(model),training_trace_json=json.dumps(traces,sort_keys=True),
                                artifact_sha256s_json=json.dumps([a['sha256']for a in model['artifacts']]),
                                independent_receipt_sha256=proof['sha256']))
                groups={g['group_id']:g for g in report['groups']}
                for row in analysis['rows'] if confidence_review else []:
                    g=groups[row['model_key']]
                    stratified.append(dict(**identity,**row,family=g['family'],scope=g['scope'],
                        feature_set=g['feature_set'],parameters_json=json.dumps(g['parameters'],sort_keys=True)))
                for station,grouped in ([('ALL_NODES_MACRO',analysis['confidence']),*analysis['confidence_by_station'].items()] if confidence_review else []):
                    for group_id,records in grouped.items():
                        g=groups[group_id]
                        for block in records:
                            for h in block['horizons']:
                                ci=h['improvement_interval'];skill=h['skill_interval']
                                confidence.append(dict(**identity,station=station,group_id=group_id,
                                    family=g['family'],scope=g['scope'],feature_set=g['feature_set'],
                                    horizon_minutes=analysis['horizons_minutes'][h['index']],block_days=block['block_days'],
                                    nonempty_blocks=block['nonempty_calendar_blocks'],replicates=block['resamples'],
                                    rmse=h['rmse'],baseline_rmse=h['baseline_rmse'],rmse_improvement=h['rmse_improvement'],
                                    improvement_ci_low=ci['low']if ci else None,improvement_ci_high=ci['high']if ci else None,
                                    skill=h['skill_vs_persistence'],skill_ci_low=skill['low']if skill else None,
                                    skill_ci_high=skill['high']if skill else None,interpretation=h['interpretation'],
                                    fixed_seeds_json=json.dumps(c['protocol']['seeds']),
                                    pointwise_interval=True,familywise_error_control_claimed=False))
        cases.append(case)
    return dict(schema_version=VERSION,as_of=datetime.now(timezone.utc).isoformat(),
        status='PARTIAL_SCOPE_NOT_UNIVERSAL_OR_OPERATIONAL_OPTIMUM',cases=cases,
        requested_campaigns=len(cases),independently_verified_campaigns=sum(c['independently_verified']for c in cases),
        evidence_sha256={p.relative_to(evidence).as_posix():sha(p)for p in sorted(Path(evidence).rglob('*.json'))
                        if p.name.startswith(('independent-','data-code-freeze','fusion-model-implementation'))},
        source='ACTUAL',production_approved=False,operational_writes=0,
        limitations=['Conditional raw numeric conventions; physical source approval remains separate.',
            'Three known nodes and six TEST months do not establish full-year or unseen-station graph performance.',
            'Pointwise block intervals and three fixed seeds do not prove a universal optimum.']),output,stratified,confidence


def csv_parts(docs,stem,rows):
    allowed={'49_FUSION_MODEL_METRICS','49_FUSION_STRATIFIED_METRICS','49_FUSION_MODEL_CONFIDENCE','49_FUSION_DIRECT_CONTRASTS'}
    if stem not in allowed:raise ValueError('FUSION_PUBLICATION_FILENAME_INVALID')
    parts=[]
    for offset in range(0,len(rows),MAX_ROWS):
        name=stem+'.csv' if len(rows)<=MAX_ROWS else f'{stem}_{offset//MAX_ROWS+1:04d}.csv'
        path=Path(docs)/name
        if path.is_symlink()or getattr(path,'is_junction',lambda:False)():raise ValueError('FUSION_PUBLICATION_REPARSE_REJECTED')
        block=rows[offset:offset+MAX_ROWS]
        with path.open('w',encoding='utf-8-sig',newline='')as stream:
            fields=list(dict.fromkeys(key for row in rows for key in row))
            writer=csv.DictWriter(stream,fieldnames=fields,lineterminator='\n');writer.writeheader()
            writer.writerows({k:json.dumps(v,sort_keys=True)if isinstance(v,(dict,list))else v for k,v in row.items()}for row in block)
        parts.append(dict(name=name,rows=len(block),sha256=sha(path)))
    return parts


def publish(repo,*,root=None,evidence=EVIDENCE):
    repo=Path(repo).resolve();docs=repo/'docs'
    if not(docs/'README.md').is_file()or not(repo/'ocean-ai-platform/backend').is_dir():raise ValueError('EXPECTED_OCEAN_AI_REPOSITORY')
    if docs.is_symlink()or getattr(docs,'is_junction',lambda:False)():raise ValueError('FUSION_PUBLICATION_REPARSE_REJECTED')
    summary,models,stratified,confidence=collect(root=root,evidence=evidence)
    holdouts=collect_holdouts(summary['cases'],evidence)
    if holdouts:
        path=docs/'49_FUSION_STATION_HOLDOUT_RESULTS.json'
        if path.is_symlink()or getattr(path,'is_junction',lambda:False)():raise ValueError('FUSION_PUBLICATION_REPARSE_REJECTED')
        payload=dict(schema_version='fusion-verified-station-holdout-publication-1',studies=holdouts,
            verified_studies=len(holdouts),folds=3*len(holdouts),actual_ridge_fits=18*len(holdouts),
            source='ACTUAL',operational_writes=0,production_approved=False,
            limitation='THREE_REPEATED_SOURCE_NODES_WITH_OWN_PAST_INPUT_AND_SHARED_AVAILABILITY_MASK_NOT_UNSEEN_GEOGRAPHY')
        path.write_text(json.dumps(payload,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8',newline='\n')
        summary['station_holdout_results']=dict(name=path.name,sha256=sha(path),verified_studies=len(holdouts),folds=3*len(holdouts))
    if (Path(evidence)/'contrasts/plan.json').is_file():
        from app.services import fusion_contrasts
        plan_path,plan=fusion_contrasts._plan(Path(evidence)/'contrasts')
        def public_strings(value):
            if isinstance(value,dict):return all(public_strings(k)and public_strings(v)for k,v in value.items())
            if isinstance(value,list):return all(map(public_strings,value))
            if isinstance(value,str):return not any(x in value for x in ('D:\\','C:\\','D:/','C:/','prediction-lab-','sk-proj-'))
            return True
        if not public_strings(plan):raise ValueError('FUSION_CONTRAST_PLAN_PRIVATE_FIELD_REJECTED')
        path=docs/'49_FUSION_DIRECT_CONTRAST_PLAN.json'
        if path.is_symlink()or getattr(path,'is_junction',lambda:False)():raise ValueError('FUSION_PUBLICATION_REPARSE_REJECTED')
        path.write_bytes(plan_path.read_bytes())
        summary['contrast_pretest_plan']=dict(name=path.name,sha256=sha(path),plan_id=plan['plan_id'])
    direct=[]
    for case in summary['cases']:
        proof=case.get('confidence_independent_review',{})
        if not case['independently_verified'] or not proof.get('contrast_result_sha256'):continue
        value=workspace.contrasts(case['campaign_id'],root=root,output_root=Path(evidence)/'contrasts')
        if (value['result_sha256']!=proof['contrast_result_sha256'] or len(value['rows'])!=proof['contrast_rows']
            or value['report_sha256']!=case['report_sha256']):raise ValueError('FUSION_DIRECT_CONTRAST_REVIEW_CHANGED')
        case['direct_contrasts']=dict(result_sha256=value['result_sha256'],contrast_plan_sha256=value['contrast_plan_sha256'],
            definitions=value['contrasts'],rows=len(value['rows']))
        for row in value['rows']:
            direct.append(dict(campaign_id=case['campaign_id'],dataset_id=value['dataset_id'],
                dataset_manifest_sha256=value['dataset_manifest_sha256'],report_sha256=value['report_sha256'],
                contrast_plan_sha256=value['contrast_plan_sha256'],result_sha256=value['result_sha256'],
                target_type=value['target_type'],target_components_json=json.dumps(value['target_components']),
                clock_basis=value['clock_basis'],source_units_approved=False,**row))
    if (Path(evidence)/'readiness-reconciliation.json').is_file():
        readiness=workspace.reconciliation(data_root=evidence)
        readiness_path=docs/'49_FUSION_INPUT_READINESS.json'
        if readiness_path.is_symlink()or getattr(readiness_path,'is_junction',lambda:False)():
            raise ValueError('FUSION_PUBLICATION_REPARSE_REJECTED')
        readiness_path.write_text(json.dumps(readiness,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8',newline='\n')
        summary['input_readiness']=dict(name=readiness_path.name,sha256=sha(readiness_path),
            station_entities=readiness['station_entity_count'],classification_counts=readiness['classification_counts'])
    summary['csv_files']={stem:csv_parts(docs,stem,rows)for stem,rows in [
        ('49_FUSION_MODEL_METRICS',models),('49_FUSION_STRATIFIED_METRICS',stratified),('49_FUSION_MODEL_CONFIDENCE',confidence),
        ('49_FUSION_DIRECT_CONTRASTS',direct)]}
    summary['metric_rows']=len(models);summary['stratified_rows']=len(stratified);summary['confidence_rows']=len(confidence)
    summary['direct_contrast_rows']=len(direct)
    (docs/'49_FUSION_MODEL_PROGRESS.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8',newline='\n')
    current=read(docs/'current_status.json');current['fusion_typed_spatial_comparison']=summary
    current['scope']='repository docs/01 through docs/49 plus operations recovery appendix85'
    current['as_of']=summary['as_of']
    (docs/'current_status.json').write_text(json.dumps(current,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8',newline='\n')
    return summary


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo',type=Path,default=Path(__file__).resolve().parents[4])
    parser.add_argument('--root',type=Path)
    parser.add_argument('--evidence',type=Path,default=EVIDENCE)
    args=parser.parse_args();summary=publish(args.repo,root=args.root,evidence=args.evidence)
    print(json.dumps({k:summary[k]for k in ('requested_campaigns','independently_verified_campaigns','metric_rows','confidence_rows')}))


if __name__=='__main__':main()
