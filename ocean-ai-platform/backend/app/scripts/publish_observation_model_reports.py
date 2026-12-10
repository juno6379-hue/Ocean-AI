"""Publish aggregate evidence and metrics into repository docs; no Git or raw data.

Completed TEST scores require a matching independent verification receipt. The
worker's complete private reports, predictions and weights stay outside Git.
"""
from __future__ import annotations

import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import numpy as np

from app.services import all_observation_benchmark as benchmark
from app.services import all_observation_data as data
from app.core import publication_io


VERSION='all-observation-publication-1'
MAX_CSV_ROWS=10_000


def sha(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def independent_receipt(job,campaign_id,evidence_root):
    path=Path(evidence_root)/('independent-actual-model-validation-'+job['job_id']+'.json')
    if not path.is_file():raise ValueError('INDEPENDENT_TEST_VERIFICATION_RECEIPT_REQUIRED:'+job['job_id'])
    receipt=json.loads(path.read_bytes())
    if (receipt.get('status')!='PASS_ACTUAL_FULL_FROZEN_MODEL_AND_TEST_REVALIDATION'
        or receipt.get('campaign_id')!=campaign_id or receipt.get('job_id')!=job['job_id']
        or receipt.get('test_opened') is not True or receipt.get('selector_verified') is not True
        or receipt.get('whole_report_sha256')!=job['report_sha256']):
        raise ValueError('INDEPENDENT_TEST_VERIFICATION_BINDING_MISMATCH:'+job['job_id'])
    models={row['candidate_id']:row['artifact_sha256'] for row in receipt['models']}
    expected={row['model_id']:row['artifact_sha256'] for row in job['models'] if row['status']=='SUCCEEDED'}
    if models!=expected:raise ValueError('INDEPENDENT_MODEL_ARTIFACT_BINDING_MISMATCH:'+job['job_id'])
    return dict(file=path.name,sha256=sha(path),checks=receipt['checks'])


def collect(campaign,inventory,evidence_root):
    rows=[];selections=[];verified={};pending=[]
    for job in campaign['jobs']:
        if not job['test_evaluated']:continue
        if not (Path(evidence_root)/('independent-actual-model-validation-'+job['job_id']+'.json')).is_file():
            pending.append(dict(job_id=job['job_id'],source=job['source'],station=job['station'],item=job['item'],
                                report_sha256=job['report_sha256'],reason='INDEPENDENT_REVIEW_PENDING_SCORES_NOT_PUBLISHED'))
            continue
        proof=independent_receipt(job,campaign['campaign_id'],evidence_root);verified[job['job_id']]=proof
        for model in job['models']:
            if model['status']!='SUCCEEDED':continue
            learning=model.get('training_summary',{})
            for metric in model['test']['per_horizon']:
                minutes=metric['horizon_minutes'];selected=job['selected_by_horizon'].get(str(minutes))==model['model_id']
                row=dict(campaign_id=campaign['campaign_id'],job_id=job['job_id'],source=job['source'],
                    station=job['station'],item=job['item'],grain_json=json.dumps(job['grain'],sort_keys=True),
                    model_id=model['model_id'],family=model['family'],horizon_hours=minutes/60,
                    train_start=job['window']['start'],train_end=job['window']['train_end'],
                    validation_end=job['window']['validation_end'],test_end_exclusive=job['window']['end'],
                    train_windows=job['split_counts']['TRAIN'],validation_windows=job['split_counts']['VALIDATION'],
                    test_windows=metric['count'],split='TEST',metric_population='FULL_FIXED_CHANNEL_TEST',
                    actual_train_origin_first=job.get('actual_train_origin_first'),actual_train_origin_last=job.get('actual_train_origin_last'),
                    actual_train_target_first=job.get('actual_train_target_first'),actual_train_target_last=job.get('actual_train_target_last'),
                    actual_train_origin_months=job.get('actual_train_origin_months'),
                    coverage_qualified_train_months=sum(row.get('qualified') is True for row in job.get('split_coverage',{}).get('TRAIN',[])),
                    mae=metric['mae'],rmse=metric['rmse'],bias=metric['bias'],
                    r2=metric['r2'],skill_vs_persistence=metric['skill_vs_persistence'],
                    validation_selected=selected,parameters_json=json.dumps(model['parameters'],sort_keys=True),
                    training_seconds=model.get('elapsed_seconds'),actual_epochs=learning.get('actual_epochs'),
                    best_epoch=learning.get('best_epoch'),stop_reason=learning.get('stop_reason'),
                    sufficient_training=learning.get('sufficient_training'),unit_approved=False,
                    artifact_sha256=model['artifact_sha256'],report_sha256=job['report_sha256'],
                    comparison_sha256=job['comparison_sha256'],independent_receipt_sha256=proof['sha256'])
                rows.append(row)
                if selected:selections.append(row)
    evidence={p.name:sha(p) for p in sorted(Path(evidence_root).glob('*.json'))
              if p.name.startswith(('independent-','typed-vector-','actual-eager-','benchmark-implementation','data-code-','io-cache-'))}
    item_counts=Counter(j['item'] for j in campaign['jobs'])
    summary=dict(schema_version=VERSION,as_of=datetime.now(timezone.utc).isoformat(),campaign_id=campaign['campaign_id'],
        status='PARTIAL_SCOPE_COMPLETED_REQUIRES_BLOCKER_RESOLUTION' if campaign['phase']=='COMPLETE' else 'IN_PROGRESS_NOT_ALL_ITEMS_OPTIMIZED',inventory_sha256=inventory['inventory_sha256'],
        inventory_scope=inventory['inventory_scope'],additional_source_scopes=inventory['additional_source_scopes'],
        inventory=inventory['summary'],study_policy=inventory['study_policy'],protocol=campaign['protocol'],
        protocol_sha256=campaign['protocol_sha256'],environment_sha256=campaign['environment_sha256'],
        plan_sha256=campaign['plan_sha256'],progress={k:campaign[k] for k in
            ('status','phase','total_jobs','completed_jobs','blocked_jobs','failed_jobs','total_candidates','completed_candidates','failed_candidates')},
        item_channel_counts=dict(item_counts),independently_verified_test_channels=verified,pending_independent_review=pending,
        validation_selected_test_metrics=selections,evidence_sha256=evidence,
        optimality_claim=False,operational_writes=0,production_approved=False,derived_aggregates_only=True,
        evaluation_kind='RETROSPECTIVE_NATIVE_NUMERIC_DEVELOPMENT',
        limitations=['Per-channel univariate fixed-candidate comparison; not a universal or operational optimum.',
            'Unknown physical units, sensor validity and available-at causality remain unapproved.',
            'TEST January through June covers six complete months, not a full annual/extreme-event benchmark.',
            'Prior exposure is not exhaustively proven absent; July 1–9 is excluded.',
            'MAX_EPOCHS does not prove convergence; one seed has no seed-variance estimate.',
            'Anomaly/QC optimum and unsupported representations require additional evidence and evaluation.'])
    return summary,rows


def attach_training_bounds(campaign,root=None):
    for job in campaign['jobs']:
        if not job['test_evaluated']:continue
        folder=benchmark._folder(campaign['campaign_id'],root)/job['job_id']
        if sha(folder/'report.json')!=job['report_sha256']:raise ValueError('PUBLICATION_REPORT_CHANGED')
        report=json.loads((folder/'report.json').read_bytes())
        fields=('choice_id','source','station','item','grain','unit','clock_basis','representation')
        if (any(report['choice'].get(key)!=job.get(key) for key in fields) or report['window']!=job['window']
            or report['selected_by_horizon']!=job['selected_by_horizon'] or report['split_counts']!=job['split_counts']
            or report['split_coverage']!=job['split_coverage'] or report['comparison']['sha256']!=job['comparison_sha256']):
            raise ValueError('PUBLICATION_CACHED_REPORT_CONTEXT_MISMATCH')
        authoritative={row['candidate_id']:benchmark._public_model(row) for row in report['candidates']}
        cached={row['model_id']:row for row in job['models'] if row['status']=='SUCCEEDED'}
        if authoritative!=cached:raise ValueError('PUBLICATION_CACHED_REPORT_MODEL_OR_METRICS_MISMATCH')
        if sha(folder/'selector.json')!=report['selector_sha256']:raise ValueError('PUBLICATION_SELECTOR_CHANGED')
        selector=json.loads((folder/'selector.json').read_bytes())
        if selector['selected_by_horizon']!=report['selected_by_horizon'] or selector['test_used'] is not False:raise ValueError('PUBLICATION_SELECTOR_BINDING_MISMATCH')
        if report['pretest_snapshot_sha256']!=job['validation_snapshot_sha256']:raise ValueError('PUBLICATION_PRETEST_BINDING_MISMATCH')
        directory=folder/'pretest'
        if sha(directory/'snapshot.json')!=job['validation_snapshot_sha256']:raise ValueError('PUBLICATION_TRAIN_SNAPSHOT_CHANGED')
        snapshot=json.loads((directory/'snapshot.json').read_bytes())
        descriptor=snapshot['splits']['TRAIN']['membership'];name=descriptor['name']
        if Path(name).name!=name or sha(directory/name)!=descriptor['sha256']:raise ValueError('PUBLICATION_TRAIN_MEMBERSHIP_CHANGED')
        rows=json.loads((directory/name).read_bytes())['rows']
        if len(rows)!=job['split_counts']['TRAIN']:raise ValueError('PUBLICATION_TRAIN_COUNT_MISMATCH')
        origins=[row['origin_time'] for row in rows];targets=[t for row in rows for t in row['target_times']]
        job.update(actual_train_origin_first=min(origins),actual_train_origin_last=max(origins),
            actual_train_target_first=min(targets),actual_train_target_last=max(targets),
            actual_train_origin_months=len({t[:7] for t in origins}))


def monthly_metrics(actual,prediction,persistence):
    error=prediction-actual;rmse=float(np.sqrt(np.mean(error**2)));reference=float(np.sqrt(np.mean((persistence-actual)**2)))
    variance=float(np.sum((actual-actual.mean())**2))
    return dict(samples=len(actual),mae=float(np.abs(error).mean()),rmse=rmse,bias=float(error.mean()),
                r2=float(1-np.sum(error**2)/variance) if variance else None,
                skill_vs_persistence=1-rmse/reference if reference else None)


def calendar_rows(campaign,summary,root=None):
    result=[]
    for job in campaign['jobs']:
        if job['job_id'] not in summary['independently_verified_test_channels']:continue
        directory=benchmark._folder(campaign['campaign_id'],root)/job['job_id']
        if sha(directory/'report.json')!=job['report_sha256']:raise ValueError('PUBLICATION_REPORT_CHANGED')
        report=json.loads((directory/'report.json').read_bytes());descriptor=report['comparison'];name=descriptor['name']
        if Path(name).name!=name or sha(directory/name)!=descriptor['sha256']:raise ValueError('PUBLICATION_COMPARISON_CHANGED')
        with np.load(directory/name,allow_pickle=False) as datafile:
            actual=datafile['actual'];predictions=datafile['predictions'];target_times=datafile['target_times']
        candidates=report['candidates'];horizons=report['protocol']['horizons_minutes']
        if (actual.shape!=(report['split_counts']['TEST'],len(horizons))
            or predictions.shape!=(len(actual),len(candidates),len(horizons)) or target_times.shape!=actual.shape
            or not np.isfinite(actual).all() or not np.isfinite(predictions).all()):raise ValueError('PUBLICATION_COMMON_AXES_INVALID')
        baseline=next(i for i,c in enumerate(candidates) if c['family']=='Persistence')
        for h,minutes in enumerate(horizons):
            months=np.asarray([str(t)[:7] for t in target_times[:,h]])
            for month in sorted(set(months.tolist())):
                mask=months==month
                for i,model in enumerate(candidates):
                    result.append(dict(campaign_id=campaign['campaign_id'],job_id=job['job_id'],source=job['source'],
                        station=job['station'],item=job['item'],grain_json=json.dumps(job['grain'],sort_keys=True),
                        split='TEST',calendar_basis='TARGET_VALID_TIME',period=month,horizon_hours=minutes/60,
                        model_id=model['candidate_id'],family=model['family'],
                        validation_selected=job['selected_by_horizon'].get(str(minutes))==model['candidate_id'],
                        month_specific_selection=False,**monthly_metrics(actual[mask,h],predictions[mask,i,h],predictions[mask,baseline,h]),
                        report_sha256=job['report_sha256'],comparison_sha256=descriptor['sha256'],unit_approved=False))
    return result


def write_csv_parts(docs,basename,rows):
    """Bound GitHub file size; LF bytes retain their SHA after Git text handling."""
    if basename not in {'48_ALL_OBSERVATION_MODEL_METRICS.csv','48_ALL_OBSERVATION_MONTHLY_METRICS.csv'}:
        raise ValueError('PUBLICATION_CSV_BASENAME_INVALID')
    if not rows:return []
    stem=Path(basename).stem;parts=[]
    for offset in range(0,len(rows),MAX_CSV_ROWS):
        name=basename if len(rows)<=MAX_CSV_ROWS else f'{stem}_{offset//MAX_CSV_ROWS+1:04d}.csv'
        path=Path(docs)/name
        if path.is_symlink() or getattr(path,'is_junction',lambda:False)():raise ValueError('PUBLICATION_CSV_REPARSE_REJECTED')
        block=rows[offset:offset+MAX_CSV_ROWS]
        with publication_io.text_writer(path,encoding='utf-8-sig',newline='') as stream:
            writer=csv.DictWriter(stream,fieldnames=list(rows[0]),lineterminator='\n')
            writer.writeheader();writer.writerows(block)
        parts.append(dict(name=name,rows=len(block),sha256=sha(path)))
    return parts


def write_publication(repo,summary,rows,inventory,calendar=None):
    repo=Path(repo).resolve();docs=repo/'docs'
    if not (docs/'README.md').is_file() or not (repo/'ocean-ai-platform/backend').is_dir():raise ValueError('EXPECTED_OCEAN_AI_REPOSITORY')
    if docs.is_symlink() or getattr(docs,'is_junction',lambda:False)():raise ValueError('DOCS_REPARSE_REJECTED')
    summary['metrics_files']=write_csv_parts(docs,'48_ALL_OBSERVATION_MODEL_METRICS.csv',rows)
    summary['monthly_metrics_files']=write_csv_parts(docs,'48_ALL_OBSERVATION_MONTHLY_METRICS.csv',calendar or [])
    summary['metrics_csv']=summary['metrics_files'][0]['name'] if len(summary['metrics_files'])==1 else None
    summary['item_inventory_csv']='48_ALL_OBSERVATION_ITEM_INVENTORY.csv'
    summary['monthly_metrics_csv']=summary['monthly_metrics_files'][0]['name'] if len(summary['monthly_metrics_files'])==1 else None
    summary['monthly_metrics_rows']=len(calendar or [])
    summary['metrics_rows']=len(rows)
    summary['csv_max_data_rows_per_file']=MAX_CSV_ROWS
    summary['csv_manifest_policy']='ONLY_LISTED_FILES_ARE_CURRENT_UNLINKED_PREVIOUS_FILES_ARE_HISTORICAL'
    text=json.dumps(summary,ensure_ascii=False,indent=2,allow_nan=False)
    publication_io.write_text(docs/'48_ALL_OBSERVATION_MODEL_PROGRESS.json',text)
    # Keep a previous verified score publication if no new TEST is ready.
    fields=['item_code','label','semantic_type','representation','disposition','scalar_forecast_eligible','channel_count','held_rows','numeric_rows','first','last','reason_codes']
    with publication_io.text_writer(docs/summary['item_inventory_csv'],encoding='utf-8-sig',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=fields,lineterminator='\n');writer.writeheader()
        for item in inventory['items']:
            record={key:item.get(key) for key in fields};record['reason_codes']=';'.join(item.get('reason_codes',[]))
            if '\ufffd' in str(record.get('label')):record['label']=item['item_code']
            writer.writerow(record)
    current_path=docs/'current_status.json';current=json.loads(publication_io.read_bytes(current_path))
    current['as_of']=summary['as_of']
    previous=re.search(r'through docs/(\d+)',str(current.get('scope','')))
    if previous is None or int(previous.group(1))<48:
        current['scope']='repository docs/01 through docs/48 plus operations recovery appendix85'
    current['all_observation_model_search']=summary
    publication_io.write_text(current_path,json.dumps(current,ensure_ascii=False,indent=2,allow_nan=False))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--campaign-id',required=True)
    parser.add_argument('--repo',type=Path,default=Path(__file__).resolve().parents[4])
    parser.add_argument('--benchmark-root',type=Path)
    parser.add_argument('--inventory-root',type=Path)
    parser.add_argument('--evidence-root',type=Path,default=data.ROOT)
    args=parser.parse_args()
    campaign=benchmark.get_campaign(args.campaign_id,root=args.benchmark_root)
    inventory=data.public_catalog(args.inventory_root)
    if campaign['catalog_sha256']!=inventory['inventory_sha256']:raise ValueError('PUBLISHED_INVENTORY_CAMPAIGN_MISMATCH')
    attach_training_bounds(campaign,args.benchmark_root)
    summary,rows=collect(campaign,inventory,args.evidence_root)
    calendar=calendar_rows(campaign,summary,args.benchmark_root)
    write_publication(args.repo,summary,rows,inventory,calendar)
    print(json.dumps(dict(status=summary['status'],verified_test_channels=len(summary['independently_verified_test_channels']),metric_rows=len(rows))))


if __name__=='__main__':main()
