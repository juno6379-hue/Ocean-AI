"""Paired, native-calendar block uncertainty for frozen forecast comparisons.

All nodes and the fixed trained seeds stay together when an origin block is
resampled. These are pointwise descriptive intervals conditional on the supplied
TEST and models, not calibrated probabilities of correctness or model selection.
No fitting, selection, interpolation, source approval or operating writes occur.
"""
from __future__ import annotations

from datetime import datetime, timedelta
import hashlib
import json
import math

import numpy as np


VERSION = 'fusion-paired-calendar-block-reliability-1'
PROTOCOL = dict(
    primary_block_days=7, sensitivity_block_days=[3, 14], bootstrap_replicates=2000,
    seed=20261209, confidence_level=.95, minimum_nonempty_blocks=8,
    resampling='PAIRED_NONOVERLAPPING_NATIVE_CALENDAR_BLOCKS_ALL_NODES_ALL_FIXED_SEEDS',
    point_statistic='EQUAL_STATION_MEAN_RMSE_OVER_FIXED_TRAINED_SEEDS',
    selection='PREVIOUSLY_FROZEN_VALIDATION_ONLY_NO_TEST_RESELECTION',
    simultaneous_intervals=False, familywise_error_control_claimed=False,
    source_units_approved=False, operational_writes=0,
    references=[
        'https://scores.readthedocs.io/en/stable/tutorials/Block_Bootstrapping.html',
        'https://doi.org/10.1175/JTECH-D-20-0069.1',
    ],
)


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     allow_nan=False).encode()).hexdigest()


def _native(value):
    if not isinstance(value, (str, np.str_)):
        raise ValueError('RELIABILITY_NATIVE_CLOCK_REQUIRED')
    stamp = datetime.fromisoformat(str(value))
    if stamp.tzinfo is not None or stamp.microsecond:
        raise ValueError('RELIABILITY_NATIVE_CLOCK_OFFSET_OR_SUBSECOND')
    return stamp


def _kind(value):
    kinds = {'SCALAR': 'SCALAR', 'CIRCULAR': 'CIRCULAR', 'CIRCULAR_DIRECTION': 'CIRCULAR',
             'CIRCULAR_DEGREES': 'CIRCULAR', 'VECTOR': 'VECTOR', 'VECTOR_UV': 'VECTOR',
             'VECTOR_UV_CONDITIONAL': 'VECTOR'}
    if value not in kinds:
        raise ValueError('RELIABILITY_TARGET_KIND_UNSUPPORTED')
    return kinds[value]


def _cube(value, shape):
    result = np.asarray(value, dtype=np.float64)
    if result.shape == shape:
        result = result[None]
    if result.ndim != 5 or result.shape[1:] != shape or not 1 <= len(result) <= 20:
        raise ValueError('RELIABILITY_COMMON_SEED_OR_POPULATION_SHAPE_MISMATCH')
    if not np.isfinite(result).all():
        raise ValueError('RELIABILITY_NONFINITE_PREDICTION')
    return result


def _errors(actual, prediction, kind):
    difference = prediction - actual[None]
    if kind == 'CIRCULAR':
        if (np.linalg.norm(actual, axis=-1) <= 1e-12).any() or (np.linalg.norm(prediction, axis=-1) <= 1e-12).any():
            raise ValueError('RELIABILITY_ZERO_DIRECTION_VECTOR')
        # Explicit component contract: [sin(theta), cos(theta)].
        angle = np.arctan2(prediction[..., 0], prediction[..., 1])
        truth = np.arctan2(actual[..., 0], actual[..., 1])
        error = (np.rad2deg(angle - truth[None]) + 180.) % 360. - 180.
        return error ** 2, np.abs(error), error
    if kind == 'SCALAR':
        error = difference[..., 0]
        return error ** 2, np.abs(error), error
    squared = np.sum(difference ** 2, axis=-1)
    return squared, np.sqrt(squared), difference


