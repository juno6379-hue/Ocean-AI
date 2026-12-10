"""Whole-catalog, breadth-first typed forecasting with a separate frozen plan.

The whole catalog and both stage definitions precede fitting. READY cases may
fit while the single source writer prepares later cases. TEST remains closed
until that writer has finished the whole inventory, preventing cache races.
Every CLASSICAL case closes before DEEP fitting begins. Each stage freezes its
validation-only selector before TEST and reuses the same released population.
Ragged rows preserve actual source-code nodes; a global model slot is not a site.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import timedelta
import gc
import importlib.metadata
import os
from pathlib import Path
import re
import shutil
import time

import numpy as np
import psutil

from app.services import fusion_benchmark as base
from app.services import fusion_expansion_models as streaming
from app.services.prediction_lab import LabError

ROOT = Path('D:/AI_Observation/outputs/fusion-expansion-benchmarks-20261210')
VERSION = 'fusion-expansion-1'
SEEDS = [20261209, 20261210, 20261211]
STAGES = ('CLASSICAL', 'DEEP')
GRAPH = {'TemporalGNN', 'STGCN'}
DEEP = ['LSTM', 'GRU', 'iTransformer', 'TemporalGRU', 'TemporalCNN_NoGraph', 'TemporalGNN', 'STGCN']
EXPANSION_ID = re.compile(r'fexp-[0-9a-f]{24}')
CASE_ID = re.compile(r'fcase-[0-9a-f]{24}')
MARKERS = base.MARKERS
sha, digest, save, native = base.sha, base.digest, base.save, base.native


def _io(function,*args,**kwargs):
    deadline=time.monotonic()+2.
    while True:
        try:return function(*args,**kwargs)
        except PermissionError as error:
            if getattr(error,'winerror',None)not in (5,32)or time.monotonic()>=deadline:raise
            time.sleep(.04)


def read(path):return _io(base.read,path)


class ExpansionBenchmarkError(LabError):
    pass


def data():
    from app.services import fusion_expansion_data
    return fusion_expansion_data


def catalog():
    from app.services import fusion_expansion_catalog
    return fusion_expansion_catalog


def _directory(identifier, *, root=None, campaign=False):
    pattern = base.ID if campaign else EXPANSION_ID
    if not isinstance(identifier, str) or not pattern.fullmatch(identifier):
        raise ExpansionBenchmarkError('FUSION_EXPANSION_NOT_FOUND', 404)
    return Path(root or ROOT)/identifier


def _environment():
    from app.services import fusion_expansion_reliability
    from app.services import fusion_reliability
    app = Path(__file__).parents[1]
    paths = [*app.joinpath('ml').glob('*.py'), *app.joinpath('ml/fusion').glob('*.py'),
             app/'ml/fusion/sources.json', Path(__file__), Path(streaming.__file__),
             Path(data().__file__), Path(catalog().__file__), Path(fusion_expansion_reliability.__file__),
             Path(fusion_reliability.__file__)]
    return dict(python=streaming.runtime()['python'], libraries=streaming.runtime(), cpu_threads=1,
                source_sha256={str(p.relative_to(app)).replace('\\', '/'): sha(p) for p in paths},
                license_sources=base.models().available_models(), development_only=True)


def _assert_environment(plan):
    if plan['environment'] != _environment():
        raise ExpansionBenchmarkError('FUSION_EXPANSION_FROZEN_ENVIRONMENT_CHANGED', 409)
    cfg = plan['training_config']
    if cfg.get('synthetic_only') is not False or cfg['min_epochs'] < 30 or cfg['max_epochs'] > 300:
        raise ExpansionBenchmarkError('REAL_TRAINING_PROTOCOL_CANNOT_USE_SYNTHETIC_BYPASS', 409)


def resource_guard(root=None, *, matrix_bytes=0):
    destination = Path(root or ROOT)
    destination.mkdir(parents=True, exist_ok=True)
    disk, memory = shutil.disk_usage(destination), psutil.virtual_memory()
    if disk.free < 10*1024**3 + matrix_bytes:
        raise ExpansionBenchmarkError('RESOURCE_WAIT_MINIMUM_10_GIB_FREE_DISK', 503)
    if memory.available < max(768*1024**2, matrix_bytes*2):
        raise ExpansionBenchmarkError('RESOURCE_WAIT_AVAILABLE_MEMORY', 503)
    return dict(available_memory_bytes=memory.available, free_disk_bytes=disk.free,
                worker_rss_bytes=psutil.Process().memory_info().rss, cpu_threads=1)


def candidate_specs(stage):
    if stage not in STAGES:
        raise ExpansionBenchmarkError('EXPANSION_STAGE_INVALID', 422)
    result = []
    names = ['Persistence', 'SeasonalNaive', 'Ridge', 'HistGradientBoosting'] if stage == 'CLASSICAL' else DEEP
    for family in names:
        for scope in ('LOCAL', 'POOLED'):
            if family in GRAPH and scope == 'LOCAL':
                continue
            for feature_set in ('UNIVARIATE', 'MULTIVARIATE'):
                params = [{'alpha': a} for a in (.1, 1., 10.)] if family == 'Ridge' else ([{'seasonal_period_minutes': 1440}] if family == 'SeasonalNaive' else [{}])
                for parameters in params:
                    group = dict(family=family, scope=scope, feature_set=feature_set, parameters=parameters)
                    gid = 'fg-'+digest(group)[:24]
                    for seed in ([20261209] if stage == 'CLASSICAL' else SEEDS):
                        spec = dict(group, group_id=gid, seed=seed)
                        mid = 'fm-'+digest(spec)[:24]
                        result.append(dict(spec, model_id=mid, candidate_id=mid, reference_stage=None))
    return result


def stage_definitions():
    classical = candidate_specs('CLASSICAL')
    deep = candidate_specs('DEEP') + [dict(s, reference_stage='CLASSICAL') for s in classical]
    result = {}
    for stage, specs in [('CLASSICAL', classical), ('DEEP', deep)]:
        definition = dict(stage=stage, candidate_specs=specs, candidate_ids=[s['candidate_id'] for s in specs],
                          seeds=SEEDS if stage == 'DEEP' else [SEEDS[0]],
                          selection='NODE_MACRO_TYPED_MAE_EQUAL_FIXED_SEEDS_VALIDATION_ONLY',
                          preprocessing='TRAIN_ONLY', test_reselection=False,
                          prior_test_exposure_stages=['CLASSICAL'] if stage == 'DEEP' else [],
                          global_pooling='ALL_PREPARED_COMPATIBLE_NODES_WITH_OWN_VALID_ORIGINS',
                          geometry_scope='SYNCHRONOUS_COHORT_GRAPH_NOT_ALL_STATION_GLOBAL_GRAPH')
        result[stage] = dict(definition=definition, stage_plan_sha256=digest(definition))
    return result


def _campaign_id(expansion_id, case_id, stage):
    return 'fusion-'+digest([expansion_id, case_id, stage])[:24]


def _blank_stage(specs, *, status='WAITING_PREPARATION'):
    return dict(status=status, campaign_available=False, plan_sha256=None,
                total_candidates=len(specs), new_fit_candidates=sum(s['reference_stage'] is None for s in specs),
                evaluated_reference_candidates=sum(s['reference_stage'] is not None for s in specs),
                completed_candidates=0, failed_candidates=0, blocked_candidates=0,
                selection_frozen=False, test_evaluated=False, report_sha256=None)


def create_expansion(*, root=None, data_root=None):
    """Freeze the whole inventory and both stage protocols before source fits."""
    inventory = catalog().private_catalog(root=data_root)
    definitions = stage_definitions()
    protocol = dict(schema_version='fusion-expansion-protocol-2', inventory_sha256=inventory['inventory_sha256'],
                    catalog_sha256=inventory['catalog_sha256'], stages=definitions,
                    training_config=dict(max_epochs=300, min_epochs=30, patience=20, learning_rate=.001,
                                         batch_size=128, hidden_size=16, synthetic_only=False),
                    seeds=SEEDS,max_epochs=300,min_epochs=30,patience=20,learning_rate=.001,batch_size=128,hidden_size=16,
                    checkpoint_metric='NODE_MACRO_TRAIN_STANDARDIZED_VALIDATION_MSE_OR_CIRCULAR_CHORD_MSE',
                    group_selection_metric='NODE_MACRO_NATIVE_TYPED_MAE_EQUAL_FIXED_SEEDS',
                    optimizer_weighting='UNIFORM_TRAIN_ROWS',source_scaling='TRAIN_ONLY',test_used_for_selection=False,
                    station_generalization='KNOWN_NODE_FORECASTING_HELD_OUT_SITE_NOT_EXECUTED',no_future_neighbor_observations=True,
                    scheduling='READY_SOURCE_CLASSICAL_ROUND_ROBIN_ALL_PREPARATION_AND_CLASSICAL_BEFORE_DEEP',
                    official_test_end='2026-07-01T00:00:00', diagnostic_end='2026-07-10T00:00:00',
                    project_unseen_test_claimed=False, seed_policy=SEEDS, production_approved=False,
                    global_pooling='RAGGED_NODE_ROWS_NO_ALL_NODE_INTERSECTION',
                    source_code_independence_unverified=True, minimum_free_disk_bytes=10*1024**3)
    frozen = dict(protocol=protocol, environment=_environment(),
                  catalog_cases=[{k: c.get(k) for k in ('case_id', 'spec_sha256', 'target_item', 'target_type',
                     'source', 'grain', 'node_ids', 'node_count', 'layout', 'case_kind', 'protocol_id', 'status', 'reason_codes')}
                     for c in inventory['cases']],
                  inventory_summary=inventory['summary'], data_root=str(Path(data_root or data().ROOT).resolve()),
                  training_config=protocol['training_config'])
    identifier = 'fexp-'+digest(frozen)[:24]
    folder = _directory(identifier, root=root)
    plan_sha = save(folder/'preparation-plan.json', frozen, immutable=True)
    if not (folder/'status.json').exists():
        rows = []
        for c in frozen['catalog_cases']:
            rows.append(dict(c, cohort_id=c['case_id'], status='WAITING_PREPARATION', dataset_id=None,
                             dataset_manifest_sha256=None, campaign_ids={s: _campaign_id(identifier, c['case_id'], s) for s in STAGES},
                             stage_status={s: _blank_stage(definitions[s]['definition']['candidate_specs']) for s in STAGES}))
        save(folder/'status.json', dict(schema_version=VERSION, expansion_id=identifier, status='QUEUED',
             phase='PREPARING_ALL_CASES', created_at=base.now(), updated_at=base.now(),
             preparation_plan_sha256=plan_sha, execution_plan_sha256=None, prepared_cases=0,
             total_cases=len(rows), cases=rows, model_fits=0, attempted_candidates=0, test_evaluated_campaigns=0,
             all_requested_items=inventory['summary'], markers=MARKERS))
    return get_expansion(identifier, root=root)


def _read_expansion(expansion_id, root=None):
    folder = _directory(expansion_id, root=root)
    try:
        state, plan = read(folder/'status.json'), read(folder/'preparation-plan.json')
    except FileNotFoundError:
        raise ExpansionBenchmarkError('FUSION_EXPANSION_NOT_FOUND', 404) from None
    if sha(folder/'preparation-plan.json') != state['preparation_plan_sha256']:
        raise ExpansionBenchmarkError('FUSION_EXPANSION_PLAN_CHANGED', 409)
    return folder, state, plan


def _publish_state(folder, state):
    state['updated_at'] = base.now()
    state['prepared_cases'] = sum(bool(c.get('dataset_manifest_sha256')) for c in state['cases'])
    state['test_evaluated_campaigns'] = sum(bool(c['stage_status'][s]['test_evaluated']) for c in state['cases'] for s in STAGES)
    counts = {}
    for stage in STAGES:
        values = [c['stage_status'][stage] for c in state['cases']]
        counts[stage] = dict(total=len(values), eligible=sum(v['status'] != 'BLOCKED_PREPARATION' for v in values),
              completed=sum(v['test_evaluated'] for v in values), failed=sum(v['status']in {'FAILED','FAILED_STAGE_INPUT'} for v in values),
              validation_closed_cases=sum(v['selection_frozen']for v in values),
              test_evaluated_cases=sum(v['test_evaluated']for v in values),
              blocked=sum(v['status'].startswith('BLOCKED_') for v in values))
    state['stage_counts'] = counts
    save(folder/'status.json', state)


def get_expansion(expansion_id, *, case_ids=None, root=None):
    folder, state, plan = _read_expansion(expansion_id, root)
    rows = state['cases']
    if case_ids is not None:
        if (not isinstance(case_ids, list) or not 1 <= len(case_ids) <= 50 or len(set(case_ids)) != len(case_ids)
                or any(not isinstance(cid, str) or not CASE_ID.fullmatch(cid) for cid in case_ids)):
            raise ExpansionBenchmarkError('EXPANSION_CASE_SELECTION_INVALID', 422)
        by_id = {c['case_id']: c for c in rows}
        if set(case_ids)-set(by_id):
            raise ExpansionBenchmarkError('EXPANSION_CASE_NOT_FOUND', 404)
        selected = [by_id[cid] for cid in case_ids]
    else:
        selected = rows[:50]
    counts = state.get('stage_counts')
    if counts is None:
        counts = {s: dict(total=len(rows), eligible=len(rows), completed=0, failed=0, blocked=0,validation_closed_cases=0,test_evaluated_cases=0) for s in STAGES}
    keys = ('status', 'phase', 'created_at', 'updated_at', 'prepared_cases', 'total_cases', 'model_fits','attempted_candidates',
            'test_evaluated_campaigns', 'preparation_plan_sha256', 'execution_plan_sha256', 'resource', 'current_case_id', 'current_stage')
    return dict(schema_version=VERSION, expansion_id=expansion_id, scope_version='ALL_CHANNELS_V2',
                **{k: state[k] for k in keys if k in state},
                catalog_sha256=plan['protocol']['catalog_sha256'], inventory_sha256=plan['protocol']['inventory_sha256'],
                stage_counts=counts, cases=selected, returned_rows=len(selected), offset=0,
                inventory_summary=plan['inventory_summary'], protocol=plan['protocol'], markers=MARKERS)


def list_expansions(*, root=None):
    rows = []
    for folder in sorted(Path(root or ROOT).glob('fexp-*')):
        if not (folder/'status.json').is_file():
            continue
        value = get_expansion(folder.name, root=root)
        rows.append({k: v for k, v in value.items() if k not in ('cases', 'protocol', 'markers')})
    return dict(schema_version=VERSION, expansions=rows, markers=MARKERS)


def _manifest(dataset_id, expected, data_root):
    folder, manifest = _io(data()._manifest,dataset_id, expected, Path(data_root))
    return manifest


def _metadata(manifest):
    m = manifest['metadata']
    nodes = manifest['nodes']
    return dict(m, target_type=manifest['target_type'], target_components=manifest['target_components'],
                node_ids=[n['node_id'] for n in nodes],
                source_ids=[n['source']+':'+n['station']+':'+digest(n['grain']) for n in nodes],
                coordinates=[[n['coordinates']['latitude'], n['coordinates']['longitude']] if n.get('coordinates') else None for n in nodes],
                coordinate_evidence=[n.get('coordinate_evidence') for n in nodes],
                dataset_id=manifest['dataset_id'], lookback_steps=manifest['spec']['protocol']['lookback_steps'],
                clock_basis=manifest['clock_basis'], historical_coordinates_approved=False,
                physical_approved=False, production_approved=False)


def _prepare_all(folder, state, plan, *, max_cases=None):
    """Adopt A's authoritative receipts. This process never writes data state."""
    path=Path(plan['data_root'])/'preparation-index.json'
    index=read(path)if path.is_file()else{}
    processed = 0
    for row in state['cases']:
        if row['status'] in {'READY_TRAIN_VALIDATION', 'BLOCKED_PREPARATION'}:
            continue
        if max_cases is not None and processed >= max_cases:
            return False
        receipt=index.get(row['case_id'],{})
        if receipt.get('status')=='READY_TRAIN_VALIDATION':
            manifest=_manifest(receipt['dataset_id'],receipt['manifest_sha256'],plan['data_root'])
            if manifest['binding']['case_spec_sha256']!=row['spec_sha256']:
                raise ExpansionBenchmarkError('PREPARED_CASE_SPEC_CHANGED',409)
            row.update(status='READY_TRAIN_VALIDATION',dataset_id=receipt['dataset_id'],
                       dataset_manifest_sha256=receipt['manifest_sha256'],reason_codes=[],
                       actual_node_count=manifest['node_count'],excluded_node_count=len(manifest.get('excluded_nodes_before_fit',[])))
        elif receipt.get('status')=='BLOCKED_ACTUAL_PREPARATION':
            row.update(status='BLOCKED_PREPARATION',reason_codes=receipt.get('reason_codes',[]))
            for stage in STAGES:
                row['stage_status'][stage]['status'] = 'BLOCKED_PREPARATION'
        else:
            row['status']=receipt.get('status','WAITING_PREPARATION')
            row['reason_codes']=receipt.get('reason_codes',[])
        processed += 1
    state['preparation_snapshot_sha256']=sha(path)if path.is_file()else None
    _publish_state(folder,state)
    return all(c['status']in {'READY_TRAIN_VALIDATION','BLOCKED_PREPARATION'}for c in state['cases'])


