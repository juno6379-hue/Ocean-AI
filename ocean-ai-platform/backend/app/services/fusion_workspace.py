"""Read-only metadata and uncertainty projections for isolated fusion studies."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re

from app.services.prediction_lab import LabError, markers


ID = re.compile(r'fusion-[0-9a-f]{24}')
DATA_ROOT = Path('D:/AI_Observation/outputs/fusion-study-20261209')
BENCHMARK_ROOT = Path('D:/AI_Observation/outputs/fusion-benchmarks')


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _read(path):
    path = Path(path)
    if path.is_symlink() or getattr(path, 'is_junction', lambda: False)() or path.stat().st_size > 32_000_000:
        raise LabError('FUSION_METADATA_RESOURCE_OR_REPARSE_REJECTED', 409)
    return json.loads(path.read_bytes())


def context(*, data_root=None):
    from app.ml.fusion import available_models
    root = Path(data_root or DATA_ROOT)
    if root.is_symlink() or getattr(root, 'is_junction', lambda: False)():
        raise LabError('FUSION_DATA_ROOT_REPARSE_REJECTED', 409)
    datasets=[];blocked=[]
    for folder in sorted(root.glob('fusion-*')):
        if not ID.fullmatch(folder.name) or not folder.is_dir():continue
        if folder.is_symlink() or getattr(folder, 'is_junction', lambda: False)():
            raise LabError('FUSION_DATASET_REPARSE_REJECTED', 409)
        path=folder/'manifest.json'
        if path.exists():
            m=_read(path)
            if m.get('dataset_id')!=folder.name:raise LabError('FUSION_DATASET_IDENTITY_CHANGED',409)
            datasets.append(dict(dataset_id=folder.name,manifest_sha256=sha(path),target_type=m['target_type'],
                target_item=m['spec'].get('target_item'),target_components=m['target_components'],
                node_ids=m['metadata']['node_ids'],source_ids=m['metadata']['source_ids'],
                feature_ids=m['metadata']['feature_ids'],window=m['spec']['window'],
                lookback_steps=m['spec']['lookback_steps'],horizons_minutes=m['spec']['horizons_minutes'],
                split_counts={s:d['rows'] for s,d in m['splits'].items()},
                qualified_months={s:sum(c['qualified'] is True for c in d['coverage']) for s,d in m['splits'].items()},
                clock_basis=m['clock_basis'],physical_source_approved=m['physical_source_approved'],
                test_materialized=(folder/'test-release.json').is_file()))
        elif (folder/'preparation-blocked.json').is_file():
            m=_read(folder/'preparation-blocked.json')
            blocked.append(dict(dataset_id=folder.name,status='BLOCKED',split=m.get('split'),
                rows=m.get('details',{}).get('rows'),coverage=m.get('details',{}).get('coverage',[]),
                reason='COMMON_ORIGIN_OR_QUALIFIED_MONTH_REQUIREMENT_NOT_MET'))
    recovery=root/'recovery-inventory.json'
    inventory=_read(recovery) if recovery.is_file() else None
    recovery_summary=({k:inventory.get(k) for k in ('schema_version','inventory_sha256','channels','items','scope','grid_status','legacy_recovery_status')}
                      if inventory else dict(status='NOT_PREPARED'))
    legacy_path=root/'legacy-recovery/recovery-receipt.json'
    legacy=None
    if legacy_path.is_file():
        saved=_read(legacy_path);legacy_rows=[]
        for row in saved.get('rows',[]):
            dataset_id=row.get('dataset_id')
            if not isinstance(dataset_id,str) or not re.fullmatch(r'legacy-fusion-[0-9a-f]{24}',dataset_id):
                raise LabError('LEGACY_RECOVERY_DATASET_ID_INVALID',409)
            manifest=root/'legacy-recovery'/dataset_id/'manifest.json'
            if not manifest.is_file() or sha(manifest)!=row.get('manifest_sha256'):
                raise LabError('LEGACY_RECOVERY_MANIFEST_CHANGED',409)
            legacy_rows.append({k:row.get(k) for k in ('station','dataset_id','manifest_sha256','status','reason_codes',
                'effective_target_fit_months','qualified_source_train_months','splits')})
        legacy=dict(ready=saved['ready'],blocked=saved['blocked'],rows=legacy_rows,
                    test_values_decoded=saved['test_values_decoded'],model_fits=saved['model_fits'],
                    old_17_node_multivariate_population_modified=saved['old_17_node_multivariate_population_modified'])
    reconciliation_summary=None
    if (root/'readiness-reconciliation.json').is_file():
        r=reconciliation(data_root=root)
        reconciliation_summary={k:r[k] for k in ('station_entity_count','classification_counts',
            'recovered_legacy_target_only_count','all_long_term_blockers_removed',
            'original_gate_statuses_modified','source_absence_scope','reconciliation_sha256')}
    return dict(schema_version='fusion-workspace-context-1',datasets=datasets,blocked_preparations=blocked,
                recovery=recovery_summary,legacy_recovery=legacy,reconciliation=reconciliation_summary,
                methods=available_models(),markers=markers())


def reconciliation(*, data_root=None):
    from app.services import fusion_readiness_reconciliation as source
    try:
        value=source.public_projection(output_root=Path(data_root or DATA_ROOT))
    except source.io.FusionError as exc:
        raise LabError(str(exc),getattr(exc,'status_code',409)) from exc
    return dict(**value,markers=markers())


def contrasts(campaign_id, *, root=None, output_root=None):
    from app.services import fusion_contrasts
    try:
        return fusion_contrasts.public_result(campaign_id,benchmark_root=root,output_root=output_root)
    except fusion_contrasts.ContrastError as exc:
        code='FUSION_CONTRAST_NOT_READY' if exc.code in {
            'CONTRAST_TEST_NOT_READY','CONTRAST_RESULT_NOT_READY','CONTRAST_PRETEST_PLAN_NOT_FOUND'} else exc.code
        raise LabError(code,409) from exc


def recovery(*, data_root=None):
    path=Path(data_root or DATA_ROOT)/'recovery-inventory.json'
    if not path.is_file():raise LabError('FUSION_RECOVERY_INVENTORY_NOT_PREPARED',409)
    result=_read(path)
    return dict(**result,markers=markers(),file_sha256=sha(path))


def reliability(campaign_id, *, root=None):
    if not ID.fullmatch(str(campaign_id)):raise LabError('FUSION_CAMPAIGN_NOT_FOUND',404)
    folder=Path(root or BENCHMARK_ROOT)/campaign_id
    if folder.is_symlink() or getattr(folder,'is_junction',lambda:False)():raise LabError('FUSION_CAMPAIGN_REPARSE_REJECTED',409)
    report=folder/'report.json';status=folder/'status.json';path=folder/'reliability.json'
    if not report.is_file() or not status.is_file() or not path.is_file():raise LabError('FUSION_RELIABILITY_NOT_READY',409)
    state=_read(status);report_sha=sha(report)
    if state.get('test_evaluated')is not True or state.get('selection_frozen')is not True:
        raise LabError('FUSION_RELIABILITY_NOT_READY',409)
    if state.get('report_sha256')!=report_sha:
        raise LabError('FUSION_RELIABILITY_REPORT_BINDING_CHANGED',409)
    frozen=_read(report);checksum=sha(path)
    if frozen.get('campaign_id')!=campaign_id or checksum!=frozen.get('reliability_sha256'):
        raise LabError('FUSION_RELIABILITY_ARTIFACT_CHANGED',409)
    descriptor=frozen['comparison'];name=descriptor.get('name')
    if (not isinstance(name,str) or Path(name).name!=name or not (folder/name).is_file()
        or (folder/name).is_symlink() or sha(folder/name)!=descriptor.get('sha256')):
        raise LabError('FUSION_RELIABILITY_COMPARISON_CHANGED',409)
    selector=folder/'selector.json'
    if not selector.is_file() or selector.is_symlink() or sha(selector)!=frozen.get('selector_sha256'):
        raise LabError('FUSION_RELIABILITY_SELECTOR_CHANGED',409)
    value=_read(path)
    if (value.get('schema_version')!='fusion-reliability-1'
        or any(value.get(k)!=frozen.get(k) for k in ('dataset_id','dataset_manifest_sha256','selector_sha256'))
        or value.get('comparison_sha256')!=frozen['comparison']['sha256']):
        raise LabError('FUSION_RELIABILITY_DATASET_OR_SELECTOR_BINDING_CHANGED',409)
    result=value['report'];meta=frozen['metadata']
    if (result.get('station_ids')!=meta['node_ids'] or result.get('horizons_minutes')!=meta['horizons_minutes']
        or result.get('target_kind')!=meta['target_type'] or result.get('test_reselection')is not False):
        raise LabError('FUSION_RELIABILITY_POPULATION_BINDING_CHANGED',409)
    return dict(schema_version='fusion-reliability-view-1',campaign_id=campaign_id,
                report_sha256=report_sha,reliability_sha256=checksum,
                dataset_id=frozen['dataset_id'],dataset_manifest_sha256=frozen['dataset_manifest_sha256'],
                analysis=result,markers=markers())