def _metrics(actual, predicted, kind):
    """One horizon; actual [O,N,D], prediction [S,O,N,D]."""
    squared, absolute, difference = _errors(actual, predicted, kind)
    per_seed_rmse = np.sqrt(squared.mean(axis=(1, 2)))
    per_seed_mae = absolute.mean(axis=(1, 2))
    result = dict(samples=int(actual.shape[0] * actual.shape[1]),
                  origins=int(actual.shape[0]), nodes=int(actual.shape[1]),
                  seed_replicates=int(len(predicted)), mae=float(per_seed_mae.mean()),
                  rmse=float(per_seed_rmse.mean()),
                  seed_rmse_values=per_seed_rmse.tolist(),
                  seed_rmse_std=float(per_seed_rmse.std(ddof=1)) if len(predicted) > 1 else None,
                  seed_variability='DESCRIPTIVE_FIXED_SEEDS_NOT_A_POPULATION_CONFIDENCE_INTERVAL')
    if kind == 'VECTOR':
        bias = difference.mean(axis=(0, 1, 2))
        result.update(bias=None, component_bias=bias.tolist(), vector_bias_norm=float(np.linalg.norm(bias)),
                      r2=None, bias_definition='SIGNED_COMPONENT_MEANS_AND_NORM_OF_MEAN_VECTOR',
                      error_definition='EUCLIDEAN_COMPONENT_ERROR_NORM')
    elif kind == 'CIRCULAR':
        sine, cosine = np.sin(np.deg2rad(difference)).mean(), np.cos(np.deg2rad(difference)).mean()
        result.update(bias=float(np.rad2deg(np.arctan2(sine, cosine))) if math.hypot(sine, cosine) > 1e-12 else None,
                      r2=None, bias_definition='CIRCULAR_MEAN_OF_WRAPPED_ERRORS',
                      error_definition='WRAPPED_PREDICTION_MINUS_ACTUAL_DEGREES_MINUS180_TO180')
    else:
        variance = float(np.sum((actual[..., 0] - actual[..., 0].mean()) ** 2))
        r2 = 1 - squared.sum(axis=(1, 2)) / variance if variance else None
        result.update(bias=float(difference.mean()), r2=float(r2.mean()) if r2 is not None else None,
                      bias_definition='MEAN_PREDICTION_MINUS_ACTUAL',error_definition='PREDICTION_MINUS_ACTUAL_NATIVE_NUMERIC')
    return result