def _freeze_execution(folder, state, plan, root):
    enrolled = [{k: c[k] for k in ('case_id', 'dataset_id', 'dataset_manifest_sha256', 'campaign_ids')}
                | {'case_spec_sha256': c['spec_sha256']} for c in state['cases'] if c.get('dataset_manifest_sha256')]
    for row in state['cases']:
        if not row.get('dataset_manifest_sha256'):
            continue
        if all(row['stage_status'][s].get('campaign_available')for s in STAGES):
            continue
        execution = dict(schema_version='fusion-expansion-execution-plan-1',expansion_id=state['expansion_id'],
            catalog_sha256=plan['protocol']['catalog_sha256'],preparation_plan_sha256=state['preparation_plan_sha256'],
            environment_sha256=digest(plan['environment']),enrolled_cases=[c for c in enrolled if c['case_id']==row['case_id']],
            whole_catalog_declared_case_count=len(state['cases']),stages=plan['protocol']['stages'])
        execution_path=folder/'case-plans'/row['case_id']/'execution-plan.json'
        execution_sha=save(execution_path,execution,immutable=True)
        manifest = _manifest(row['dataset_id'], row['dataset_manifest_sha256'], plan['data_root'])
        for stage in STAGES:
            directory = _directory(row['campaign_ids'][stage], root=root, campaign=True)
            stage_plan = dict(schema_version='fusion-expansion-stage-plan-1', campaign_id=directory.name,
                expansion_id=state['expansion_id'], case_id=row['case_id'], cohort_id=row['case_id'], stage=stage,
                dataset_id=row['dataset_id'], dataset_manifest_sha256=row['dataset_manifest_sha256'],
                expansion_plan_path=str(execution_path.resolve()), expansion_plan_sha256=execution_sha,
                stage_plan_sha256=execution['stages'][stage]['stage_plan_sha256'],
                candidates=execution['stages'][stage]['definition']['candidate_specs'],
                environment=plan['environment'], environment_sha256=digest(plan['environment']),
                training_config=plan['training_config'], data_root=plan['data_root'], metadata=_metadata(manifest),
                classical_campaign_id=row['campaign_ids']['CLASSICAL'], protocol=plan['protocol'])
            stage_plan['window']=manifest['window']
            stage_sha = save(directory/'plan.json', stage_plan, immutable=True)
            if not (directory/'status.json').exists():
                save(directory/'status.json', dict(status='QUEUED' if stage == 'CLASSICAL' else 'WAITING_CLASSICAL_BREADTH',
                    phase=stage, plan_sha256=stage_sha, created_at=state['created_at'], updated_at=base.now(),
                    selection_frozen=False, test_evaluated=False, selected_by_horizon={}, selected_by_node_horizon={},
                    validation_snapshot_sha256=None, report_sha256=None, comparison_sha256=None,
                    reliability_sha256=None, models=[], completed_candidates=0, failed_candidates=0, blocked_candidates=0,
                    fit_calls=0,successful_model_artifacts=0,pair_population_sha256={}, pair_population_sha256_by_node={}))
            row['stage_status'][stage].update(campaign_available=True, plan_sha256=stage_sha,
                                             status=read(directory/'status.json')['status'])
    _publish_state(folder, state)


