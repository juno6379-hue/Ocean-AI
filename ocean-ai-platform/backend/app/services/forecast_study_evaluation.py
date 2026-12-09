"""Frozen local-VALIDATION selectors and paired station-season TEST evaluation.

No data loading, fitting, operational writes, or TEST-based winner selection lives
here. One packet has one common origin/horizon axis for all configurations. Raw
code values remain raw values; unapproved physical units are never inferred.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from itertools import combinations
import hashlib
import json
import math
import re

import numpy as np


VERSION = "forecast-study-evaluation-1"
MODELS = [
    {"model_id": "Persistence", "family": "Persistence", "role": "BASELINE", "parameters": {}},
    {"model_id": "SeasonalNaive", "family": "SeasonalNaive", "role": "BASELINE", "parameters": {"period_minutes": 1440}},
    {"model_id": "Ridge-a0.1", "family": "Ridge", "role": "TRAINED", "parameters": {"alpha": 0.1}},
    {"model_id": "Ridge-a1", "family": "Ridge", "role": "TRAINED", "parameters": {"alpha": 1.0}},
    {"model_id": "Ridge-a10", "family": "Ridge", "role": "TRAINED", "parameters": {"alpha": 10.0}},
    {"model_id": "LSTM", "family": "LSTM", "role": "NEURAL", "parameters": {}},
    {"model_id": "iTransformer", "family": "iTransformer", "role": "NEURAL", "parameters": {}},
]
DEFAULTS = {
    "schema_version": "forecast-study-evaluation-protocol-1", "kind": "TIDE", "dimensions": 1,
    "source_group": "GR_OBS_ST", "item_code": "TIDE_LEVEL_VEGA",
    "horizons_minutes": [1, 10, 30, 60, 180, 360, 720, 1440, 2880, 4320],
    "seeds": [20261209], "allowed_months": ["2025-01", "2025-04", "2025-07", "2025-10"],
    "model_specs": MODELS, "selection_metric": "mae", "native_cadence_seconds": 60,
    "origin_stride_minutes": 10, "history_minutes": 1430, "input_spacing_seconds": 600, "lookback_steps": 144,
    "target_availability_policy": "EXACT_TARGETS_ONLY",
    "min_neural_epochs": 15, "max_neural_epochs": 300,
    "min_validation_origins": 72, "min_test_origins": 72, "min_station_count": 3,
    "min_season_count": 4, "require_complete_station_month_grid": True,
    "bootstrap_block_minutes": 4320, "min_bootstrap_blocks": 4, "bootstrap_replicates": 500,
    "bootstrap_seed": 20261209, "confidence_level": 0.95,
}
_SHA = re.compile(r"^[0-9a-f]{64}$")
_CODE = re.compile(r"^[A-Z][A-Z0-9_]{1,31}$")
_MONTH = re.compile(r"^20\d{2}-(0[1-9]|1[0-2])$")
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_METRICS = ("mae", "rmse", "bias", "r2", "skill_vs_persistence", "skill_vs_seasonal_naive")


class StudyEvaluationError(ValueError):
    """A contract error code; never embeds raw observation values or capabilities."""


def _safe(value):
    if isinstance(value, np.ndarray): return value.tolist()
    if isinstance(value, np.generic): return value.item()
    if isinstance(value, dict): return {str(k): _safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)): return [_safe(v) for v in value]
    return value


def _digest(value):
    try:
        raw = json.dumps(_safe(value), sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise StudyEvaluationError("NON_CANONICAL_EVALUATION_CONTENT") from exc
    return hashlib.sha256(raw).hexdigest()


def _integer(value, low, high, name):
    if type(value) is not int or not low <= value <= high:
        raise StudyEvaluationError("INVALID_" + name.upper())
    return value


def _clock(value):
    if not isinstance(value, str): raise StudyEvaluationError("NATIVE_CLOCK_REQUIRED")
    try: result = datetime.fromisoformat(value)
    except ValueError as exc: raise StudyEvaluationError("NATIVE_CLOCK_INVALID") from exc
    if result.tzinfo is not None: raise StudyEvaluationError("UNVERIFIED_TIMEZONE_OFFSET_FORBIDDEN")
    return result


def _season(month):
    return ("WINTER" if month in (12, 1, 2) else "SPRING" if month in (3, 4, 5)
            else "SUMMER" if month in (6, 7, 8) else "AUTUMN")


def build_evaluation_protocol(**overrides):
    unknown = set(overrides) - set(DEFAULTS)
    if unknown: raise StudyEvaluationError("UNKNOWN_EVALUATION_PROTOCOL_OPTION")
    result = {**_safe(DEFAULTS), **_safe(overrides)}
    return _protocol(result)


def _protocol(protocol):
    if not isinstance(protocol, dict): raise StudyEvaluationError("EVALUATION_PROTOCOL_REQUIRED")
    p = {**_safe(DEFAULTS), **_safe(protocol)}
    if set(p) - set(DEFAULTS): raise StudyEvaluationError("UNKNOWN_EVALUATION_PROTOCOL_OPTION")
    if p["schema_version"] != DEFAULTS["schema_version"] or p["selection_metric"] not in {"mae", "rmse"}:
        raise StudyEvaluationError("EVALUATION_PROTOCOL_INVALID")
    if p["target_availability_policy"] != "EXACT_TARGETS_ONLY":
        raise StudyEvaluationError("PREDECLARED_DIRECT_EXACT_TARGET_POLICY_REQUIRED")
    _integer(p["dimensions"], 1, 8, "dimensions")
    for key, low, high in [("native_cadence_seconds", 1, 3600), ("origin_stride_minutes", 1, 1440),
                           ("input_spacing_seconds", 1, 86400), ("lookback_steps", 2, 4096),
                           ("min_validation_origins", 2, 100000), ("min_test_origins", 2, 100000),
                           ("min_neural_epochs", 1, 300), ("max_neural_epochs", 1, 300),
                           ("min_station_count", 1, 100), ("min_season_count", 1, 4),
                           ("bootstrap_block_minutes", 1, 100000), ("min_bootstrap_blocks", 2, 100),
                           ("bootstrap_replicates", 100, 2000), ("bootstrap_seed", 0, 2**31 - 1)]:
        _integer(p[key], low, high, key)
    if p["min_neural_epochs"] > p["max_neural_epochs"]:
        raise StudyEvaluationError("NEURAL_EPOCH_PROTOCOL_INVALID")
    if p["history_minutes"] != (p["lookback_steps"] - 1) * p["input_spacing_seconds"] / 60:
        raise StudyEvaluationError("HISTORY_SPAN_NOT_LOOKBACK_TIMES_INPUT_SPACING")
    horizons = p["horizons_minutes"]
    if (not isinstance(horizons, list) or not 1 <= len(horizons) <= 10 or
            any(type(h) is not int or not 1 <= h <= 4320 for h in horizons) or horizons != sorted(set(horizons))):
        raise StudyEvaluationError("HORIZONS_NOT_FROZEN_UNIQUE_INCREASING")
    if any((h * 60) % p["native_cadence_seconds"] for h in horizons):
        raise StudyEvaluationError("HORIZON_NOT_NATIVE_CLOCK_MULTIPLE")
    if not isinstance(p["seeds"], list) or not p["seeds"] or len(set(p["seeds"])) != len(p["seeds"]):
        raise StudyEvaluationError("PREDECLARED_SEEDS_REQUIRED")
    for seed in p["seeds"]: _integer(seed, 0, 2**31 - 1, "seed")
    months = p["allowed_months"]
    if not isinstance(months, list) or not months or len(set(months)) != len(months) or any(not isinstance(m, str) or not _MONTH.fullmatch(m) for m in months):
        raise StudyEvaluationError("PREDECLARED_FRESH_MONTHS_REQUIRED")
    if "2026-07" in months: raise StudyEvaluationError("PREVIOUSLY_EXPOSED_JULY_2026_TEST_FORBIDDEN")
    if not isinstance(p["model_specs"], list) or not p["model_specs"]:
        raise StudyEvaluationError("FIXED_MODEL_SPECIFICATIONS_REQUIRED")
    seen = set()
    for spec in p["model_specs"]:
        if (not isinstance(spec, dict) or set(spec) != {"model_id", "family", "role", "parameters"} or
                not isinstance(spec["model_id"], str) or not _NAME.fullmatch(spec["model_id"]) or
                not isinstance(spec["family"], str) or not _NAME.fullmatch(spec["family"]) or
                spec["role"] not in {"BASELINE", "TRAINED", "NEURAL"} or not isinstance(spec["parameters"], dict)):
            raise StudyEvaluationError("MODEL_SPECIFICATION_INVALID")
        if spec["model_id"] in seen: raise StudyEvaluationError("MODEL_CONFIGURATION_ID_REUSED")
        seen.add(spec["model_id"])
    if not {"Persistence", "SeasonalNaive"} <= seen:
        raise StudyEvaluationError("BOTH_REFERENCE_BASELINES_REQUIRED")
    if not isinstance(p["confidence_level"], (int, float)) or isinstance(p["confidence_level"], bool) or not 0.5 < p["confidence_level"] < 1:
        raise StudyEvaluationError("CONFIDENCE_LEVEL_INVALID")
    if type(p["require_complete_station_month_grid"]) is not bool:
        raise StudyEvaluationError("COMPLETE_GRID_POLICY_REQUIRED")
    _digest(p)
    return p


def _matrix(values, name, expected=None):
    try: result = np.asarray(values, dtype=np.float64)
    except (TypeError, ValueError) as exc: raise StudyEvaluationError("INVALID_" + name) from exc
    if result.ndim != 2 or not result.size or result.size > 20000000 or not np.isfinite(result).all():
        raise StudyEvaluationError("INVALID_" + name)
    if expected is not None and result.shape != expected: raise StudyEvaluationError("SHAPE_MISMATCH_" + name)
    return result


def regression_metrics(actual, prediction, persistence, seasonal_naive):
    y = _matrix(actual, "ACTUAL")
    pred = _matrix(prediction, "PREDICTION", y.shape)
    base = _matrix(persistence, "PERSISTENCE", y.shape)
    seasonal = _matrix(seasonal_naive, "SEASONAL_REFERENCE", y.shape)
    error = pred - y
    mse = float(np.mean(error * error))
    rmse = math.sqrt(mse)
    variance = np.sum((y - np.mean(y, axis=0)) ** 2, axis=0)
    r2 = [1 - float(np.sum(error[:, j] ** 2)) / float(variance[j]) for j in range(y.shape[1]) if variance[j] > 0]
    denominator = float(np.sqrt(np.mean((base - y) ** 2)))
    seasonal_denominator = float(np.sqrt(np.mean((seasonal - y) ** 2)))
    return {"count": len(y), "mae": float(np.mean(np.abs(error))), "rmse": rmse,
            "bias": float(np.mean(error)), "r2": float(np.mean(r2)) if r2 else None,
            "r2_valid_components": len(r2), "r2_reason": None if len(r2) == y.shape[1] else "CONSTANT_TARGET_COMPONENTS",
            "skill_vs_persistence": 1 - rmse / denominator if denominator > 0 else None,
            "skill_vs_seasonal_naive": 1 - rmse / seasonal_denominator if seasonal_denominator > 0 else None,
            "skill_reason": None if denominator > 0 else "ZERO_PERSISTENCE_ERROR",
            "seasonal_skill_reason": None if seasonal_denominator > 0 else "ZERO_SEASONAL_REFERENCE_ERROR",
            "physical_unit": None, "value_basis": "UNAPPROVED_COMMON_SOURCE_ITEM_RAW_NUMERIC_VALUES"}


def _packet(packet, p, split):
    if not isinstance(packet, dict) or packet.get("split") != split:
        raise StudyEvaluationError("EXPECTED_" + split + "_PACKET")
    cohort = packet.get("cohort_id")
    if not isinstance(cohort, str) or not _NAME.fullmatch(cohort): raise StudyEvaluationError("COHORT_ID_INVALID")
    station = packet.get("station")
    source = packet.get("source")
    if (not isinstance(source, dict) or not isinstance(station, str) or not _CODE.fullmatch(station) or
            source.get("station_code") != station or source.get("source_group") != p["source_group"] or
            source.get("item_code") != p["item_code"] or not all(k in source for k in ("depth_step", "depth_from", "depth_to"))):
        raise StudyEvaluationError("EXACT_NATIVE_SOURCE_STATION_ITEM_GRAIN_REQUIRED")
    month = source.get("month")
    if month not in p["allowed_months"]: raise StudyEvaluationError("COHORT_MONTH_NOT_PREDECLARED_FRESH_HOLDOUT")
    if cohort != station + "-" + month: raise StudyEvaluationError("COHORT_ID_DIFFERS_FROM_EXACT_STATION_MONTH")
    if packet.get("season") != _season(int(month[-2:])): raise StudyEvaluationError("SEASON_AND_SOURCE_MONTH_DISAGREE")
    if packet.get("kind") != p["kind"] or packet.get("dimensions") != p["dimensions"] or packet.get("horizons_minutes") != p["horizons_minutes"]:
        raise StudyEvaluationError("QUANTITY_DIMENSIONS_OR_HORIZONS_MIXED")
    seed = packet.get("seed")
    if type(seed) is not int or seed not in p["seeds"]: raise StudyEvaluationError("SEED_NOT_PREDECLARED")
    origin_literals, ids = packet.get("origin_times"), packet.get("pair_ids")
    minimum = p["min_validation_origins"] if split == "VALIDATION" else p["min_test_origins"]
    if not isinstance(origin_literals, list) or not isinstance(ids, list) or len(origin_literals) != len(ids) or len(ids) < minimum:
        raise StudyEvaluationError("INSUFFICIENT_COMMON_" + split + "_ORIGINS")
    if len(ids) > 100000 or any(not isinstance(k, str) or not k for k in ids) or len(set(ids)) != len(ids):
        raise StudyEvaluationError("PAIR_IDENTITIES_NOT_UNIQUE")
    origins = [_clock(t) for t in origin_literals]
    if any(a >= b for a, b in zip(origins, origins[1:])): raise StudyEvaluationError("ORIGINS_NOT_STRICTLY_CHRONOLOGICAL")
    if any(t.strftime("%Y-%m") != month for t in origins): raise StudyEvaluationError("ORIGIN_OUTSIDE_SOURCE_MONTH")
    boundaries = packet.get("split_boundaries")
    if not isinstance(boundaries, dict): raise StudyEvaluationError("FROZEN_SPLIT_BOUNDARIES_REQUIRED")
    try: start, train_end, validation_end, end = [_clock(boundaries[k]) for k in ("start", "train_end", "validation_end", "end")]
    except KeyError as exc: raise StudyEvaluationError("FROZEN_SPLIT_BOUNDARIES_REQUIRED") from exc
    if not start < train_end < validation_end < end: raise StudyEvaluationError("CHRONOLOGICAL_SPLITS_INVALID")
    first_month = datetime(int(month[:4]), int(month[-2:]), 1)
    next_month = (first_month.replace(year=first_month.year + 1, month=1) if first_month.month == 12 else first_month.replace(month=first_month.month + 1))
    if not first_month <= start < end <= next_month: raise StudyEvaluationError("SPLIT_WINDOW_OUTSIDE_EXACT_SOURCE_MONTH")
    stride = p["origin_stride_minutes"] * 60
    if any((t - start).total_seconds() % stride for t in origins):
        raise StudyEvaluationError("ORIGIN_STRIDE_NOT_FROZEN_BEFORE_TEST")
    targets = [[t + timedelta(minutes=h) for h in p["horizons_minutes"]] for t in origins]
    lo, hi = (train_end, validation_end) if split == "VALIDATION" else (validation_end, end)
    if any(not lo <= origin < hi or max(ts) >= hi for origin, ts in zip(origins, targets)):
        raise StudyEvaluationError("ORIGIN_OR_TARGET_CROSSES_FIXED_SPLIT")
    provided = packet.get("target_times")
    if provided is not None and (len(provided) != len(targets) or any([_clock(t) for t in literal] != expected for literal, expected in zip(provided, targets))):
        raise StudyEvaluationError("TARGET_CLOCK_IS_NOT_EXACT_DECLARED_HORIZON")
    latest = packet.get("feature_latest_times")
    if latest is not None and (len(latest) != len(origins) or any(_clock(t) > origin for t, origin in zip(latest, origins))):
        raise StudyEvaluationError("FUTURE_OBSERVATION_IN_FEATURE_INPUT")
    shape = (len(origins), len(p["horizons_minutes"]) * p["dimensions"])
    y = _matrix(packet.get("actual"), "ACTUAL", shape)
    base = _matrix(packet.get("persistence"), "PERSISTENCE", shape)
    seasonal = _matrix(packet.get("seasonal_naive"), "SEASONAL_REFERENCE", shape)
    predictions = dict(packet.get("predictions") or {})
    predictions.setdefault("Persistence", base)
    predictions.setdefault("SeasonalNaive", seasonal)
    specs = {s["model_id"]: s for s in p["model_specs"]}
    if set(predictions) != set(specs): raise StudyEvaluationError("MODEL_CONFIGURATION_SET_DIFFERS_FROM_FROZEN_PROTOCOL")
    predictions = {model: _matrix(values, "MODEL_PREDICTIONS", shape) for model, values in predictions.items()}
    if not np.array_equal(predictions["Persistence"], base) or not np.array_equal(predictions["SeasonalNaive"], seasonal):
        raise StudyEvaluationError("BASELINE_CONFIGURATION_DIFFERS_FROM_FROZEN_REFERENCE")
    for model, model_ids in (packet.get("prediction_pair_ids") or {}).items():
        if model not in specs or model_ids != ids: raise StudyEvaluationError("MODEL_USES_DIFFERENT_ORIGIN_ORDER")
    training = packet.get("training")
    if not isinstance(training, dict): raise StudyEvaluationError("TRAINING_CHECKPOINT_PROVENANCE_REQUIRED")
    normalized_training = {}
    for model, spec in specs.items():
        info = training.get(model)
        if spec["role"] == "BASELINE" and info is None:
            normalized_training[model] = {"seed": seed, "checkpoint_selection": "DETERMINISTIC_REFERENCE_NO_MODEL_FIT"}
            continue
        if not isinstance(info, dict) or info.get("seed") != seed or info.get("preprocessing_fit") != "TRAIN_ONLY":
            raise StudyEvaluationError("MODEL_SEED_OR_TRAIN_ONLY_SCALING_PROVENANCE_INVALID")
        if not isinstance(info.get("checkpoint_sha256"), str) or not _SHA.fullmatch(info["checkpoint_sha256"]):
            raise StudyEvaluationError("FROZEN_CHECKPOINT_DIGEST_REQUIRED")
        epochs, best = info.get("actual_epochs"), info.get("best_epoch")
        if spec["role"] == "NEURAL":
            if (type(epochs) is not int or not p["min_neural_epochs"] <= epochs <= p["max_neural_epochs"] or
                    type(best) is not int or not 1 <= best <= epochs or info.get("checkpoint_selection") != "VALIDATION_ONLY"):
                raise StudyEvaluationError("NEURAL_BEST_CHECKPOINT_NOT_VALIDATION_ONLY_OR_INSUFFICIENT_TRAINING")
        elif epochs != 0 or best != 0 or info.get("checkpoint_selection") != "TRAIN_FIT_NO_EPOCH_SELECTION":
            raise StudyEvaluationError("NON_NEURAL_MODEL_MUST_NOT_CLAIM_EPOCH_SELECTION")
        normalized_training[model] = _safe(info)
    value = {"cohort_id": cohort, "station": station, "source": _safe(source), "season": packet["season"],
             "kind": p["kind"], "seed": seed, "split": split, "dimensions": p["dimensions"],
             "horizons_minutes": p["horizons_minutes"], "origin_times": origin_literals, "pair_ids": ids,
             "split_boundaries": _safe(boundaries), "training": normalized_training,
             "actual": y, "persistence": base, "seasonal_naive": seasonal, "predictions": predictions,
             "_origins": origins, "_targets": targets}
    value["packet_sha256"] = _digest({k: v for k, v in value.items() if not k.startswith("_")})
    return value


def _packets(packets, p, split):
    if not isinstance(packets, list) or not packets or len(packets) > 1000:
        raise StudyEvaluationError("BOUNDED_COHORT_PACKETS_REQUIRED")
    normalized = [_packet(packet, p, split) for packet in packets]
    keys = [(packet["cohort_id"], packet["seed"]) for packet in normalized]
    if len(set(keys)) != len(keys): raise StudyEvaluationError("COHORT_SEED_REUSED")
    cohorts = defaultdict(list)
    station_months = defaultdict(set)
    for packet in normalized:
        cohorts[packet["cohort_id"]].append(packet)
        station_months[packet["station"]].add(packet["source"]["month"])
    for values in cohorts.values():
        if sorted(v["seed"] for v in values) != sorted(p["seeds"]): raise StudyEvaluationError("MISSING_PREDECLARED_COHORT_SEED")
        first = values[0]
        for other in values[1:]:
            if (other["source"] != first["source"] or other["pair_ids"] != first["pair_ids"] or
                    other["origin_times"] != first["origin_times"] or not np.array_equal(other["actual"], first["actual"])):
                raise StudyEvaluationError("SEEDS_USE_DIFFERENT_SOURCE_OR_TEST_PAIRS")
    if len(station_months) < p["min_station_count"] or len({v["season"] for v in normalized}) < p["min_season_count"]:
        raise StudyEvaluationError("INSUFFICIENT_PREDECLARED_STATION_SEASON_COVERAGE")
    if p["require_complete_station_month_grid"] and any(months != set(p["allowed_months"]) for months in station_months.values()):
        raise StudyEvaluationError("INCOMPLETE_PREDECLARED_STATION_MONTH_GRID")
    return sorted(normalized, key=lambda v: (v["cohort_id"], v["seed"]))


def _slice_metrics(packet, model, horizon_index, dimensions):
    selected = slice(horizon_index * dimensions, (horizon_index + 1) * dimensions)
    return regression_metrics(packet["actual"][:, selected], packet["predictions"][model][:, selected],
                              packet["persistence"][:, selected], packet["seasonal_naive"][:, selected])


def freeze_validation_selection(validation_packets, protocol):
    """Freeze local family hyperparameters and local best family using VAL only."""
    p = _protocol(protocol)
    packets = _packets(validation_packets, p, "VALIDATION")
    by_family = defaultdict(list)
    for spec in p["model_specs"]: by_family[spec["family"]].append(spec["model_id"])
    contexts, selectors = [], []
    for packet in packets:
        contexts.append({k: _safe(packet[k]) for k in ("cohort_id", "station", "source", "season", "seed", "split_boundaries", "training", "pair_ids")}
                        | {"validation_packet_sha256": packet["packet_sha256"],
                           "max_validation_target": max(max(ts) for ts in packet["_targets"]).isoformat(sep=" ")})
        for j, horizon in enumerate(p["horizons_minutes"]):
            scores = {spec["model_id"]: _slice_metrics(packet, spec["model_id"], j, p["dimensions"]) for spec in p["model_specs"]}
            def rank(model): return (scores[model][p["selection_metric"]], scores[model]["rmse"], model)
            families = [{"family": family, "chosen_model_id": min(models, key=rank),
                         "candidate_model_ids": sorted(models)} for family, models in sorted(by_family.items())]
            chosen = min([f["chosen_model_id"] for f in families], key=rank)
            selectors.append({"cohort_id": packet["cohort_id"], "seed": packet["seed"], "horizon_minutes": horizon,
                              "family_choices": families, "selected_model_id": chosen,
                              "selected_family": next(s["family"] for s in p["model_specs"] if s["model_id"] == chosen),
                              "validation_scores": scores, "selection_scope": "SAME_COHORT_LOCAL_VALIDATION_ONLY"})
    result = {"schema_version": VERSION + "-selector", "protocol": p, "protocol_sha256": _digest(p),
              "selection_scope": "COHORT_SEED_HORIZON_LOCAL_VALIDATION_ONLY_NO_LATER_SEASON_INFORMATION",
              "validation_dataset_sha256": _digest([v["packet_sha256"] for v in packets]),
              "contexts": contexts, "selectors": selectors,
              "test_outcomes_used": False, "global_historical_deployment_champion": None}
    return {**result, "selector_sha256": _digest(result)}


def _macro_metrics(cell_metrics):
    result, counts = {}, {}
    for metric in _METRICS:
        finite = [v[metric] for v in cell_metrics if v[metric] is not None]
        result[metric] = float(np.mean(finite)) if finite else None
        counts[metric] = len(finite)
    return {**result, "valid_cell_counts": counts,
            "weighting": "EQUAL_STATION_SEASON_CELLS_AFTER_EQUAL_SEED_METRIC_AVERAGE",
            "rmse_definition": "MEAN_CELL_RMSE_NOT_POOLED_RMSE", "physical_unit": None}


def _aggregate(entries):
    by_cell = defaultdict(list)
    for entry in entries: by_cell[(entry["station"], entry["season"])].append(entry)
    cell_metrics = []
    for cell in by_cell.values():
        cell_metrics.append({metric: float(np.mean([e["metrics"][metric] for e in cell if e["metrics"][metric] is not None]))
                             if any(e["metrics"][metric] is not None for e in cell) else None for metric in _METRICS})
    micro = regression_metrics(np.concatenate([v["actual"] for v in entries]), np.concatenate([v["prediction"] for v in entries]),
                               np.concatenate([v["persistence"] for v in entries]), np.concatenate([v["seasonal_naive"] for v in entries]))
    return {"macro": _macro_metrics(cell_metrics), "micro": {**micro, "weighting": "ALL_ORIGIN_COMPONENT_SEED_PREDICTIONS_POOLED_DIAGNOSTIC"},
            "cohort_count": len({v["cohort_id"] for v in entries}), "station_season_cell_count": len(by_cell),
            "seed_count": len({v["seed"] for v in entries}), "origin_count": sum(len(v["actual"]) for v in entries),
            "independent_observation_count": None,
            "uncertainty_note": "OVERLAPPING_HORIZONS_AND_SHARED_STATIONS_SEASONS_ARE_NOT_IID"}


def _paired_uncertainty(entries_a, entries_b, horizon, p):
    indexed_b = {(e["cohort_id"], e["seed"]): e for e in entries_b}
    by_cell = defaultdict(list)
    for a in entries_a:
        b = indexed_b[(a["cohort_id"], a["seed"])]
        if a["pair_ids"] != b["pair_ids"]: raise StudyEvaluationError("PAIRED_COMPARISON_ORIGIN_ORDER_MISMATCH")
        difference = np.mean(np.abs(a["prediction"] - a["actual"]), axis=1) - np.mean(np.abs(b["prediction"] - b["actual"]), axis=1)
        by_cell[(a["station"], a["season"])].append((a["origins"], difference))
    means, blocks, block_counts = [], [], []
    block_minutes = max(p["bootstrap_block_minutes"], horizon, p["history_minutes"])
    block_size = int(math.ceil(block_minutes / p["origin_stride_minutes"]))
    for cell in by_cell.values():
        origins = cell[0][0]
        differences = np.mean(np.stack([v[1] for v in cell]), axis=0)
        means.append(float(np.mean(differences)))
        starts = [0] + [i for i in range(1, len(origins)) if origins[i] - origins[i - 1] != timedelta(minutes=p["origin_stride_minutes"])] + [len(origins)]
        values = []
        for first, last in zip(starts, starts[1:]):
            for at in range(first, last - block_size + 1, block_size):
                values.append(float(np.mean(differences[at:at + block_size])))
        blocks.append(values); block_counts.append(len(values))
    result = {"metric": "PAIRED_ABSOLUTE_ERROR_A_MINUS_B", "interpretation": "NEGATIVE_FAVORS_A",
              "station_season_macro_mean_difference": float(np.mean(means)),
              "cell_mean_difference_range": [min(means), max(means)],
              "cells_favoring_a": sum(v < 0 for v in means), "cells_favoring_b": sum(v > 0 for v in means),
              "cell_count": len(means), "block_minutes": block_minutes, "complete_blocks_per_cell": block_counts,
              "independent_station_population_inference": False}
    if min(block_counts) < p["min_bootstrap_blocks"]:
        return {**result, "confidence_interval": {"status": "NOT_ESTIMABLE", "reason": "INSUFFICIENT_CONTIGUOUS_TIME_BLOCKS_PER_FIXED_STATION_SEASON_CELL",
                                                  "required_blocks_per_cell": p["min_bootstrap_blocks"], "level": p["confidence_level"]}}
    rng = np.random.default_rng(p["bootstrap_seed"])
    simulated = np.zeros(p["bootstrap_replicates"])
    for values in blocks:
        values = np.asarray(values)
        simulated += values[rng.integers(0, len(values), size=(p["bootstrap_replicates"], len(values)))].mean(axis=1) / len(blocks)
    alpha = (1 - p["confidence_level"]) / 2
    return {**result, "confidence_interval": {"status": "CONDITIONAL_BLOCK_BOOTSTRAP", "level": p["confidence_level"],
                                              "lower": float(np.quantile(simulated, alpha)), "upper": float(np.quantile(simulated, 1 - alpha)),
                                              "replicates": p["bootstrap_replicates"], "seed": p["bootstrap_seed"],
                                              "scope": "FULL_CONTIGUOUS_BLOCK_PREFIX_FIXED_COHORTS_SEEDS_AVERAGED_FIRST",
                                              "complete_block_point_estimate": float(np.mean([np.mean(v) for v in blocks])),
                                              "population_generalization_established": False}}


def evaluate_test(test_packets, frozen_selector, protocol):
    """Evaluate all configurations and frozen local policies; never pick TEST winners."""
    p = _protocol(protocol)
    if not isinstance(frozen_selector, dict) or frozen_selector.get("selector_sha256") != _digest({k: v for k, v in frozen_selector.items() if k != "selector_sha256"}):
        raise StudyEvaluationError("FROZEN_VALIDATION_SELECTOR_DIGEST_MISMATCH")
    if frozen_selector.get("protocol_sha256") != _digest(p) or frozen_selector.get("test_outcomes_used") is not False:
        raise StudyEvaluationError("SELECTOR_PROTOCOL_MISMATCH_OR_TEST_SELECTION")
    packets = _packets(test_packets, p, "TEST")
    contexts = {(v["cohort_id"], v["seed"]): v for v in frozen_selector["contexts"]}
    if set(contexts) != {(v["cohort_id"], v["seed"]) for v in packets}: raise StudyEvaluationError("TEST_COHORT_SET_DIFFERS_FROM_FROZEN_VALIDATION")
    choices = {(v["cohort_id"], v["seed"], v["horizon_minutes"]): v for v in frozen_selector["selectors"]}
    specs = {s["model_id"]: s for s in p["model_specs"]}
    aggregates = defaultdict(list); cohort_metrics = []; family_parameters = []
    for packet in packets:
        context = contexts[(packet["cohort_id"], packet["seed"])]
        if any(packet[k] != context[k] for k in ("station", "source", "season", "split_boundaries", "training")):
            raise StudyEvaluationError("TEST_SOURCE_SPLIT_OR_CHECKPOINT_DIFFERS_FROM_FROZEN_VALIDATION")
        if set(packet["pair_ids"]) & set(context["pair_ids"]): raise StudyEvaluationError("VALIDATION_AND_TEST_PAIR_ID_REUSED")
        if not _clock(context["max_validation_target"]) < min(packet["_origins"]):
            raise StudyEvaluationError("LOCAL_VALIDATION_TARGET_NOT_STRICTLY_BEFORE_TEST_ORIGIN")
        for j, horizon in enumerate(p["horizons_minutes"]):
            choice = choices[(packet["cohort_id"], packet["seed"], horizon)]
            configurations = [{"model_id": model, "family": spec["family"], "parameters": spec["parameters"],
                               "metrics": _slice_metrics(packet, model, j, p["dimensions"])} for model, spec in specs.items()]
            metrics_by_id = {v["model_id"]: v["metrics"] for v in configurations}
            families = []
            for family in choice["family_choices"]:
                model = family["chosen_model_id"]
                families.append({"family": family["family"], "chosen_model_id": model, "parameters": specs[model]["parameters"],
                                 "selection_split": "SAME_COHORT_VALIDATION_ONLY", "metrics": metrics_by_id[model]})
                family_parameters.append({"cohort_id": packet["cohort_id"], "seed": packet["seed"], "horizon_minutes": horizon,
                                          "family": family["family"], "chosen_model_id": model, "parameters": specs[model]["parameters"]})
            selected = {"model_id": choice["selected_model_id"], "family": choice["selected_family"],
                        "selection_split": "SAME_COHORT_VALIDATION_ONLY", "metrics": metrics_by_id[choice["selected_model_id"]]}
            cohort_metrics.append({"cohort_id": packet["cohort_id"], "station": packet["station"], "season": packet["season"],
                                   "source": packet["source"], "seed": packet["seed"], "horizon_minutes": horizon,
                                   "configurations": configurations, "families": families, "selected_local_policy": selected,
                                   "training": packet["training"]})
            selected_slice = slice(j * p["dimensions"], (j + 1) * p["dimensions"])
            for family, model in [(v["family"], v["chosen_model_id"]) for v in families] + [("LOCAL_VALIDATION_POLICY", choice["selected_model_id"])]:
                aggregates[(horizon, family)].append({"cohort_id": packet["cohort_id"], "station": packet["station"], "season": packet["season"],
                    "seed": packet["seed"], "pair_ids": packet["pair_ids"], "origins": packet["_origins"],
                    "actual": packet["actual"][:, selected_slice], "prediction": packet["predictions"][model][:, selected_slice],
                    "persistence": packet["persistence"][:, selected_slice], "seasonal_naive": packet["seasonal_naive"][:, selected_slice],
                    "metrics": metrics_by_id[model]})
    macro = [{"horizon_minutes": horizon, "family": family, **_aggregate(entries)} for (horizon, family), entries in sorted(aggregates.items())]
    uncertainty = []
    for horizon in p["horizons_minutes"]:
        families = sorted({family for h, family in aggregates if h == horizon and family != "LOCAL_VALIDATION_POLICY"})
        for a, b in combinations(families, 2):
            uncertainty.append({"horizon_minutes": horizon, "family_a": a, "family_b": b,
                                **_paired_uncertainty(aggregates[(horizon, a)], aggregates[(horizon, b)], horizon, p)})
    seed_variability = {"status": "NOT_ESTIMABLE", "reason": "SINGLE_PREDECLARED_TRAINING_SEED", "seeds": p["seeds"]}
    if len(p["seeds"]) > 1:
        seed_rows = []
        grouped = defaultdict(list)
        for row in cohort_metrics:
            for family in row["families"]: grouped[(row["cohort_id"], row["horizon_minutes"], family["family"])].append(family["metrics"]["mae"])
        for (cohort, horizon, family), values in sorted(grouped.items()):
            seed_rows.append({"cohort_id": cohort, "horizon_minutes": horizon, "family": family,
                              "mae_seed_std": float(np.std(values, ddof=1)), "mae_seed_range": [min(values), max(values)]})
        seed_variability = {"status": "DESCRIPTIVE_SEED_VARIATION", "seeds": p["seeds"], "rows": seed_rows,
                            "independent_observation_count_increased": False}
    result = {"schema_version": VERSION + "-report", "protocol_sha256": _digest(p),
              "selector_sha256": frozen_selector["selector_sha256"], "test_dataset_sha256": _digest([v["packet_sha256"] for v in packets]),
              "selection_scope": "FROZEN_COHORT_SEED_HORIZON_LOCAL_VALIDATION_ONLY", "test_winner_reselected": False,
              "cohort_metrics": cohort_metrics, "family_parameter_choices": family_parameters, "macro_per_horizon": macro,
              "paired_uncertainty": uncertainty, "seed_variability": seed_variability,
              "coverage": {"cohorts": len({v["cohort_id"] for v in packets}), "stations": sorted({v["station"] for v in packets}),
                           "seasons": sorted({v["season"] for v in packets}), "months": sorted({v["source"]["month"] for v in packets}), "seeds": p["seeds"]},
              "limitations": ["WITHIN_MONTH_LOCAL_REFIT_REPEATED_SEASONAL_EVALUATION_NOT_UNSEEN_STATION_OR_SEASON_GENERALIZATION",
                              "STATION_CODE_DOES_NOT_ESTABLISH_APPROVED_PHYSICAL_SENSOR_CONTINUITY",
                              "RAW_MAE_COMPARES_COMMON_SOURCE_ITEM_NUMBERS_WITH_UNAPPROVED_PHYSICAL_SCALE",
                              "OVERLAPPING_FORECAST_ERRORS_ARE_NOT_IID_AND_BLOCK_CONFIDENCE_MAY_BE_NOT_ESTIMABLE",
                              "MICRO_R2_MAY_INCLUDE_BETWEEN_STATION_LEVEL_DIFFERENCES_DIAGNOSTIC_ONLY",
                              "EPOCH_COUNT_ALONE_DOES_NOT_ESTABLISH_CONVERGENCE_OR_OPERATIONAL_READINESS"],
              "production_approved": False, "operational_writes": 0}
    return {**result, "report_sha256": _digest(result)}