def _blocks(origins, days):
    anchor = origins[0].replace(hour=0, minute=0, second=0)
    keys = np.asarray([(stamp - anchor).total_seconds() // (86400 * days) for stamp in origins], dtype=np.int64)
    # Empty calendar blocks stay gaps; never compress missing clocks into time.
    return [np.flatnonzero(keys == key) for key in np.unique(keys)]


def _block_rmse(squared, blocks, weights, aggregation='MICRO'):
    # squared [S,O,N,H]. The same weights are used for model and baseline.
    if aggregation == 'MACRO':
        sums = np.stack([squared[:, ids].sum(axis=1) for ids in blocks])
        counts = np.asarray([len(ids) for ids in blocks], dtype=np.float64)
        values = np.einsum('bk,ksnh->bsnh', weights, sums, optimize=True)
        return np.sqrt(values / (weights @ counts)[:, None, None, None]).mean(axis=(1, 2))
    sums = np.stack([squared[:, ids].sum(axis=(1, 2)) for ids in blocks])
    counts = np.asarray([len(ids) * squared.shape[2] for ids in blocks], dtype=np.float64)
    values = np.einsum('bk,ksh->bsh', weights, sums, optimize=True)
    return np.sqrt(values / (weights @ counts)[:, None, None]).mean(axis=1)


def _interval(values, confidence):
    finite = np.asarray(values)[np.isfinite(values)]
    if len(finite) < .95 * len(values):
        return None
    tail = (1 - confidence) / 2
    low, high = np.quantile(finite, [tail, 1 - tail], method='linear')
    return dict(low=float(low), high=float(high), confidence_level=confidence,
                finite_replicates=len(finite), method='PAIRED_CALENDAR_CLUSTER_PERCENTILE')


def paired_confidence(actual, predicted, baseline, origin_times, *, kind='SCALAR',
                      block_days=7, n_resamples=2000, seed=20261209, confidence=.95,
                      minimum_blocks=8, aggregation='MACRO'):
    """Return paired RMSE improvement/Skill intervals at each fixed horizon."""
    actual = np.asarray(actual, dtype=np.float64)
    if actual.ndim != 4 or not len(actual) or not np.isfinite(actual).all():
        raise ValueError('RELIABILITY_ACTUAL_COMMON_POPULATION_REQUIRED')
    kind = _kind(kind)
    if aggregation not in {'MICRO', 'MACRO'}:
        raise ValueError('RELIABILITY_AGGREGATION_REQUIRED')
    if actual.shape[-1] != (1 if kind == 'SCALAR' else 2):
        raise ValueError('RELIABILITY_TARGET_COMPONENT_ORDER_REQUIRED')
    if type(block_days) is not int or not 1 <= block_days <= 90 or type(n_resamples) is not int or not 100 <= n_resamples <= 10000:
        raise ValueError('RELIABILITY_BOOTSTRAP_RESOURCE_BOUND')
    if not 0 < confidence < 1 or type(minimum_blocks) is not int or minimum_blocks < 2:
        raise ValueError('RELIABILITY_INTERVAL_CONFIGURATION_INVALID')
    times = list(map(_native, origin_times))
    if len(times) != len(actual) or any(a >= b for a, b in zip(times, times[1:])):
        raise ValueError('RELIABILITY_ORIGIN_ORDER_OR_PAIRING_INVALID')
    candidate = _cube(predicted, actual.shape); reference = _cube(baseline, actual.shape)
    error, _, _ = _errors(actual, candidate, kind)
    base, _, _ = _errors(actual, reference, kind)
    point = (np.sqrt(error.mean(axis=1)).mean(axis=(0, 1)) if aggregation == 'MACRO'
             else np.sqrt(error.mean(axis=(1, 2))).mean(axis=0))
    base_point = (np.sqrt(base.mean(axis=1)).mean(axis=(0, 1)) if aggregation == 'MACRO'
                  else np.sqrt(base.mean(axis=(1, 2))).mean(axis=0))
    blocks = _blocks(times, block_days)
    result = dict(block_days=block_days, nonempty_calendar_blocks=len(blocks),
                  original_origins=len(times), station_nodes=actual.shape[1],
                  resamples=n_resamples, seed=seed, aggregation=aggregation,
                  statistic=PROTOCOL['point_statistic'] if aggregation == 'MACRO' else 'MICRO_RMSE_MEAN_OVER_FIXED_SEEDS',
                  all_nodes_and_fixed_seeds_resampled_together=True,
                  status='READY' if len(blocks) >= minimum_blocks else 'INSUFFICIENT_CALENDAR_BLOCKS',
                  horizons=[])
    draws = baseline_draws = None
    if len(blocks) >= minimum_blocks:
        rng = np.random.default_rng(seed)
        weights = rng.multinomial(len(blocks), np.full(len(blocks), 1 / len(blocks)), size=n_resamples)
        draws = _block_rmse(error, blocks, weights, aggregation)
        baseline_draws = _block_rmse(base, blocks, weights, aggregation)
    for h in range(actual.shape[2]):
        improvement = base_point[h] - point[h]
        ci = _interval(baseline_draws[:, h] - draws[:, h], confidence) if draws is not None else None
        skill_ci = None
        if draws is not None and base_point[h] > 0:
            with np.errstate(divide='ignore', invalid='ignore'):
                skill_ci = _interval(1 - draws[:, h] / baseline_draws[:, h], confidence)
        interpretation = 'INSUFFICIENT_EVIDENCE'
        if ci is not None:
            interpretation = ('SUPPORTED_IMPROVEMENT_WITHIN_FIXED_TEST' if ci['low'] > 0 else
                              'SUPPORTED_WORSE_WITHIN_FIXED_TEST' if ci['high'] < 0 else
                              'NO_CLEAR_DIFFERENCE_WITHIN_FIXED_TEST')
        result['horizons'].append(dict(index=h, rmse=float(point[h]), baseline_rmse=float(base_point[h]),
            rmse_improvement=float(improvement), improvement_interval=ci,
            skill_vs_persistence=float(1 - point[h] / base_point[h]) if base_point[h] else None,
            skill_interval=skill_ci, interpretation=interpretation))
    return result


def build_report(actual, predictions, baseline_key, origin_times, target_times, station_ids,
                 horizons_minutes, pair_ids, *, kind='SCALAR', selected_by_horizon=None,
                 selected_by_station_horizon=None, n_resamples=2000):
    """Typed common-population metrics, seed spread and paired block uncertainty.

    Predictions map a frozen configuration key to [S,O,N,H,D] (or one seed).
    Inference is conditional on those fixed seeds; seeds are not selected here.
    """
    actual = np.asarray(actual, dtype=np.float64); kind = _kind(kind)
    if actual.ndim != 4 or min(actual.shape) < 1 or not np.isfinite(actual).all():
        raise ValueError('RELIABILITY_ACTUAL_COMMON_POPULATION_REQUIRED')
    if len(station_ids) != actual.shape[1] or len(set(station_ids)) != len(station_ids):
        raise ValueError('RELIABILITY_STATION_IDENTITY_MISMATCH')
    if len(horizons_minutes) != actual.shape[2] or any(type(h) is not int or h <= 0 for h in horizons_minutes):
        raise ValueError('RELIABILITY_HORIZON_IDENTITY_MISMATCH')
    times = list(map(_native, origin_times)); targets = np.asarray(target_times)
    if targets.shape != (len(actual), len(horizons_minutes)) or len(times) != len(actual):
        raise ValueError('RELIABILITY_TARGET_TIME_SHAPE_MISMATCH')
    for index, origin in enumerate(times):
        for h, minutes in enumerate(horizons_minutes):
            if _native(targets[index, h]) != origin + timedelta(minutes=minutes):
                raise ValueError('RELIABILITY_ORIGIN_TARGET_HORIZON_MISMATCH')
    if len(pair_ids) != len(actual) or len(set(map(str, pair_ids))) != len(actual):
        raise ValueError('RELIABILITY_PAIR_IDENTITY_MISMATCH')
    if baseline_key not in predictions or not predictions or len(predictions) > 200:
        raise ValueError('RELIABILITY_BASELINE_REQUIRED')
    arrays = {key: _cube(value, actual.shape) for key, value in predictions.items()}
    selected = selected_by_horizon or {}
    if any(key not in arrays for key in selected.values()):
        raise ValueError('RELIABILITY_SELECTED_MODEL_NOT_IN_FROZEN_POPULATION')
    station_selection = selected_by_station_horizon or {}
    if any(station not in station_ids or not isinstance(mapping, dict) or any(key not in arrays for key in mapping.values())
           for station, mapping in station_selection.items()):
        raise ValueError('RELIABILITY_STATION_SELECTION_NOT_IN_FROZEN_POPULATION')
    protocol = json.loads(json.dumps(PROTOCOL)); protocol['bootstrap_replicates'] = n_resamples
    report = dict(schema_version=VERSION, protocol=protocol, protocol_sha256=_digest(protocol),
                  target_kind=kind, component_order='SIN_COS' if kind == 'CIRCULAR' else 'DECLARED_NATIVE_COMPONENTS',
                  source='ACTUAL_CALLER_BOUND_IMMUTABLE_DATASET', station_ids=list(station_ids),
                  horizons_minutes=list(horizons_minutes), pair_population_sha256=_digest(list(map(str, pair_ids))),
                  selection_performed=False, test_reselection=False, rows=[], confidence={}, confidence_by_station={},
                  limitations=[
                      'Intervals are pointwise conditional TEST comparisons; multiple-comparison familywise coverage is not claimed.',
                      'Only supplied seasons and stations are represented; these intervals do not establish unseen-station or annual generalization.',
                      'Three or fewer trained seeds give descriptive variability, not calibrated learning-run uncertainty.',
                      'Calendar blocks approximate dependence; 3/7/14 day sensitivity does not prove the chosen length captures all dependence.',
                      'Source units, physical conventions, sensor lifecycle and receive-time causality remain separate requirements.',
                  ])
    for key, predicted in arrays.items():
        report['confidence'][key] = [paired_confidence(actual, predicted, arrays[baseline_key], origin_times,
            kind=kind, block_days=days, n_resamples=n_resamples) for days in (7, 3, 14)]
        for index, station in enumerate(station_ids):
            report['confidence_by_station'].setdefault(station, {})[key] = [paired_confidence(
                actual[:,index:index+1], predicted[:,:,index:index+1], arrays[baseline_key][:,:,index:index+1],
                origin_times, kind=kind, block_days=days, n_resamples=n_resamples) for days in (7,3,14)]
        for h, minutes in enumerate(horizons_minutes):
            months = np.asarray([_native(t).strftime('%Y-%m') for t in targets[:, h]])
            seasons = np.asarray(['DJF' if _native(t).month in (12, 1, 2) else 'MAM' if _native(t).month in (3, 4, 5)
                                  else 'JJA' if _native(t).month in (6, 7, 8) else 'SON' for t in targets[:, h]])
            periods = [('ALL', np.ones(len(actual), dtype=bool))]
            periods += [(month, months == month) for month in sorted(set(months.tolist()))]
            periods += [('SEASON_' + season, seasons == season) for season in sorted(set(seasons.tolist()))]
            for period, mask in periods:
                station_rows=[]; baseline_rows=[]
                for n, station in [(None, 'ALL_NODES_MICRO'), *enumerate(station_ids)]:
                    nodes = slice(None) if n is None else slice(n, n + 1)
                    values = _metrics(actual[mask][:, nodes, h], predicted[:, mask][:, :, nodes, h], kind)
                    reference = _metrics(actual[mask][:, nodes, h], arrays[baseline_key][:, mask][:, :, nodes, h], kind)
                    row = dict(model_key=key, station=station, period=period,
                        horizon_minutes=minutes, calendar_basis='TARGET_NATIVE_VALID_TIME',
                        validation_selected=(station_selection.get(station, selected).get(str(minutes)) == key),
                        skill_vs_persistence=1 - values['rmse'] / reference['rmse'] if reference['rmse'] else None,
                        **values)
                    report['rows'].append(row)
                    if n is not None:station_rows.append(row);baseline_rows.append(reference)
                macro_rmse=float(np.mean([r['rmse'] for r in station_rows]))
                macro_reference=float(np.mean([r['rmse'] for r in baseline_rows]))
                seed_rmse=np.asarray([r['seed_rmse_values'] for r in station_rows]).mean(axis=0)
                macro=dict(model_key=key, station='ALL_NODES_MACRO', period=period, horizon_minutes=minutes,
                    calendar_basis='TARGET_NATIVE_VALID_TIME',validation_selected=selected.get(str(minutes))==key,
                    weighting='EQUAL_EXACT_STATION_CODE_NOT_PHYSICAL_INDEPENDENCE_CLAIM',
                    samples=sum(r['samples'] for r in station_rows),origins=int(mask.sum()),nodes=len(station_rows),
                    seed_replicates=len(predicted),mae=float(np.mean([r['mae'] for r in station_rows])),
                    rmse=macro_rmse,skill_vs_persistence=1-macro_rmse/macro_reference if macro_reference else None,
                    seed_rmse_values=seed_rmse.tolist(),seed_rmse_std=float(seed_rmse.std(ddof=1)) if len(seed_rmse)>1 else None,
                    error_definition=station_rows[0]['error_definition'])
                if kind=='VECTOR':
                    bias=np.mean([r['component_bias'] for r in station_rows],axis=0)
                    macro.update(bias=None,component_bias=bias.tolist(),vector_bias_norm=float(np.linalg.norm(bias)),r2=None,
                                 bias_definition='EQUAL_STATION_MEAN_SIGNED_COMPONENT_BIAS')
                elif kind=='CIRCULAR':
                    biases=[r['bias'] for r in station_rows if r['bias'] is not None]
                    sine=float(np.sin(np.deg2rad(biases)).mean()) if biases else 0.
                    cosine=float(np.cos(np.deg2rad(biases)).mean()) if biases else 0.
                    macro.update(bias=float(np.rad2deg(np.arctan2(sine,cosine))) if math.hypot(sine,cosine)>1e-12 else None,r2=None,
                                 bias_definition='CIRCULAR_MEAN_OF_STATION_CIRCULAR_BIASES_NOT_POOLED_ERROR_BIAS')
                else:
                    r2s=[r['r2'] for r in station_rows if r['r2'] is not None]
                    macro.update(bias=float(np.mean([r['bias'] for r in station_rows])),
                                 r2=float(np.mean(r2s)) if r2s else None,r2_defined_station_count=len(r2s),
                                 bias_definition='EQUAL_STATION_MEAN_SIGNED_BIAS')
                report['rows'].append(macro)
    return report