class WindowRows:
    """Select exact rows, nodes and features without copying the whole x cube."""
    def __init__(self, source, *, rows=None, nodes=None, features=None, flatten=False):
        self.source = source
        self.rows = np.arange(len(source)) if rows is None else np.asarray(rows, dtype=int)
        self.nodes = list(range(source.shape[1])) if nodes is None else list(nodes)
        self.features = source.shape[-1] if features is None else features
        self.flatten = flatten
        size = len(self.rows)*len(self.nodes) if flatten else len(self.rows)
        self.shape = (size, 1 if flatten else len(self.nodes), source.shape[2], self.features)
        self.ndim = 4

    def __len__(self): return self.shape[0]

    def __getitem__(self, index):
        scalar = isinstance(index, (int, np.integer))
        if isinstance(index,slice):selected=np.fromiter(range(*index.indices(len(self))),dtype=np.int64)
        elif scalar:
            i=int(index);i=i+len(self)if i<0 else i
            if not 0<=i<len(self):raise IndexError(i)
            selected=np.asarray([i])
        else:
            raw=np.asarray(index)
            if raw.dtype==bool:
                if raw.ndim!=1 or len(raw)!=len(self):raise IndexError('Boolean row shape changed')
                selected=np.flatnonzero(raw)
            elif np.issubdtype(raw.dtype,np.integer):selected=raw.reshape(-1)
            else:raise IndexError('Integer exact row selection required')
            selected=np.where(selected<0,selected+len(self),selected)
            if (selected<0).any()or(selected>=len(self)).any():raise IndexError('Row outside window')
        if self.flatten:
            origin = selected//len(self.nodes)
            positions = selected % len(self.nodes)
            # Read duplicate origin rows once; no lazy view batch exceeds512.
            unique, inverse = np.unique(origin, return_inverse=True)
            values = np.asarray(self.source[self.rows[unique]])
            result = values[inverse, np.asarray(self.nodes)[positions]][:, None, :, :self.features]
        else:
            result = np.asarray(self.source[self.rows[selected]])[:, self.nodes, :, :self.features]
        return result[0] if scalar else result


def _packet(plan, split):
    if split=='TEST':
        release_path=Path(plan['data_root'])/plan['dataset_id']/'test-release.json'
        release=read(release_path)
        if any(release.get(k)!=plan[k]for k in ('dataset_id','case_id','dataset_manifest_sha256','expansion_plan_sha256')):
            raise ExpansionBenchmarkError('TEST_RELEASE_CONTEXT_CHANGED',409)
    result=_io(data().load_split,plan['dataset_id'], split, expected_manifest_sha256=plan['dataset_manifest_sha256'],
                             output_root=plan['data_root'], allow_test=split == 'TEST', lazy=True)
    validate_packet(result,plan,split)
    return result


def validate_packet(packet,plan,split):
    meta=plan['metadata'];x,y=packet['x'],packet['y'];count=len(y);ragged='row_node_ids'in packet
    nodes=1 if ragged else len(meta['node_ids']);D=len(meta['target_components']);H=len(meta['horizons_minutes'])
    if(x.shape!=(count,nodes,meta['lookback_steps'],len(meta['feature_ids']))or y.shape!=(count,nodes,H,D)
       or count<1 or not np.isfinite(y).all()):raise ExpansionBenchmarkError('EXPANSION_FIXED_PACKET_SHAPE_OR_VALUES',409)
    if(packet['origin_times'].shape!=(count,)or packet['target_times'].shape!=(count,H)or packet['pair_ids'].shape!=(count,)
       or len(set(packet['pair_ids'].tolist()))!=count):raise ExpansionBenchmarkError('EXPANSION_PAIR_AXES_INVALID',409)
    if ragged and(packet['row_node_ids'].shape!=(count,)or set(packet['row_node_ids'].tolist())!=set(meta['node_ids'])):
        raise ExpansionBenchmarkError('EXPANSION_RAGGED_NODE_IDENTITY_CHANGED',409)
    window=plan['window'];lo,hi={'TRAIN':('start','train_end'),'VALIDATION':('train_end','validation_end'),'TEST':('validation_end','end')}[split]
    origins=[native(t)for t in packet['origin_times']]
    for n in meta['node_ids']:
        values=[origins[i]for i in _node_rows(packet,meta,meta['node_ids'].index(n))]
        if values!=sorted(set(values)):raise ExpansionBenchmarkError('EXPANSION_NODE_ORIGINS_NOT_UNIQUE_ORDERED',409)
    for i,origin in enumerate(origins):
        if not native(window[lo])<=origin<native(window[hi])or origin-timedelta(seconds=(meta['lookback_steps']-1)*meta['cadence_seconds'])<native(window['start']):
            raise ExpansionBenchmarkError('EXPANSION_ORIGIN_SPLIT_OR_LOOKBACK_LEAKAGE',409)
        if any(native(t)!=origin+timedelta(minutes=h)or native(t)>=native(window[hi])for t,h in zip(packet['target_times'][i],meta['horizons_minutes'])):
            raise ExpansionBenchmarkError('EXPANSION_TARGET_SPLIT_LEAKAGE',409)
    return packet


