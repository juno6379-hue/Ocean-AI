"""Independently replay saved expansion models and recompute native typed metrics.

Reads actual frozen packets and trusted local artifacts. It never fits, selects,
opens a new TEST gate, mutates a producer, or publishes observation rows.
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import numpy as np

from app.core import publication_io
from app.services import fusion_expansion_benchmark as engine

VERSION = 'independent-expansion-replay-1'
METRICS = ('mae', 'rmse', 'bias', 'r2', 'skill_vs_persistence')


class _SelectorSnapshotAppeared(Exception):
    """Only a newly appended selector, with every prior dependency unchanged."""


def _check_dependency_snapshot(before,after,directory,public,split,report):
    if before==after:return
    selector=str((directory/'selector.json').resolve())
    if(split=='VALIDATION'and report is None and public.get('selection_frozen')is False
       and selector not in before and set(after)==set(before)|{selector}
       and all(after.get(path)==value for path,value in before.items())):
        raise _SelectorSnapshotAppeared()
    raise ValueError('REPLAY_DEPENDENCIES_CHANGED')


def point_metrics(actual, prediction, baseline, representation):
    """Oracle equations use no training engine or production metric helper."""
    a, p, b = (np.asarray(v, dtype=np.float64) for v in (actual, prediction, baseline))
    if a.shape != p.shape or a.shape != b.shape or not all(np.isfinite(v).all() for v in (a, p, b)):
        raise ValueError('FIXED_FINITE_POPULATION_REQUIRED')
    r2 = None
    if representation.startswith('CIRCULAR'):
        if any((np.linalg.norm(v, axis=-1) <= 1e-12).any() for v in (a, p, b)):
            raise ValueError('UNDEFINED_DIRECTION')
        angles = [np.arctan2(v[..., 0], v[..., 1]) for v in (a, p, b)]
        error, ref = [(np.rad2deg(v-angles[0])+180) % 360-180 for v in angles[1:]]
        sine, cosine = np.sin(np.deg2rad(error)).mean(), np.cos(np.deg2rad(error)).mean()
        bias = float(np.rad2deg(np.arctan2(sine, cosine))) if np.hypot(sine, cosine) > 1e-12 else None
    elif representation.startswith('VECTOR'):
        error, ref = [np.linalg.norm(v-a, axis=-1) for v in (p, b)]
        bias = None
    else:
        error, ref = p-a, b-a
        bias = float(error.mean())
        variance = float(np.square(a-a.mean()).sum())
        r2 = float(1-np.square(error).sum()/variance) if variance else None
    rmse, baseline_rmse = (float(np.sqrt(np.square(v).mean())) for v in (error, ref))
    return dict(samples=int(np.prod(a.shape[:-1])), mae=float(np.abs(error).mean()), rmse=rmse,
                bias=bias, r2=r2, skill_vs_persistence=1-rmse/baseline_rmse if baseline_rmse else None)


def _same(expected, actual):
    if expected is None or actual is None:
        if expected is not None or actual is not None: raise ValueError('NULL_METRIC_MISMATCH')
    elif not np.isclose(expected, actual, rtol=1e-7, atol=1e-8):
        raise ValueError('INDEPENDENT_METRIC_MISMATCH')


def _sample_count(expected,actual):
    if type(expected)is not int or expected!=actual:
        raise ValueError('INDEPENDENT_POPULATION_SAMPLE_COUNT_MISMATCH')


def _typed_details(stored,actual,prediction,representation):
    """Signed component and circular-bias checks, without widening CSV schema."""
    a,p=map(lambda v:np.asarray(v,dtype=float),(actual,prediction))
    checks=0
    if representation.startswith('VECTOR'):
        error=p-a;bias=error.reshape(-1,2).mean(axis=0);rmse=np.sqrt(np.mean(error.reshape(-1,2)**2,axis=0))
        components=stored.get('component_bias')
        if not isinstance(components,list)or len(components)!=2:raise ValueError('VECTOR_COMPONENT_BIAS_MISSING')
        for expected,value in zip(components,bias):_same(expected,value);checks+=1
        for key,value in dict(u_bias=bias[0],v_bias=bias[1],u_rmse=rmse[0],v_rmse=rmse[1],
                              vector_bias_norm=np.linalg.norm(bias),mean_vector_error_norm=np.linalg.norm(error,axis=-1).mean()).items():
            _same(stored.get(key),float(value));checks+=1
    elif representation.startswith('CIRCULAR'):
        error=(np.rad2deg(np.arctan2(p[...,0],p[...,1])-np.arctan2(a[...,0],a[...,1]))+180)%360-180
        _same(stored.get('wrapped_signed_mean_bias'),float(error.mean()))
        resultant=np.hypot(np.sin(np.deg2rad(error)).mean(),np.cos(np.deg2rad(error)).mean())
        _same(stored.get('error_resultant_length'),float(resultant));checks+=2
    return checks


def _metric_population(recorded,meta):
    nodes=[r.get('node_id')for r in recorded.get('per_node',[])]
    if len(nodes)!=len(meta['node_ids'])or set(nodes)!=set(meta['node_ids']):
        raise ValueError('STORED_METRIC_NODE_POPULATION_CHANGED')
    for rows in [recorded.get('per_horizon',[])]+[r.get('per_horizon',[])for r in recorded['per_node']]:
        ids=[r.get('horizon_minutes')for r in rows]
        if len(ids)!=len(meta['horizons_minutes'])or set(ids)!=set(meta['horizons_minutes']):
            raise ValueError('STORED_METRIC_HORIZON_POPULATION_CHANGED')


def _bound_descriptor(directory,descriptor):
    name=descriptor.get('name')
    if not isinstance(name,str)or not name or Path(name).is_absolute()or ':'in name or '..'in Path(name).parts:
        raise ValueError('COMPARISON_DESCRIPTOR_PATH_INVALID')
    path=(directory/name).resolve()
    if not path.is_relative_to(directory.resolve())or not path.is_file():
        raise ValueError('COMPARISON_DESCRIPTOR_OUTSIDE_CAMPAIGN')
    if engine.sha(path)!=descriptor.get('sha256'):
        raise ValueError('COMPARISON_DESCRIPTOR_HASH_CHANGED')
    return path


def _selector_context(directory,plan,public,report=None):
    selector=engine.read(directory/'selector.json')
    expected={k:plan[k]for k in ('dataset_id','dataset_manifest_sha256','case_id','stage','stage_plan_sha256',
                                  'expansion_plan_path','expansion_plan_sha256')}
    if any(selector.get(k)!=v for k,v in expected.items())or selector.get('all_candidates_closed')is not True or selector.get('test_used')is not False or selector.get('selection_basis')!='VALIDATION_ONLY':
        raise ValueError('FROZEN_VALIDATION_SELECTOR_CONTEXT_CHANGED')
    if engine.sha(selector['expansion_plan_path'])!=selector['expansion_plan_sha256']:
        raise ValueError('FROZEN_EXPANSION_PLAN_CHANGED')
    state=engine.read(directory/'status.json')
    selector_sha=engine.sha(directory/'selector.json')
    if state.get('selector_sha256')!=selector_sha:
        raise ValueError('FROZEN_VALIDATION_SELECTOR_HASH_CHANGED')
    specs={s['model_id']:s for s in plan['candidates']}
    proofs,artifacts=selector.get('candidate_manifests'),selector.get('artifacts')
    if(not isinstance(proofs,dict)or set(proofs)!=set(specs)or not isinstance(artifacts,dict)or set(artifacts)!=set(specs)):
        raise ValueError('SELECTOR_ALL_CANDIDATE_CLOSURE_CHANGED')
    for mid,spec in specs.items():
        proof=proofs[mid];path=directory/'models'/mid/'result.json'
        if Path(proof.get('path','')).resolve()!=path.resolve()or engine.sha(path)!=proof.get('sha256'):
            raise ValueError('SELECTOR_CANDIDATE_PROOF_HASH_CHANGED')
        result=engine.read(path)
        if(proof.get('status')not in {'SUCCEEDED','FAILED','BLOCKED'}or result.get('status')!=proof['status']
           or result.get('model_id')!=mid or result.get('spec')!=spec
           or result.get('dataset_id')!=plan['dataset_id']or result.get('dataset_manifest_sha256')!=plan['dataset_manifest_sha256']):
            raise ValueError('SELECTOR_CANDIDATE_STATUS_SPEC_OR_DATASET_CHANGED')
        if artifacts[mid]!=result.get('artifacts')or(result['status']=='SUCCEEDED'and not artifacts[mid]):
            raise ValueError('SELECTOR_CANDIDATE_ARTIFACT_BINDING_CHANGED')
    for key in ('selected_by_horizon','selected_by_node_horizon'):
        if public.get(key)!=selector.get(key)or(report is not None and report.get(key)!=selector.get(key)):
            raise ValueError('REPORT_VALIDATION_SELECTION_CHANGED_NO_TEST_RESELECTION')
    if report is not None:
        if report.get('selector_sha256')!=selector_sha or report.get('groups')!=selector.get('groups'):
            raise ValueError('TEST_REPORT_FROZEN_GROUP_OR_SELECTOR_CHANGED')
    return selector


def _dependencies(directory, plan, results, report=None):
    paths = [directory/'plan.json', Path(plan['data_root'])/plan['dataset_id']/'manifest.json', Path(__file__)]
    for spec, result in results:
        paths.append(directory/'models'/spec['model_id']/'result.json')
        if result.get('reference_candidate_path'): paths.append(Path(result['reference_candidate_path']))
        for artifact in result['artifacts']:
            path = Path(artifact['path']).resolve()
            if not path.is_relative_to(directory.parent.resolve()): raise ValueError('ARTIFACT_OUTSIDE_CAMPAIGN_ROOT')
            if engine.sha(path) != artifact['sha256']: raise ValueError('ARTIFACT_CHANGED')
            paths.append(path)
        descriptor = result['validation_predictions']
        folder = Path(result['reference_candidate_path']).parent if result.get('reference_candidate_path') else directory/'models'/spec['model_id']
        paths.append(_bound_descriptor(folder,descriptor))
    if (directory/'selector.json').is_file(): paths.append(directory/'selector.json')
    if report is not None:
        release_path=Path(plan['data_root'])/plan['dataset_id']/'test-release.json'
        if engine.sha(release_path)!=report.get('test_release_sha256'):
            raise ValueError('TEST_RELEASE_HASH_CHANGED')
        comparison=report['comparison']
        if engine.digest(comparison)!=report.get('comparison_sha256'):
            raise ValueError('TEST_COMPARISON_DESCRIPTOR_BINDING_CHANGED')
        paths.extend([directory/'report.json',release_path,_bound_descriptor(directory,comparison)])
        descriptors=comparison['model_files']
        ids=[d.get('model_id')for d in descriptors]
        if len(set(ids))!=len(ids)or set(ids)!={spec['model_id']for spec,_ in results}:
            raise ValueError('TEST_MODEL_POPULATION_CHANGED')
        model_ids=[r.get('model_id')for r in report['models']]
        if len(set(model_ids))!=len(model_ids)or set(model_ids)!=set(ids):raise ValueError('TEST_REPORT_MODEL_POPULATION_CHANGED')
        for spec,_ in results:
            stored=next(r for r in report['models']if r['model_id']==spec['model_id'])
            for key in ('model_id','group_id','family','scope','feature_set','seed','parameters','reference_stage'):
                if stored.get(key)!=spec.get(key):raise ValueError('TEST_REPORTED_MODEL_SPEC_CHANGED')
        for descriptor in descriptors:paths.append(_bound_descriptor(directory,descriptor))
    return {str(path.resolve()): engine.sha(path) for path in paths}


def _saved_axes(directory,report,packet,public):
    path=_bound_descriptor(directory,report['comparison'])
    with np.load(path,allow_pickle=False)as arrays:
        expected={'origin_times','target_times','pair_ids','actual'}|({'row_node_ids'}if'row_node_ids'in packet else set())
        if set(arrays.files)!=expected:raise ValueError('SAVED_TEST_AXIS_MEMBERS_CHANGED')
        for key in expected:
            actual=packet['y']if key=='actual'else packet[key]
            if arrays[key].shape!=actual.shape or not np.array_equal(arrays[key],actual):
                raise ValueError('SAVED_TEST_AXES_OR_ACTUAL_POPULATION_CHANGED')
    if public.get('pair_population_sha256',{}).get('TEST')!=engine.pair_hash(packet)or report.get('pair_population_sha256')!=public.get('pair_population_sha256'):
        raise ValueError('TEST_GLOBAL_PAIR_POPULATION_CHANGED')
    for index,node in enumerate(public['dataset']['node_ids']):
        expected=engine.pair_hash(packet,mask=engine._node_rows(packet,{'node_ids':public['dataset']['node_ids']},index))
        if public.get('pair_population_sha256_by_node',{}).get('TEST',{}).get(node)!=expected:
            raise ValueError('TEST_NODE_PAIR_POPULATION_CHANGED')
    if report.get('pair_population_sha256_by_node')!=public.get('pair_population_sha256_by_node'):
        raise ValueError('REPORT_NODE_POPULATION_CHANGED')


def _check_selector(directory, plan, rows):
    selector = engine.read(directory/'selector.json')
    groups = {}
    for spec in plan['candidates']: groups.setdefault(spec['group_id'], []).append(spec['model_id'])
    available = {r['model_id'] for r in rows}
    groups = {g: ids for g, ids in groups.items() if set(ids) <= available}
    def score(g, minutes, node=None):
        nodes = [node] if node is not None else plan['metadata']['node_ids']
        return float(np.mean([np.mean([next(r['mae'] for r in rows if r['model_id']==mid and r['horizon_minutes']==minutes and r['node_id']==n) for mid in groups[g]]) for n in nodes]))
    for minutes in plan['metadata']['horizons_minutes']:
        chosen = min(groups, key=lambda g: (score(g, minutes), g))
        if selector['selected_by_horizon'][str(minutes)] != chosen: raise ValueError('VALIDATION_GLOBAL_SELECTION_CHANGED')
        for node in plan['metadata']['node_ids']:
            chosen = min(groups, key=lambda g: (score(g, minutes, node), g))
            if selector['selected_by_node_horizon'][node][str(minutes)] != chosen:
                raise ValueError('VALIDATION_NODE_SELECTION_CHANGED')


def verify_campaign(campaign_id, *, root=None, split='VALIDATION'):
    for attempt in range(3):
        try:return _verify_campaign_snapshot(campaign_id,root=root,split=split)
        except _SelectorSnapshotAppeared:
            if attempt==2:raise ValueError('REPLAY_SELECTOR_SNAPSHOT_RETRY_LIMIT')from None


def _verify_campaign_snapshot(campaign_id, *, root=None, split='VALIDATION'):
    if split not in {'VALIDATION', 'TEST'}: raise ValueError('READONLY_SPLIT_REQUIRED')
    directory = engine._directory(campaign_id, root=root, campaign=True)
    plan = engine.read(directory/'plan.json')
    engine._assert_environment(plan)
    public = engine.get_campaign(campaign_id, root=root)
    if split=='TEST' and not public['test_evaluated']:
        return dict(status='NOT_READY', campaign_id=campaign_id, verified_models=0, metric_rows=[])
    report = engine.read(directory/'report.json') if split=='TEST' else None
    if report is not None:
        if public.get('selection_frozen')is not True:raise ValueError('TEST_WITHOUT_FROZEN_VALIDATION')
        if engine.sha(directory/'report.json') != public['report_sha256'] or engine.sha(directory/'selector.json') != report['selector_sha256']:
            raise ValueError('TEST_REPORT_SELECTOR_BINDING_CHANGED')
        if(report['dataset_id']!=plan['dataset_id']or report['dataset_manifest_sha256'] != plan['dataset_manifest_sha256'] or report['stage'] != plan['stage']):
            raise ValueError('TEST_DATASET_STAGE_CHANGED')
        if(report.get('environment_sha256')!=plan['environment_sha256']or public['environment_sha256']!=plan['environment_sha256']):
            raise ValueError('TEST_FROZEN_ENVIRONMENT_CHANGED')
        if report.get('comparison_sha256')!=public['comparison_sha256']:
            raise ValueError('TEST_PUBLIC_COMPARISON_BINDING_CHANGED')
        _selector_context(directory,plan,public,report)
        # A TEST-only invocation must independently establish the original VAL
        # policy too. TEST rows never enter the selector oracle.
        validation_proof=verify_campaign(campaign_id,root=root,split='VALIDATION')
        if validation_proof['status']!='PASS'or validation_proof.get('selection_frozen')is not True:
            raise ValueError('FROZEN_VALIDATION_SELECTION_NOT_INDEPENDENTLY_VERIFIED')
    elif public['selection_frozen']:
        # This also precedes every cached-proof return. Scores remaining equal
        # cannot authorize changed elapsed time, epoch or training metadata.
        _selector_context(directory,plan,public)
    results = [(spec, engine._result(directory, spec)) for spec in plan['candidates']]
    results = [(s, r) for s, r in results if r and r['status'] == 'SUCCEEDED']
    if not results: return dict(status='NOT_READY', campaign_id=campaign_id, verified_models=0, metric_rows=[])
    dependencies = _dependencies(directory, plan, results, report)
    # Even a reused receipt traverses the immutable packet hashes. A cached
    # checkpoint proof does not authorize skipping later data-corruption gates.
    packet = engine._packet(plan, split)
    if report is not None:_saved_axes(directory,report,packet,public)
    key = engine.digest(dict(dependencies=dependencies,selection_frozen=public['selection_frozen']))
    proof_path = directory/'independent-replay'/(split.lower()+'-'+key+'.json')
    if proof_path.is_file():
        proof = engine.read(proof_path)
        if(proof['dependencies'] != dependencies or proof.get('status')!='PASS'or proof.get('schema_version')!=VERSION
           or proof.get('campaign_id')!=campaign_id or proof.get('split')!=split or proof.get('stage')!=plan['stage']
           or proof.get('verified_models')!=len(results)or proof.get('model_fits')!=0 or proof.get('test_opened')is not False
           or proof.get('selection_frozen')!=public['selection_frozen']):
            raise ValueError('REPLAY_RECEIPT_BINDING_CHANGED')
        check=dict(proof);content_sha=check.pop('proof_content_sha256',None)
        if content_sha!=engine.digest(check):raise ValueError('REPLAY_RECEIPT_CONTENT_CHANGED')
        _check_dependency_snapshot(dependencies,_dependencies(directory,plan,results,report),directory,public,split,report)
        return proof
    # _packet(TEST) only reads an already released immutable split. No call to
    # materialize_test is permitted from this checker.
    manifest = engine._manifest(plan['dataset_id'], plan['dataset_manifest_sha256'], plan['data_root'])
    if report is not None:
        _sample_count(report['split_counts'].get('TEST'),len(packet['y']))
        for phase in ('TRAIN','VALIDATION'):_sample_count(report['split_counts'].get(phase),manifest['splits'][phase]['rows'])
    meta = plan['metadata']; rows = []; checks = 0; max_difference = 0.
    baseline = np.empty_like(packet['y'])
    for start in range(0, len(baseline), 128):
        stop = start+128
        last = np.asarray(packet['x'][start:stop])[:, :, -1:, :len(meta['target_components'])]
        baseline[start:stop] = np.repeat(last, len(meta['horizons_minutes']), axis=2)
    for spec, result in results:
        fresh = engine._artifact_predict(result, packet, plan)
        if report is None:
            saved = engine._prediction_file(directory, spec, result)
            recorded_metrics = result['validation']
        else:
            descriptor = next(v for v in report['comparison']['model_files'] if v['model_id']==spec['model_id'])
            with np.load(directory/descriptor['name'], allow_pickle=False) as arrays: saved = arrays['prediction'].copy()
            recorded_metrics = next(v for v in report['models'] if v['model_id']==spec['model_id'])['test']
        _metric_population(recorded_metrics,meta)
        _sample_count(result.get('train_rows'),manifest['splits']['TRAIN']['rows'])
        _sample_count(result.get('validation_rows'),manifest['splits']['VALIDATION']['rows'])
        if fresh.shape != packet['y'].shape or not np.allclose(fresh, saved, rtol=1e-7, atol=1e-8):
            raise ValueError('FRESH_ARTIFACT_REPLAY_CHANGED')
        max_difference = max(max_difference, float(np.max(np.abs(fresh-saved))))
        checks += int(fresh.size)
        node_values = []
        horizon_values=[[]for _ in meta['horizons_minutes']]
        for ni, node in enumerate(meta['node_ids']):
            if 'row_node_ids' in packet:
                mask = np.flatnonzero(packet['row_node_ids'] == node); node_slot = 0
            else: mask = np.arange(len(packet['y'])); node_slot = ni
            a, p, b = [value[mask, node_slot] for value in (packet['y'], fresh, baseline)]
            node_metric = point_metrics(a, p, b, meta['representation']); node_values.append(node_metric)
            stored = next(v for v in recorded_metrics['per_node'] if v['node_id'] == node)
            _sample_count(stored.get('samples'),node_metric['samples']);checks+=1
            checks+=_typed_details(stored,a,p,meta['representation'])
            for name in METRICS: _same(stored[name], node_metric[name]); checks += 1
            for hi, minutes in enumerate(meta['horizons_minutes']):
                metric = point_metrics(a[:, hi], p[:, hi], b[:, hi], meta['representation'])
                prior = next(v for v in stored['per_horizon'] if v['horizon_minutes'] == minutes)
                _sample_count(prior.get('samples'),metric['samples']);checks+=1
                checks+=_typed_details(prior,a[:,hi],p[:,hi],meta['representation'])
                horizon_values[hi].append(metric)
                for name in METRICS: _same(prior[name], metric[name]); checks += 1
                rows.append(dict(campaign_id=campaign_id, case_id=plan['case_id'], dataset_id=plan['dataset_id'],
                    stage=plan['stage'], split=split, node_id=node, horizon_minutes=minutes,
                    target_item=manifest['spec']['target_item'], source=manifest['spec']['source'],
                    grain=json.dumps(manifest['spec']['grain'], sort_keys=True),
                    lookback_steps=meta['lookback_steps'], window=json.dumps(manifest['window'], sort_keys=True),
                    input_feature_ids=json.dumps(meta['feature_ids'][:len(meta['target_components'])] if spec['feature_set']=='UNIVARIATE' else meta['feature_ids']),
                    model_id=spec['model_id'], family=spec['family'], scope=spec['scope'], feature_set=spec['feature_set'],
                    seed=spec['seed'], parameters=json.dumps(spec['parameters'], sort_keys=True),
                    representation=meta['representation'], **metric,
                    dataset_manifest_sha256=plan['dataset_manifest_sha256'], model_result_sha256=engine.sha(directory/'models'/spec['model_id']/'result.json'),
                    environment_sha256=plan['environment_sha256'], elapsed_seconds=result['elapsed_seconds'],
                    train_rows=result['train_rows'], validation_rows=result['validation_rows']))
        _sample_count(recorded_metrics['global'].get('samples'),sum(m['samples']for m in node_values));checks+=1
        for hi,minutes in enumerate(meta['horizons_minutes']):
            stored=next(v for v in recorded_metrics['per_horizon']if v['horizon_minutes']==minutes)
            values=horizon_values[hi]
            _sample_count(stored.get('samples'),sum(v['samples']for v in values));checks+=1
            for name in METRICS:
                parts=[v[name]for v in values]
                _same(stored[name],float(np.mean(parts))if all(v is not None for v in parts)else None);checks+=1
        for name in METRICS:
            values = [m[name] for m in node_values]
            _same(recorded_metrics['global'][name], float(np.mean(values)) if all(v is not None for v in values) else None)
            checks += 1
    # Catch concurrent replacement, while allowing the producer to append models.
    if split=='VALIDATION' and public['selection_frozen']:
        _selector_context(directory,plan,public)
        _check_selector(directory, plan, rows)
    _check_dependency_snapshot(dependencies,_dependencies(directory,plan,results,report),directory,public,split,report)
    proof = dict(schema_version=VERSION, status='PASS', campaign_id=campaign_id, stage=plan['stage'],
        split=split, development_only=True, production_approved=False, model_fits=0,
        test_opened=False, test_arrays_read=split=='TEST', test_metrics_verified=split=='TEST', previously_unseen_test_claimed=False,
        metric_verification_scope='NATIVE_TYPED_MAE_RMSE_BIAS_R2_SKILL_SAMPLES_AND_VECTOR_COMPONENT_OR_CIRCULAR_BIAS_DETAILS',
        selection_frozen=public['selection_frozen'], verified_models=len(results), checks=checks,
        max_fresh_prediction_difference=max_difference, dependencies=dependencies, metric_rows=rows)
    proof['proof_content_sha256']=engine.digest(proof)
    engine.save(proof_path, proof, immutable=True)
    return proof


def verify_expansion(expansion_id, *, root=None, max_campaigns=None):
    folder, state, plan = engine._read_expansion(expansion_id, root)
    proofs = []; pending = 0; visited = 0
    for row in state['cases']:
        for stage in engine.STAGES:
            info = row['stage_status'][stage]
            if not info.get('campaign_available'): continue
            if max_campaigns is not None and visited >= max_campaigns: pending += 1; continue
            visited += 1
            for split in ('VALIDATION', 'TEST'):
                proof = verify_campaign(row['campaign_ids'][stage], root=root, split=split)
                if proof['status'] == 'PASS': proofs.append(proof)
    return dict(schema_version=VERSION, status='PASS', expansion_id=expansion_id,
                verifier_source_sha256=engine.sha(__file__),
                declared_cases=state['total_cases'],declared_stage_cases=state['total_cases']*len(engine.STAGES),
                whole_expansion_status=state['status'],whole_expansion_phase=state['phase'],
                whole_expansion_complete=state['phase']=='ALL_DECLARED_STAGES_CLOSED',
                whole_expansion_snapshot_at=state.get('updated_at'),
                whole_inventory_success=state.get('full_inventory_success',False),
                pending_campaigns_semantics='ONLY_AVAILABLE_CAMPAIGNS_SKIPPED_BY_BOUND_NOT_WHOLE_QUEUE',
                bounded_unvisited_available_campaigns=pending,
                not_test_evaluated_including_blocked_by_stage={stage:sum(not bool(c['stage_status'][stage].get('test_evaluated'))for c in state['cases'])for stage in engine.STAGES},
                whole_cases=state['total_cases'], verified_campaigns=len({p['campaign_id'] for p in proofs}), pending_campaigns=pending,
                verified_model_split_evaluations=sum(p['verified_models'] for p in proofs),
                verified_validation_campaigns=sum(p['split']=='VALIDATION' for p in proofs),
                verified_test_campaigns=sum(p['split']=='TEST' for p in proofs),
                checks=sum(p['checks'] for p in proofs), test_opened=False,
                metric_rows=[r for p in proofs for r in p['metric_rows']])


def publish(repo, proof):
    if proof['status'] != 'PASS': raise ValueError('VERIFIED_REPLAY_REQUIRED')
    docs = Path(repo)/'docs'; docs.mkdir(parents=True, exist_ok=True); rows = proof['metric_rows']
    artifacts = []
    maximum_rows = 10000
    maximum_bytes = 90_000_000
    class BoundedWriter:
        def __init__(self, stream): self.stream, self.bytes = stream, 0
        def write(self, value):
            self.bytes += len(value.encode('utf-8'))
            if self.bytes > maximum_bytes: raise ValueError('PUBLIC_METRIC_FILE_EXCEEDS_NINETY_MB')
            return self.stream.write(value)
    for split in ('VALIDATION', 'TEST'):
        count = sum(row['split'] == split for row in rows)
        selected = (row for row in rows if row['split'] == split)
        first = next(selected, None)
        fields = list(first) if first is not None else ['campaign_id', 'case_id', 'split', 'model_id', 'mae', 'rmse']
        parts = max(1, (count+maximum_rows-1)//maximum_rows)
        current = first
        for index in range(1, parts+1):
            suffix = '' if parts == 1 else f'_{index:04}'
            path = docs/('50_FUSION_EXPANSION_'+split+'_METRICS'+suffix+'.csv')
            written = 0
            with publication_io.text_writer(path, newline='') as stream:
                bounded = BoundedWriter(stream)
                writer = csv.DictWriter(bounded, fieldnames=fields, lineterminator='\n')
                writer.writeheader()
                while current is not None and written < maximum_rows:
                    if current['split'] != split or set(current) != set(fields): raise ValueError('PUBLIC_METRIC_SCHEMA_OR_SPLIT_CHANGED')
                    writer.writerow(current); written += 1; current = next(selected, None)
            artifacts.append(dict(file=path.name, split=split, rows=written, bytes=path.stat().st_size, sha256=engine.sha(path)))
        if current is not None: raise ValueError('PUBLIC_METRIC_PARTITION_ROW_COUNT_CHANGED')
    summary = {k: v for k, v in proof.items() if k != 'metric_rows'}
    summary.update(metric_rows=len(rows), metrics_split='SEPARATE_VALIDATION_AND_ALREADY_RELEASED_TEST',
        artifacts=artifacts, actual_training=bool(rows),
        independent_test_verified=any(r['split']=='TEST' for r in rows), operational_writes=0,
        maximum_rows_per_csv=maximum_rows, csv_sharding='DETERMINISTIC_SPLIT_ORDER_MAX_10000_ROWS',
        historical_unlinked_files_are_not_current=True)
    publication_io.write_text(docs/'50_FUSION_EXPANSION_REPLAY.json', json.dumps(summary, ensure_ascii=False, indent=2)+'\n')
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--expansion-id', required=True); parser.add_argument('--root', type=Path)
    parser.add_argument('--max-campaigns', type=int); parser.add_argument('--publish-repo', type=Path)
    args = parser.parse_args()
    if args.max_campaigns is not None and args.max_campaigns < 1: parser.error('positive campaign bound required')
    result = verify_expansion(args.expansion_id, root=args.root, max_campaigns=args.max_campaigns)
    if args.publish_repo: result = publish(args.publish_repo, result)
    print(json.dumps({k: v for k, v in result.items() if k != 'metric_rows'}, ensure_ascii=False))


if __name__ == '__main__': main()
