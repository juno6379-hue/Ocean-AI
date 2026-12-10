"""Paired calendar uncertainty for unequal, exact-node observation populations.

No missing-node imputation or station intersection is introduced. A bootstrap
draw uses the same native-calendar block multiplicity for every node, model and
fixed seed. The point statistic is an equal-node, equal-seed mean RMSE, rather
than the error of an ensemble or a row-rich station weighted pooled statistic.
"""
from __future__ import annotations

from datetime import datetime
import numpy as np

from app.services import fusion_reliability as reference

VERSION = 'fusion-ragged-calendar-reliability-1'


def build_report(actual, predictions, baseline_key, origins, targets, node_ids,
                 horizons, pairs, *, kind='SCALAR', selected_by_horizon=None,
                 selected_by_station_horizon=None, n_resamples=2000):
    actual = np.asarray(actual, dtype=float)
    origins, targets, pairs, nodes = map(np.asarray, (origins, targets, pairs, node_ids))
    if actual.ndim != 4 or actual.shape[1] != 1 or len(actual) != len(nodes):
        raise ValueError('RAGGED_RELIABILITY_ONE_SLOT_AND_NODE_AXIS_REQUIRED')
    if len(set(pairs.tolist())) != len(pairs) or baseline_key not in predictions:
        raise ValueError('RAGGED_RELIABILITY_FIXED_PAIR_BASELINE_REQUIRED')
    if type(n_resamples) is not int or not 20 <= n_resamples <= 10000:
        raise ValueError('RAGGED_RELIABILITY_RESAMPLE_BOUND')
    native = [reference._native(str(t)) for t in origins]
    if targets.shape != (len(actual), len(horizons)) or not np.isfinite(actual).all():
        raise ValueError('RAGGED_RELIABILITY_AXIS_OR_FINITE_CHANGED')
    cubes = {k: reference._cube(v, actual.shape) for k, v in predictions.items()}
    names = sorted(set(nodes.tolist()))
    per_node = {}
    for node in names:
        mask = nodes == node
        times = [t for t, keep in zip(native, mask) if keep]
        if times != sorted(set(times)):
            raise ValueError('RAGGED_NODE_ORIGIN_NOT_UNIQUE_ORDERED')
        per_node[str(node)] = reference.build_report(
            actual[mask], {k: v[:, mask] for k, v in cubes.items()}, baseline_key,
            origins[mask], targets[mask], [str(node)], horizons, pairs[mask],
            kind=kind, selected_by_horizon=(selected_by_station_horizon or {}).get(str(node), {}),
            n_resamples=n_resamples)
    squared = {k: reference._errors(actual, v, reference._kind(kind))[0][:, :, 0]
               for k, v in cubes.items()}
    scores = []
    for hi, horizon in enumerate(horizons):
        for key in cubes:
            point = float(np.mean([np.sqrt(squared[key][:, nodes == node, hi].mean(axis=1)).mean()
                                   for node in names]))
            baseline_point = float(np.mean([np.sqrt(squared[baseline_key][:, nodes == node, hi].mean(axis=1)).mean()
                                            for node in names]))
            for days in (3, 7, 14):
                block_ids = np.asarray([t.toordinal() // days for t in native])
                blocks = np.unique(block_ids)
                row = dict(group_id=key, horizon_minutes=horizon, block_days=days,
                           nodes=len(names), seed_replicates=len(cubes[key]), origins=len(actual),
                           rmse=point, baseline_rmse=baseline_point,
                           improvement_vs_persistence=baseline_point-point,
                           selected_by_validation=(selected_by_horizon or {}).get(str(horizon)) == key,
                           nonempty_blocks=len(blocks), confidence_level=.95,
                           pointwise=True, simultaneous_intervals=False,
                           weighting='EQUAL_NODE_EQUAL_FIXED_SEED_MEAN_RMSE_NOT_ENSEMBLE')
                if len(blocks) < 8:
                    row.update(status='INSUFFICIENT_CALENDAR_BLOCKS', rmse_ci=None,
                               improvement_ci=None, valid_replicates=0)
                    scores.append(row)
                    continue
                # Aggregate once; 2000 draws never reconstruct x or repeat data.
                sums = {}; counts = []
                for node in names:
                    counts.append(np.asarray([np.sum((nodes == node) & (block_ids == b)) for b in blocks]))
                counts = np.asarray(counts, dtype=float)
                for model_key in (key, baseline_key):
                    sums[model_key] = [np.stack([squared[model_key][:, (nodes == node) & (block_ids == b), hi].sum(axis=1)
                                                for b in blocks], axis=1) for node in names]
                rng = np.random.default_rng(20261209)
                values = []; improvements = []
                for _ in range(n_resamples):
                    multiplicity = np.bincount(rng.integers(0, len(blocks), len(blocks)), minlength=len(blocks))
                    denominator = counts @ multiplicity
                    # A draw omitting an entire sparse node has no defined
                    # equal-node statistic. Count and disclose rejected draws.
                    if (denominator == 0).any():
                        continue
                    def score(model_key):
                        return float(np.mean([np.sqrt(sums[model_key][i] @ multiplicity / denominator[i]).mean()
                                              for i in range(len(names))]))
                    value, baseline = score(key), score(baseline_key)
                    values.append(value); improvements.append(baseline-value)
                enough = len(values) >= .9*n_resamples
                row.update(status='AVAILABLE' if enough else 'INSUFFICIENT_DEFINED_NODE_REPLICATES',
                           valid_replicates=len(values), excluded_replicates=n_resamples-len(values),
                           rmse_ci=np.quantile(values, [.025, .975]).tolist() if enough else None,
                           improvement_ci=np.quantile(improvements, [.025, .975]).tolist() if enough else None)
                scores.append(row)
    return dict(schema_version=VERSION, protocol=dict(reference.PROTOCOL, bootstrap_replicates=n_resamples,
                ragged_nodes_preserved=True, station_population_intersection=False),
                per_node=per_node, node_macro_intervals=scores,
                selected_by_horizon=selected_by_horizon or {},
                selected_by_station_horizon=selected_by_station_horizon or {},
                selection_basis='VALIDATION_ONLY', production_eligible=False,
                limitations=['CONDITIONAL_ON_PREDECLARED_FIXED_SEEDS_AND_AVAILABLE_SOURCE_CODES',
                             'POINTWISE_INTERVALS_NOT_MULTIPLE_COMPARISON_ADJUSTED',
                             'PROJECT_WIDE_UNSEEN_TEST_NOT_CLAIMED',
                             'SOURCE_UNITS_CLOCK_SENSOR_AND_PHYSICAL_INDEPENDENCE_UNAPPROVED'])