def pair_hash(packet, *, mask=None):
    if mask is None: mask = np.arange(len(packet['pair_ids']))
    return digest(dict(pair_ids=packet['pair_ids'][mask].tolist(),
                       origin_times=packet['origin_times'][mask].tolist(), target_times=packet['target_times'][mask].tolist()))


def _node_rows(packet, meta, node_index):
    return np.flatnonzero(packet['row_node_ids'] == meta['node_ids'][node_index]) if 'row_node_ids' in packet else np.arange(len(packet['y']))


def _node_y(value, packet, node_index, meta, *, horizon=None):
    rows = _node_rows(packet, meta, node_index)
    result = value[rows, 0:1] if 'row_node_ids' in packet else value[:, node_index:node_index+1]
    return result if horizon is None else result[:, :, horizon:horizon+1]


def _metric_meta(meta, node_index, horizon=None):
    m = dict(meta, node_ids=[meta['node_ids'][node_index]])
    if horizon is not None: m['horizons_minutes'] = [meta['horizons_minutes'][horizon]]
    return m


def evaluate_packet(packet, prediction, baseline, meta):
    parts = []
    for ni, node in enumerate(meta['node_ids']):
        value = base.models().evaluate(_node_y(packet['y'], packet, ni, meta), _node_y(prediction, packet, ni, meta),
                                       _node_y(baseline, packet, ni, meta), _metric_meta(meta, ni))
        parts.append(dict(value['per_node'][0]))
    horizons = []
    for hi, minutes in enumerate(meta['horizons_minutes']):
        metrics = [p['per_horizon'][hi] for p in parts]
        horizons.append(dict(horizon_minutes=minutes, **_macro(metrics)))
    result = _macro(parts)
    return dict(metric_semantics_version='fusion-expansion-node-macro-1', global_=result,
                **{'global': result}, selection_loss=result['mae'], per_node=parts, per_horizon=horizons,
                weighting='EQUAL_EXACT_NODE_MEAN_TYPED_METRICS_NOT_ROW_WEIGHTED',
                population_policy='SAME_EXACT_ORIGIN_TARGET_PER_NODE_NO_FILL_NO_CANDIDATE_FILTER')


def _macro(parts):
    metrics = {}
    for key in ('mae', 'rmse', 'bias', 'r2', 'skill_vs_persistence', 'selection_loss'):
        values = [p.get(key) for p in parts]
        metrics[key] = float(np.mean(values)) if values and all(v is not None for v in values) else None
    metrics['samples'] = sum(p['samples'] for p in parts)
    return metrics


def _baseline(packet, meta):
    x = packet['x']; result = np.empty_like(packet['y'])
    for section in streaming.batches(len(x), 128):
        result[section] = np.repeat(np.asarray(x[section])[:, :, -1:, :len(meta['target_components'])], len(meta['horizons_minutes']), axis=2)
    return result


def _blocked(spec, manifest):
    if spec['feature_set'] == 'MULTIVARIATE' and len(manifest['features']) <= manifest['component_count']:
        return 'NO_ADDITIONAL_EXACT_COVARIATE_FEATURES'
    if spec['scope'] == 'POOLED' and manifest['node_count'] < 2:
        return 'SINGLE_NODE_CASE_HAS_NO_MULTI_STATION_POOLING'
    if spec['family'] in GRAPH:
        if manifest['spec']['layout'] == 'RAGGED_NODE_ROWS':
            return 'GRAPH_REQUIRES_SYNCHRONOUS_NODE_GEOMETRY_NOT_RAGGED_SLOT'
        if manifest['node_count'] < 3:
            return 'GRAPH_REQUIRES_AT_LEAST_THREE_ACTUAL_NODES'
        if any(not n.get('coordinates') for n in manifest['nodes']):
            return 'GRAPH_ACTUAL_NODE_COORDINATES_UNAVAILABLE'
    return None


def _training_views(packet, meta, spec, node=None):
    D = len(meta['target_components'])
    F = D if spec['feature_set'] == 'UNIVARIATE' else len(meta['feature_ids'])
    ragged = 'row_node_ids' in packet
    if node is not None:
        rows = _node_rows(packet, meta, node)
        x = WindowRows(packet['x'], rows=rows, nodes=[0 if ragged else node], features=F)
        y = _node_y(packet['y'], packet, node, meta)
        node_ids = np.repeat(meta['node_ids'][node], len(y))
        m = dict(meta, node_ids=[meta['node_ids'][node]], source_ids=[meta['source_ids'][node]],
                 coordinates=[meta['coordinates'][node]], coordinate_evidence=[meta['coordinate_evidence'][node]])
    else:
        x = WindowRows(packet['x'], features=F, flatten=not ragged)
        y = packet['y'] if ragged else packet['y'].reshape(-1, 1, packet['y'].shape[2], D)
        node_ids = packet['row_node_ids'] if ragged else np.tile(meta['node_ids'], len(packet['y']))
        m = dict(meta, node_ids=['RAGGED_ROW'], source_ids=[digest(meta['source_ids'])],
                 coordinates=None, coordinate_evidence=[], model_slot_node_ids=['RAGGED_ROW'],
                 all_node_ids=meta['node_ids'], physical_station_slot=False)
    m['feature_ids'] = meta['feature_ids'][:F]
    return x, y, np.asarray(node_ids), m


def _artifact_predict(result, packet, plan):
    meta = plan['metadata']; spec = result['spec']
    if result['implementation'] == 'FROZEN_SYNCHRONOUS_GRAPH':
        a = result['artifacts'][0]
        x = WindowRows(packet['x'], features=result['feature_count'])
        dense = np.concatenate([x[s] for s in streaming.batches(len(x), 128)])
        return base.models().load_model(a, metadata=result['model_metadata'][0]).predict(dense, metadata=result['model_metadata'][0])
    output = np.empty_like(packet['y'])
    for i, a in enumerate(result['artifacts']):
        node = i if spec['scope'] == 'LOCAL' else None
        x, _, _, m = _training_views(packet, meta, spec, node)
        values = streaming.load(a, metadata=m).predict(x)
        if node is None:
            output[:] = values.reshape(output.shape)
        elif 'row_node_ids' in packet:
            output[_node_rows(packet, meta, i)] = values
        else:
            output[:, i:i+1] = values
    return output


def _fit_candidate(directory, spec, train, validation, plan, progress):
    manifest = _manifest(plan['dataset_id'], plan['dataset_manifest_sha256'], plan['data_root'])
    meta = plan['metadata']; start = time.perf_counter()
    result = dict(dataset_id=plan['dataset_id'], dataset_manifest_sha256=plan['dataset_manifest_sha256'],
                  model_id=spec['model_id'], spec=spec, status='BLOCKED', artifacts=[])
    reason = _blocked(spec, manifest)
    if reason:
        return dict(result, reason=reason)
    if plan['training_config'].get('synthetic_only') is not False:
        raise ExpansionBenchmarkError('REAL_TRAINING_SYNTHETIC_BYPASS_FORBIDDEN', 409)
    out = np.empty_like(validation['y']); summaries=[]; model_meta=[];fit_calls=0
    def record_call():
        nonlocal fit_calls
        fit_calls+=1
        save(directory/'fit-calls.json',dict(fit_calls=fit_calls,model_id=spec['model_id'],stage=plan['stage'],test_used=False))
    graph = spec['family'] in GRAPH
    if graph:
        feature_count = len(meta['target_components']) if spec['feature_set'] == 'UNIVARIATE' else len(meta['feature_ids'])
        mx = dict(meta, feature_ids=meta['feature_ids'][:feature_count])
        # Synchronous graph tensors have the explicit independent256MiB cap.
        need = train['x'].shape[0]*int(np.prod(train['x'].shape[1:]))*8
        if need > 256*1024**2: raise ExpansionBenchmarkError('RESOURCE_WAIT_GRAPH_DENSE_TENSOR_BUDGET', 503)
        resource_guard(directory, matrix_bytes=need)
        tx = np.concatenate([WindowRows(train['x'], features=feature_count)[s] for s in streaming.batches(len(train['x']), 128)])
        vx = np.concatenate([WindowRows(validation['x'], features=feature_count)[s] for s in streaming.batches(len(validation['x']), 128)])
        cfg = {k: plan['training_config'][k] for k in ('max_epochs','min_epochs','patience','learning_rate','batch_size','hidden_size')}
        cfg.update(seed=spec['seed'], horizons_minutes=meta['horizons_minutes'], cadence_seconds=meta['cadence_seconds'], target_dimensions=len(meta['target_components']))
        record_call()
        fitted = base.models().fit_model(dict(model_id=spec['family'], parameters=spec['parameters'], scope='POOLED', config=cfg),
                      tx, train['y'], vx, validation['y'], mx, directory/'graph', callback=progress)
        result['artifacts'].append(fitted['artifact']); summaries.append(fitted['training_summary']); model_meta.append(mx)
        fresh = base.models().load_model(fitted['artifact'], metadata=mx).predict(vx, metadata=mx)
        if not np.allclose(fresh, fitted['validation_predictions'], rtol=1e-7, atol=1e-7):
            raise ExpansionBenchmarkError('GRAPH_FRESH_RELOAD_CHANGED_VALIDATION', 409)
        out[:] = fresh
        result.update(implementation='FROZEN_SYNCHRONOUS_GRAPH', feature_count=feature_count)
    else:
        for index in (range(len(meta['node_ids'])) if spec['scope'] == 'LOCAL' else [None]):
            tx, ty, tn, m = _training_views(train, meta, spec, index)
            vx, vy, vn, vm = _training_views(validation, meta, spec, index)
            if m != vm: raise ExpansionBenchmarkError('TRAIN_VALIDATION_MODEL_METADATA_CHANGED', 409)
            cfg = dict(plan['training_config'], seed=spec['seed'])
            record_call()
            fitted = streaming.fit(spec['family'], tx, ty, vx, vy, vn, m,
                        directory/('node-'+str(index) if index is not None else 'global'), parameters=spec['parameters'],
                        config=cfg, callback=progress, resource_guard=lambda: resource_guard(directory), train_row_node_ids=tn)
            result['artifacts'].append(fitted['artifact']); summaries.append(fitted['training_summary']); model_meta.append(m)
            if index is None: out[:] = fitted['validation_predictions'].reshape(out.shape)
            elif 'row_node_ids' in validation: out[_node_rows(validation, meta, index)] = fitted['validation_predictions']
            else: out[:, index:index+1] = fitted['validation_predictions']
        result['implementation'] = 'BATCH_STREAM_EXACT_NODE_ROWS'
    baseline = _baseline(validation, meta)
    result.update(status='SUCCEEDED', validation=evaluate_packet(validation, out, baseline, meta),
                  model_metadata=model_meta, training_summary=dict(node_summaries=[dict(node_id=(meta['node_ids'][i] if spec['scope'] == 'LOCAL' else 'ALL_ENROLLED_NODES'), training_summary=s, runtime=streaming.runtime()) for i,s in enumerate(summaries)]),
                  elapsed_seconds=time.perf_counter()-start, train_rows=len(train['y']), validation_rows=len(validation['y']),
                  fresh_checkpoint_reload_verified=True,fit_calls=fit_calls)
    result['validation_predictions'] = base.save_npz(directory/'validation.npz', prediction=out)
    result['artifact_bytes'] = sum(Path(a['path']).stat().st_size for a in result['artifacts'])
    return result


def _result(directory, spec, *, verify=True):
    path = directory/'models'/spec['model_id']/'result.json'
    if not path.is_file(): return None
    result = read(path)
    if result.get('spec') != spec:
        raise ExpansionBenchmarkError('CANDIDATE_SPEC_CHANGED', 409)
    if verify and result['status'] == 'SUCCEEDED':
        for a in result['artifacts']:
            if sha(a['path']) != a['sha256']: raise ExpansionBenchmarkError('MODEL_ARTIFACT_CHANGED', 409)
        d = result['validation_predictions']
        pred_directory=Path(result['reference_candidate_path']).parent if result.get('reference_candidate_path')else path.parent
        if result.get('reference_candidate_path')and sha(result['reference_candidate_path'])!=result['reference_candidate_sha256']:
            raise ExpansionBenchmarkError('REFERENCE_CANDIDATE_CHANGED',409)
        if sha(pred_directory/d['name']) != d['sha256']: raise ExpansionBenchmarkError('VALIDATION_PREDICTIONS_CHANGED', 409)
    return result


def _prediction_file(directory, spec, result):
    if result.get('reference_candidate_path'):
        path = Path(result['reference_candidate_path']).parent
    else: path = directory/'models'/spec['model_id']
    d=result['validation_predictions']; file=path/d['name']
    if sha(file)!=d['sha256']: raise ExpansionBenchmarkError('VALIDATION_PREDICTIONS_CHANGED',409)
    with np.load(file,allow_pickle=False) as arrays: return arrays['prediction'].copy()


def _public_model(spec, raw):
    result = {k: spec[k] for k in ('model_id','group_id','family','scope','feature_set','seed','parameters','reference_stage')}
    result.update(status=raw.get('status','QUEUED'))
    result.update({k:raw[k] for k in ('validation','test','elapsed_seconds','train_rows','validation_rows','reason','artifact_bytes') if k in raw})
    if raw.get('training_summary'): result['training_summary']=base._summary(raw['training_summary'])
    if raw.get('artifacts'): result['artifact_sha256']=digest([a['sha256'] for a in raw['artifacts']])
    return result


def _campaign_state(directory, plan, state, validation=None):
    models=[]; bindings={}
    for spec in plan['candidates']:
        raw=_result(directory,spec,verify=False) or {}
        models.append(_public_model(spec,raw))
        if raw.get('status')=='SUCCEEDED': bindings[spec['model_id']]=dict(result_sha256=sha(directory/'models'/spec['model_id']/'result.json'),predictions=raw['validation_predictions']['sha256'])
    state.update(updated_at=base.now(),models=models,
                 completed_candidates=sum(m['status']=='SUCCEEDED'for m in models),
                 failed_candidates=sum(m['status']=='FAILED'for m in models),
                 blocked_candidates=sum(m['status']=='BLOCKED'for m in models),
                 validation_snapshot_sha256=digest(bindings)if bindings else None,
                 artifact_bytes=sum(m.get('artifact_bytes',0)for m in models if not m['reference_stage']))
    state['fit_calls']=sum(read(p)['fit_calls']for s in plan['candidates']if not s['reference_stage']
                           for p in (directory/'models'/s['model_id']).rglob('fit-calls.json'))
    state['successful_model_artifacts']=sum(len((_result(directory,s,verify=False)or{}).get('artifacts',[]))for s in plan['candidates']if not s['reference_stage'])
    if validation is not None:
        state['pair_population_sha256']['VALIDATION']=pair_hash(validation)
        state['pair_population_sha256_by_node']['VALIDATION']={n:pair_hash(validation,mask=_node_rows(validation,plan['metadata'],i))for i,n in enumerate(plan['metadata']['node_ids'])}
    save(directory/'status.json',state)


def _select(directory,plan,results,validation):
    meta=plan['metadata']; groups=[]
    for gid in dict.fromkeys(s['group_id']for s in plan['candidates']):
        specs=[s for s in plan['candidates']if s['group_id']==gid]; first=specs[0]
        ok=all(results[s['model_id']]['status']=='SUCCEEDED'for s in specs)
        group={k:first[k]for k in ('group_id','family','scope','feature_set','parameters')}
        group.update(model_ids=[s['model_id']for s in specs],status='SUCCEEDED'if ok else'INCOMPLETE',validation={})
        if ok:
            per=[]
            for node in meta['node_ids']:
                for h in meta['horizons_minutes']:
                    values=[next(q for p in results[s['model_id']]['validation']['per_node']if p['node_id']==node for q in p['per_horizon']if q['horizon_minutes']==h)['mae']for s in specs]
                    per.append(dict(node_id=node,horizon_minutes=h,selection_loss_mean=float(np.mean(values)),selection_loss_std=float(np.std(values,ddof=1))if len(values)>1 else None))
            group['validation']=dict(selection_loss_mean=float(np.mean([p['selection_loss_mean']for p in per])),per_node_horizon=per,
                                     weighting='EQUAL_NODE_EQUAL_SEED_NATIVE_TYPED_MAE')
        groups.append(group)
    eligible=[g for g in groups if g['status']=='SUCCEEDED']
    if not any(g['family']=='Persistence'for g in eligible):raise ExpansionBenchmarkError('PERSISTENCE_BASELINE_REQUIRED_FOR_SELECTOR',409)
    by_node={}; global_selected={}
    for h in meta['horizons_minutes']:
        def score(g,node=None):return float(np.mean([r['selection_loss_mean']for r in g['validation']['per_node_horizon']if r['horizon_minutes']==h and(node is None or r['node_id']==node)]))
        global_selected[str(h)]=min(eligible,key=lambda g:(score(g),g['group_id']))['group_id']
        for node in meta['node_ids']:
            by_node.setdefault(node,{})[str(h)]=min(eligible,key=lambda g:(score(g,node),g['group_id']))['group_id']
    return groups,global_selected,by_node


def _close_and_test(directory,plan,state,results,validation,*,allow_test=True):
    groups,selected,by_node=_select(directory,plan,results,validation)
    proofs={};artifacts={}
    for spec in plan['candidates']:
        mid=spec['model_id'];path=directory/'models'/mid/'result.json';r=results[mid]
        proofs[mid]=dict(path=str(path.resolve()),sha256=sha(path),status=r['status']);artifacts[mid]=r['artifacts']
    selector=dict(schema_version='fusion-expansion-selector-1',case_id=plan['case_id'],dataset_id=plan['dataset_id'],
        dataset_manifest_sha256=plan['dataset_manifest_sha256'],expansion_plan_path=plan['expansion_plan_path'],
        expansion_plan_sha256=plan['expansion_plan_sha256'],stage=plan['stage'],stage_plan_sha256=plan['stage_plan_sha256'],
        selection_basis='VALIDATION_ONLY',all_candidates_closed=True,test_used=False,
        candidate_manifests=proofs,artifacts=artifacts,groups=groups,selected_by_horizon=selected,selected_by_node_horizon=by_node,
        validation_snapshot_sha256=state['validation_snapshot_sha256'])
    selector_sha=save(directory/'selector.json',selector,immutable=True)
    state.update(selection_frozen=True,selected_by_horizon=selected,selected_by_node_horizon=by_node,phase='MATERIALIZING_FROZEN_TEST',selector_sha256=selector_sha)
    if not allow_test:
        state.update(status='VALIDATION_CLOSED_WAITING_SOURCE_PREPARATION',phase='TEST_CLOSED_SHARED_SOURCE_WRITER_ACTIVE')
        save(directory/'status.json',state)
        return
    save(directory/'status.json',state)
    _io(data().materialize_test,plan['dataset_id'],expected_manifest_sha256=plan['dataset_manifest_sha256'],
         selector_path=directory/'selector.json',selector_sha256=selector_sha,output_root=plan['data_root'],benchmark_root=directory.parent)
    test=_packet(plan,'TEST');meta=plan['metadata'];baseline=_baseline(test,meta)
    successful=[s for s in plan['candidates']if results[s['model_id']]['status']=='SUCCEEDED']
    # One candidate per file: never stack every model's predictions in RAM.
    predictions=[]; report_models=[]
    for spec in successful:
        resource_guard(directory)
        mid=spec['model_id'];r=results[mid];pred=_artifact_predict(r,test,plan)
        d=base.save_npz(directory/'models'/mid/'test.npz',prediction=pred)
        predictions.append(dict(model_id=mid,name=str(Path('models')/mid/d['name']).replace('\\','/'),sha256=d['sha256']))
        report_models.append(dict(_public_model(spec,r),test=evaluate_packet(test,pred,baseline,meta)))
    axes={k:test[k]for k in ('origin_times','target_times','pair_ids','y')}
    axes['actual']=axes.pop('y')
    if 'row_node_ids'in test:axes['row_node_ids']=test['row_node_ids']
    comparison=base.save_npz(directory/'test-axes.npz',**axes)
    comparison['model_files']=predictions
    comparison_sha=digest(comparison)
    state['pair_population_sha256']['TEST']=pair_hash(test)
    state['pair_population_sha256_by_node']['TEST']={n:pair_hash(test,mask=_node_rows(test,meta,i))for i,n in enumerate(meta['node_ids'])}
    # Reliability is computed for fixed groups in a separate bounded pass.
    from app.services import fusion_expansion_reliability as ragged_reliability
    from app.services import fusion_reliability as sync_reliability
    baseline_gid=next(g['group_id']for g in groups if g['status']=='SUCCEEDED'and g['family']=='Persistence'and g['scope']=='LOCAL'and g['feature_set']=='UNIVARIATE')
    grouped={}
    # Pointwise intervals are restricted to preselected groups plus baseline
    # and graph/no-graph counterparts; all models still receive fixed TEST scores.
    chosen=set(selected.values())|{g for values in by_node.values()for g in values.values()}|{baseline_gid}
    chosen|={g['group_id']for g in groups if g['status']=='SUCCEEDED'and g['family']in GRAPH|{'TemporalGRU','TemporalCNN_NoGraph'}}
    for group in groups:
        if group['group_id']not in chosen or group['status']!='SUCCEEDED':continue
        values=[]
        for mid in group['model_ids']:
            d=next(p for p in predictions if p['model_id']==mid)
            with np.load(directory/d['name'],allow_pickle=False)as f:values.append(f['prediction'].copy())
        grouped[group['group_id']]=np.stack(values)
    kwargs=dict(kind=meta['target_type'],selected_by_horizon=selected,selected_by_station_horizon=by_node,n_resamples=2000)
    if 'row_node_ids'in test:
        reliability=ragged_reliability.build_report(test['y'],grouped,baseline_gid,test['origin_times'],test['target_times'],test['row_node_ids'],meta['horizons_minutes'],test['pair_ids'],**kwargs)
    else:
        reliability=sync_reliability.build_report(test['y'],grouped,baseline_gid,test['origin_times'],test['target_times'],meta['node_ids'],meta['horizons_minutes'],test['pair_ids'],**kwargs)
    reliability_payload=dict(schema_version='fusion-reliability-1',dataset_id=plan['dataset_id'],dataset_manifest_sha256=plan['dataset_manifest_sha256'],
                            selector_sha256=selector_sha,comparison_sha256=comparison_sha,report=reliability,markers=MARKERS)
    reliability_sha=save(directory/'reliability.json',reliability_payload,immutable=True)
    report=dict(schema_version='fusion-expansion-report-1',campaign_id=plan['campaign_id'],stage=plan['stage'],
                dataset_id=plan['dataset_id'],dataset_manifest_sha256=plan['dataset_manifest_sha256'],
                selector_sha256=selector_sha,comparison=comparison,comparison_sha256=comparison_sha,
                models=report_models,groups=groups,selected_by_horizon=selected,selected_by_node_horizon=by_node,
                reliability_sha256=reliability_sha,environment_sha256=plan['environment_sha256'],
                pair_population_sha256=state['pair_population_sha256'],pair_population_sha256_by_node=state['pair_population_sha256_by_node'],
                split_counts={s:len(p['y'])for s,p in [('TRAIN',_packet(plan,'TRAIN')),('VALIDATION',validation),('TEST',test)]},
                prior_test_exposure_stages=['CLASSICAL']if plan['stage']=='DEEP'else[],
                test_release_sha256=sha(Path(plan['data_root'])/plan['dataset_id']/'test-release.json'),
                optimality_claim=False,project_unseen_test_claimed=False,markers=MARKERS)
    report_sha=save(directory/'report.json',report,immutable=True)
    state.update(status='SUCCEEDED'if not state['failed_candidates']else'PARTIAL_FAILED_CANDIDATES',phase='TEST_EVALUATED',test_evaluated=True,
                 completed_at=base.now(),report_sha256=report_sha,comparison_sha256=comparison_sha,reliability_sha256=reliability_sha,
                 models=report_models,split_counts=report['split_counts'])
    save(directory/'status.json',state)


def _run_stage_campaign(campaign_id,*,root=None,max_candidates=None,allow_test=True):
    directory=_directory(campaign_id,root=root,campaign=True);plan=read(directory/'plan.json');state=read(directory/'status.json')
    if sha(directory/'plan.json')!=state['plan_sha256']:raise ExpansionBenchmarkError('STAGE_PLAN_CHANGED',409)
    _assert_environment(plan)
    if state['test_evaluated']or state['status']in {'BLOCKED_FROZEN_TEST_POPULATION','FAILED_STAGE_INPUT','BLOCKED_CLASSICAL_STAGE_INPUT'}:return state,0
    train,validation=_packet(plan,'TRAIN'),_packet(plan,'VALIDATION')
    count=0
    for spec in plan['candidates']:
        if _result(directory,spec) is not None:continue
        if max_candidates is not None and count>=max_candidates:
            state['status']='PAUSED_CANDIDATE_BOUNDARY';_campaign_state(directory,plan,state,validation);return state,count
        mid=spec['model_id'];candidate_dir=directory/'models'/mid;candidate_dir.mkdir(parents=True,exist_ok=True)
        state.update(status='RUNNING',phase='FITTING_'+plan['stage'],current_model_id=mid,training=None)
        _campaign_state(directory,plan,state,validation)
        if spec.get('reference_stage'):
            original=_directory(plan['classical_campaign_id'],root=root,campaign=True)/'models'/mid/'result.json'
            raw=read(original)
            result=dict(raw,spec=spec,reference_candidate_path=str(original.resolve()),reference_candidate_sha256=sha(original))
        else:
            try:
                resource_guard(directory)
                def progress(event):
                    state['training']=base.safe(event);state['updated_at']=base.now();save(directory/'status.json',state)
                attempt_dir=candidate_dir/('attempt-'+str(time.time_ns()));attempt_dir.mkdir()
                result=_fit_candidate(attempt_dir,spec,train,validation,plan,progress)
                if result.get('validation_predictions'):
                    result['validation_predictions']['name']=str(Path(attempt_dir.name)/result['validation_predictions']['name']).replace('\\','/')
            except Exception as error:
                code=getattr(error,'code',str(error)or type(error).__name__)
                if code.startswith(('RESOURCE_WAIT_HGB_FULL_MATRIX','RESOURCE_WAIT_GRAPH_DENSE_TENSOR')):
                    result=dict(dataset_id=plan['dataset_id'],dataset_manifest_sha256=plan['dataset_manifest_sha256'],model_id=mid,spec=spec,status='BLOCKED',
                                artifacts=[],reason=code,resource_scope='MODEL_IMPLEMENTATION_NOT_SOURCE_AVAILABILITY')
                elif code.startswith('RESOURCE_WAIT')or isinstance(error,PermissionError):
                    state.update(status='RESOURCE_WAIT',reason=code);_campaign_state(directory,plan,state,validation)
                    save(candidate_dir/('resource-wait-'+str(time.time_ns())+'.json'),dict(code=code,created_at=base.now()))
                    return state,count
                else:
                    result=dict(dataset_id=plan['dataset_id'],dataset_manifest_sha256=plan['dataset_manifest_sha256'],model_id=mid,spec=spec,status='FAILED',
                                artifacts=[],reason=code,error_type=type(error).__name__)
        save(candidate_dir/'result.json',result,immutable=True)
        count+=not bool(spec.get('reference_stage'))
        _campaign_state(directory,plan,state,validation)
        gc.collect()
    results={s['model_id']:_result(directory,s)for s in plan['candidates']}
    try:_close_and_test(directory,plan,state,results,validation,allow_test=allow_test)
    except Exception as error:
        code=getattr(error,'code',str(error)or type(error).__name__)
        if code.startswith('RESOURCE_WAIT')or isinstance(error,PermissionError):
            state.update(status='RESOURCE_WAIT',reason=code)
        else:
            state.update(status='BLOCKED_FROZEN_TEST_POPULATION'if 'POPULATION_INSUFFICIENT'in code else'FAILED_STAGE_INPUT',reason=code,
                         scope_limitation='NO_POPULATION_CHANGE_NO_TEST_RESELECTION')
        save(directory/'stage-failure.json',dict(code=code,status=state['status'],created_at=base.now(),selection_frozen=state['selection_frozen']))
        save(directory/'status.json',state)
    return state,count


@contextmanager
def lease(folder):
    with base.lease(folder):yield


def run_expansion(expansion_id,*,root=None,max_prepare_cases=None,max_candidates=None,prepare_only=False):
    folder,state,plan=_read_expansion(expansion_id,root)
    with lease(folder):
        _assert_environment(plan)
        preparation_complete=_prepare_all(folder,state,plan,max_cases=max_prepare_cases)
        _freeze_execution(folder,state,plan,root)
        if prepare_only:return get_expansion(expansion_id,root=root)
        used=0
        for stage in STAGES:
            if stage=='DEEP'and not preparation_complete:
                state.update(status='WAITING_AUTHORITATIVE_PREPARATION',phase='CLASSICAL_BREADTH_WHILE_SOURCE_PREPARES')
                _publish_state(folder,state);return get_expansion(expansion_id,root=root)
            state.update(status='RUNNING',phase='BREADTH_'+stage,current_stage=stage);_publish_state(folder,state)
            # Round-robin target/source first, deterministic before performance.
            pending=[c for c in state['cases']if c.get('dataset_manifest_sha256')]
            groups={}
            for c in pending:groups.setdefault((c['target_item'],c['source']),[]).append(c)
            ordered=[]
            while any(groups.values()):
                for key in sorted(groups):
                    if groups[key]:ordered.append(groups[key].pop(0))
            for row in ordered:
                if not row.get('dataset_manifest_sha256'):continue
                available=None if max_candidates is None else max_candidates-used
                if available is not None and available<=0:
                    state['status']='PAUSED_CANDIDATE_BOUNDARY';_publish_state(folder,state);return get_expansion(expansion_id,root=root)
                state['current_case_id']=row['case_id'];_publish_state(folder,state)
                if stage=='DEEP'and row['stage_status']['CLASSICAL']['status']in {'BLOCKED_FROZEN_TEST_POPULATION','FAILED_STAGE_INPUT'}:
                    row['stage_status']['DEEP'].update(status='BLOCKED_CLASSICAL_STAGE_INPUT',reason_codes=['CLASSICAL_FIXED_TEST_OR_INPUT_UNAVAILABLE'])
                    _publish_state(folder,state);continue
                old_calls=row['stage_status'][stage].get('fit_calls',0)
                try:outcome,number=_run_stage_campaign(row['campaign_ids'][stage],root=root,max_candidates=available,allow_test=preparation_complete)
                except Exception as error:
                    code=getattr(error,'code',str(error)or type(error).__name__)
                    if code.startswith('RESOURCE_WAIT')or isinstance(error,PermissionError):raise
                    directory=_directory(row['campaign_ids'][stage],root=root,campaign=True)
                    outcome=read(directory/'status.json');outcome.update(status='FAILED_STAGE_INPUT',reason=code)
                    save(directory/'stage-failure.json',dict(code=code,created_at=base.now(),status=outcome['status']))
                    save(directory/'status.json',outcome);number=0
                used+=number;state['attempted_candidates']+=number
                state['model_fits']+=outcome.get('fit_calls',0)-old_calls
                keys=('status','plan_sha256','completed_candidates','failed_candidates','blocked_candidates','selection_frozen','test_evaluated','report_sha256')
                row['stage_status'][stage].update({k:outcome[k]for k in keys});row['stage_status'][stage]['campaign_available']=True
                row['stage_status'][stage]['fit_calls']=outcome.get('fit_calls',0)
                if outcome.get('reason'):row['stage_status'][stage]['reason_codes']=[outcome['reason']]
                state['resource']=resource_guard(folder);_publish_state(folder,state)
                if not outcome['test_evaluated']and outcome['status']not in {'BLOCKED_FROZEN_TEST_POPULATION','FAILED_STAGE_INPUT','BLOCKED_CLASSICAL_STAGE_INPUT','VALIDATION_CLOSED_WAITING_SOURCE_PREPARATION'}:
                    state['status']=outcome['status'];_publish_state(folder,state);return get_expansion(expansion_id,root=root)
        state.update(status='PARTIAL_SCOPE_DECLARED_QUEUE_CLOSED',phase='ALL_DECLARED_STAGES_CLOSED',completed_at=base.now(),
                     full_inventory_success=False,scope_limitation='NONAPPLICABLE_SOURCE_TYPES_MISSING_INPUT_AND_GEOMETRY_REMAIN_EXPLICIT')
        _publish_state(folder,state)
        return get_expansion(expansion_id,root=root)


def get_campaign(campaign_id,*,root=None):
    directory=_directory(campaign_id,root=root,campaign=True)
    try:state,plan=read(directory/'status.json'),read(directory/'plan.json')
    except FileNotFoundError:raise ExpansionBenchmarkError('FUSION_EXPANSION_CAMPAIGN_NOT_PREPARED',404)from None
    if sha(directory/'plan.json')!=state['plan_sha256']:raise ExpansionBenchmarkError('STAGE_PLAN_CHANGED',409)
    manifest=_manifest(plan['dataset_id'],plan['dataset_manifest_sha256'],plan['data_root']);meta=plan['metadata']
    keys=('status','phase','plan_sha256','created_at','updated_at','completed_at','current_model_id','training','selection_frozen','test_evaluated',
          'selected_by_horizon','selected_by_node_horizon','validation_snapshot_sha256','report_sha256','comparison_sha256','reliability_sha256',
          'pair_population_sha256','pair_population_sha256_by_node','completed_candidates','failed_candidates','blocked_candidates','artifact_bytes')
    groups=read(directory/'selector.json')['groups']if state['selection_frozen']else[]
    dataset=dict(dataset_id=plan['dataset_id'],manifest_sha256=plan['dataset_manifest_sha256'],target_type=meta['target_type'],
            representation=meta['representation'],target_components=meta['target_components'],features=manifest['features'],node_ids=meta['node_ids'],
            nodes=[{k:n.get(k)for k in ('station','source','grain','coordinates','coordinate_evidence')}for n in manifest['nodes']],
            lookback_steps=meta['lookback_steps'],horizons_minutes=meta['horizons_minutes'],clock_basis=meta['clock_basis'],window=manifest['window'],
            split_counts=state.get('split_counts',{s:d['rows']for s,d in manifest['splits'].items()}),split_coverage={s:d.get('details',d.get('coverage',{}))for s,d in manifest['splits'].items()},
            source_units_approved=False,layout=manifest['spec']['layout'],declared_node_count=len(manifest['declared_nodes']),
            excluded_nodes_before_fit=[dict(node_id=n['node_id'],reason_codes=n['reason_codes'])for n in manifest.get('excluded_nodes_before_fit',[])])
    return dict(schema_version='fusion-benchmark-1',scope_version='ALL_CHANNELS_V2',campaign_id=campaign_id,
        expansion_id=plan['expansion_id'],cohort_id=plan['cohort_id'],case_id=plan['case_id'],stage=plan['stage'],
        **{k:state.get(k)for k in keys},environment_sha256=plan['environment_sha256'],dataset=dataset,
        protocol=plan['protocol'],models=state['models'],groups=groups,total_candidates=len(plan['candidates']),
        new_fit_candidates=sum(s['reference_stage']is None for s in plan['candidates']),
        evaluated_reference_candidates=sum(s['reference_stage']is not None for s in plan['candidates']),
        not_applicable=[],optimality_claim=False,markers=MARKERS)


def get_reliability(campaign_id,*,root=None):
    public=get_campaign(campaign_id,root=root);directory=_directory(campaign_id,root=root,campaign=True)
    if not public['test_evaluated']:raise ExpansionBenchmarkError('FUSION_TEST_NOT_READY',409)
    if sha(directory/'reliability.json')!=public['reliability_sha256']:raise ExpansionBenchmarkError('RELIABILITY_CHANGED',409)
    return dict(read(directory/'reliability.json'),campaign_id=campaign_id,report_sha256=public['report_sha256'],
                reliability_sha256=public['reliability_sha256'],stage=public['stage'],scope_version='ALL_CHANNELS_V2',
                expansion_id=public['expansion_id'],case_id=public['case_id'])


def compare(campaign_id,expected_report_sha256,expected_pair_population_sha256,stage,model_ids=None,node_index=0,
            horizon_hours=1,split='TEST',limit=2000,offset=0,*,root=None):
    public=get_campaign(campaign_id,root=root);directory=_directory(campaign_id,root=root,campaign=True);plan=read(directory/'plan.json');meta=plan['metadata']
    if stage!=plan['stage']:raise ExpansionBenchmarkError('FUSION_EXPANSION_STAGE_MISMATCH',409)
    if(type(node_index)is not int or not 0<=node_index<len(meta['node_ids'])or type(limit)is not int or not 1<=limit<=2000
       or type(offset)is not int or not 0<=offset<=10000000 or type(horizon_hours)not in(int,float)or horizon_hours*60 not in meta['horizons_minutes']
       or split not in {'VALIDATION','TEST'}):raise ExpansionBenchmarkError('FUSION_COMPARE_SCOPE_INVALID',422)
    if split=='TEST'and not public['test_evaluated']:raise ExpansionBenchmarkError('FUSION_TEST_NOT_READY',409)
    expected=public['report_sha256']if split=='TEST'else public['validation_snapshot_sha256']
    if not expected or expected!=expected_report_sha256:raise ExpansionBenchmarkError('FUSION_REPORT_STALE',409)
    node=meta['node_ids'][node_index]
    if public['pair_population_sha256_by_node'].get(split,{}).get(node)!=expected_pair_population_sha256:
        raise ExpansionBenchmarkError('FUSION_PAIR_POPULATION_STALE',409)
    candidates={s['model_id']:s for s in plan['candidates']};available=[m['model_id']for m in public['models']if m['status']=='SUCCEEDED']
    selected=model_ids or available[:30]
    if not isinstance(selected,list)or not 1<=len(selected)<=30 or len(set(selected))!=len(selected)or set(selected)-set(available):
        raise ExpansionBenchmarkError('FUSION_COMPARE_MODELS_INVALID',422)
    if split=='TEST':
        if sha(directory/'report.json')!=public['report_sha256']:raise ExpansionBenchmarkError('FUSION_REPORT_CHANGED',409)
        report=read(directory/'report.json');d=report['comparison']
        if sha(directory/d['name'])!=d['sha256']or sha(directory/'selector.json')!=report['selector_sha256']:raise ExpansionBenchmarkError('COMPARISON_OR_SELECTOR_CHANGED',409)
        with np.load(directory/d['name'],allow_pickle=False)as f:
            packet={k:f[k]for k in f.files};packet['y']=packet.pop('actual')
        def prediction(mid):
            desc=next(v for v in d['model_files']if v['model_id']==mid);p=directory/desc['name']
            if sha(p)!=desc['sha256']:raise ExpansionBenchmarkError('TEST_PREDICTION_CHANGED',409)
            with np.load(p,allow_pickle=False)as f:return f['prediction'].copy()
        comparison_sha=report['comparison_sha256'];snapshot_sha=d['sha256']
    else:
        packet=_packet(plan,'VALIDATION')
        def prediction(mid):return _prediction_file(directory,candidates[mid],_result(directory,candidates[mid]))
        comparison_sha=expected;snapshot_sha=expected
    if pair_hash(packet)!=public['pair_population_sha256'][split]or pair_hash(packet,mask=_node_rows(packet,meta,node_index))!=expected_pair_population_sha256:
        raise ExpansionBenchmarkError('COMPARISON_POPULATION_CHANGED',409)
    h=meta['horizons_minutes'].index(horizon_hours*60);indices=_node_rows(packet,meta,node_index)
    baseline_id=next(mid for mid in available if candidates[mid]['family']=='Persistence'and candidates[mid]['scope']=='LOCAL'and candidates[mid]['feature_set']=='UNIVARIATE')
    baseline=_node_y(prediction(baseline_id),packet,node_index,meta,horizon=h)
    actual=_node_y(packet['y'],packet,node_index,meta,horizon=h);m=_metric_meta(meta,node_index,h)
    metrics=[];preds={}
    for mid in selected:
        value=_node_y(prediction(mid),packet,node_index,meta,horizon=h)
        metrics.append(dict(model_id=mid,**base.models().evaluate(actual,value,baseline,m)['global']))
        preds[mid]=value[offset:offset+limit,0,0]
    rows=[]
    for j,i in enumerate(indices[offset:offset+limit]):
        rows.append(dict(pair_id=str(packet['pair_ids'][i]),origin_time=str(packet['origin_times'][i]),target_time=str(packet['target_times'][i,h]),
                         actual=actual[offset+j,0,0].tolist(),predictions={mid:values[j].tolist()for mid,values in preds.items()}))
    return dict(schema_version='fusion-comparison-1',scope_version='ALL_CHANNELS_V2',campaign_id=campaign_id,
        expansion_id=plan['expansion_id'],case_id=plan['case_id'],cohort_id=plan['cohort_id'],stage=stage,
        dataset_id=plan['dataset_id'],dataset_manifest_sha256=plan['dataset_manifest_sha256'],report_sha256=expected,
        snapshot_sha256=snapshot_sha,split=split,node_index=node_index,node_id=node,horizon_hours=horizon_hours,
        target_type=meta['target_type'],target_components=meta['target_components'],rows=rows,metrics=metrics,
        pair_population_sha256=expected_pair_population_sha256,global_pair_population_sha256=public['pair_population_sha256'][split],
        metrics_scope='ENTIRE_FIXED_SPLIT_POPULATION_NOT_DISPLAY_PAGE',selected_group_id=public['selected_by_node_horizon'].get(node,{}).get(str(int(horizon_hours*60))),
        selection_basis='VALIDATION_ONLY'if public['selection_frozen']else'VALIDATION_NOT_FROZEN',comparison_sha256=comparison_sha,
        total_rows=len(indices),returned_rows=len(rows),offset=offset,markers=MARKERS)
