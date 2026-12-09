"""Typed metrics for a fixed [origin,node,horizon,component] population.

Directions use [sin(theta), cos(theta)]. Numerical vector axes are conditional
on the caller's declared source convention, never inferred geographic axes.
"""
from __future__ import annotations

import numpy as np

VERSION = "fusion-typed-metrics-1"


def representation(metadata):
    value = metadata.get("representation", "SCALAR")
    aliases = {"SCALAR": "SCALAR", "CIRCULAR": "CIRCULAR", "CIRCULAR_DEGREES": "CIRCULAR",
               "CIRCULAR_DIRECTION": "CIRCULAR", "VECTOR": "VECTOR", "VECTOR_UV": "VECTOR",
               "VECTOR_UV_CONDITIONAL": "VECTOR"}
    if value not in aliases:
        raise ValueError("FUSION_REPRESENTATION_UNSUPPORTED")
    return aliases[value]


def normalize_direction(value):
    value = np.asarray(value, dtype=np.float64)
    if value.shape[-1] != 2 or not np.isfinite(value).all():
        raise ValueError("FUSION_SIN_COS_FINITE_COMPONENTS_REQUIRED")
    norm = np.linalg.norm(value, axis=-1, keepdims=True)
    if (norm <= 1e-12).any():
        raise ValueError("FUSION_UNDEFINED_ZERO_DIRECTION")
    return value / norm


def project_prediction(value, metadata):
    value = np.asarray(value, dtype=np.float64)
    if not np.isfinite(value).all():
        raise ValueError("FUSION_NONFINITE_PREDICTION")
    return normalize_direction(value) if representation(metadata) == "CIRCULAR" else value


def decode_prediction(value, metadata):
    value = project_prediction(value, metadata)
    kind = representation(metadata)
    if kind == "CIRCULAR":
        return np.mod(np.rad2deg(np.arctan2(value[..., 0], value[..., 1])), 360.)
    if kind == "SCALAR":
        return value[..., 0]
    return value.copy()


def _wrapped(actual, prediction):
    truth = np.arctan2(actual[..., 0], actual[..., 1])
    forecast = np.arctan2(prediction[..., 0], prediction[..., 1])
    return (np.rad2deg(forecast - truth) + 180.) % 360. - 180.


def _point(actual, prediction, baseline, kind):
    error = prediction - actual
    result = {"samples": int(np.prod(actual.shape[:-1])), "r2": None}
    if kind == "CIRCULAR":
        error = _wrapped(actual, prediction)
        ref = _wrapped(actual, baseline) if baseline is not None else None
        sine, cosine = np.sin(np.deg2rad(error)).mean(), np.cos(np.deg2rad(error)).mean()
        resultant = float(np.hypot(sine, cosine))
        result.update(mae=float(np.abs(error).mean()), rmse=float(np.sqrt((error ** 2).mean())),
                      bias=float(np.rad2deg(np.arctan2(sine, cosine))) if resultant > 1e-12 else None,
                      wrapped_signed_mean_bias=float(error.mean()), error_resultant_length=resultant,
                      unit="DECLARED_SOURCE_DEGREES", bias_definition="CIRCULAR_MEAN_WRAPPED_ERROR_DEGREES",
                      error_definition="WRAPPED_PREDICTION_MINUS_ACTUAL_MINUS180_TO180")
        reference_rmse = float(np.sqrt((ref ** 2).mean())) if ref is not None else None
    elif kind == "VECTOR":
        norms = np.linalg.norm(error, axis=-1)
        bias = error.reshape(-1, 2).mean(axis=0)
        actual_speed, predicted_speed = np.linalg.norm(actual, axis=-1), np.linalg.norm(prediction, axis=-1)
        speed_error = predicted_speed - actual_speed
        result.update(mae=float(norms.mean()), rmse=float(np.sqrt((norms ** 2).mean())), bias=None,
                      u_bias=float(bias[0]), v_bias=float(bias[1]), component_bias=bias.tolist(),
                      numerical_x_bias=float(bias[0]), numerical_y_bias=float(bias[1]),
                      u_rmse=float(np.sqrt(np.mean(error[..., 0] ** 2))),
                      v_rmse=float(np.sqrt(np.mean(error[..., 1] ** 2))),
                      vector_bias_norm=float(np.linalg.norm(bias)), mean_vector_error_norm=float(norms.mean()),
                      component_axis_semantics="DECLARED_NUMERICAL_AXES_NOT_APPROVED_EAST_NORTH",
                      speed_mae=float(np.abs(speed_error).mean()), speed_rmse=float(np.sqrt(np.mean(speed_error ** 2))),
                      speed_bias=float(speed_error.mean()),
                      speed_definition="MAGNITUDE_OF_AGGREGATED_NUMERICAL_VECTOR_NOT_MEAN_NATIVE_SPEED",
                      bias_definition="NO_GENERIC_SIGNED_VECTOR_BIAS_USE_COMPONENT_BIAS",
                      error_definition="EUCLIDEAN_COMPONENT_ERROR_NORM")
        moving = actual_speed > 1e-12
        undefined_prediction = moving & (predicted_speed <= 1e-12)
        result["direction_defined_actual_samples"] = int(moving.sum())
        if moving.any() and not undefined_prediction.any():
            angle_error = _wrapped(actual[moving], prediction[moving])
            sine, cosine = np.sin(np.deg2rad(angle_error)).mean(), np.cos(np.deg2rad(angle_error)).mean()
            result.update(direction_mae=float(np.abs(angle_error).mean()),
                          direction_rmse=float(np.sqrt(np.mean(angle_error ** 2))),
                          direction_bias=float(np.rad2deg(np.arctan2(sine, cosine))) if np.hypot(sine, cosine) > 1e-12 else None,
                          direction_status="DEFINED_ON_FIXED_ACTUAL_NONZERO_SPEED_POPULATION")
        else:
            result.update(direction_mae=None, direction_rmse=None, direction_bias=None,
                          direction_status="UNDEFINED_PREDICTED_ZERO_VECTOR" if undefined_prediction.any() else "NO_NONZERO_ACTUAL_VECTOR")
        reference_rmse = float(np.sqrt(np.mean(np.sum((baseline - actual) ** 2, axis=-1)))) if baseline is not None else None
    else:
        variance = float(np.sum((actual - actual.mean()) ** 2))
        result.update(mae=float(np.abs(error).mean()), rmse=float(np.sqrt(np.mean(error ** 2))),
                      bias=float(error.mean()), r2=float(1 - np.sum(error ** 2) / variance) if variance > 0 else None,
                      bias_definition="SIGNED_PREDICTION_MINUS_ACTUAL_NATIVE_NUMERIC",
                      error_definition="SIGNED_SCALAR_NATIVE_NUMERIC_ERROR")
        reference_rmse = float(np.sqrt(np.mean((baseline - actual) ** 2))) if baseline is not None else None
    result.update(baseline_rmse=reference_rmse,
                  skill_vs_persistence=1 - result["rmse"] / reference_rmse if reference_rmse is not None and reference_rmse > 0 else None)
    result["selection_loss"] = result["mae"]
    return result


def evaluate(actual, predicted, baseline=None, metadata=None):
    metadata = metadata or {}
    kind = representation(metadata)
    actual, predicted = np.asarray(actual, dtype=np.float64), np.asarray(predicted, dtype=np.float64)
    if actual.ndim != 4 or min(actual.shape) < 1 or actual.shape != predicted.shape:
        raise ValueError("FUSION_FIXED_POPULATION_SHAPE_REQUIRED")
    if actual.shape[-1] != (1 if kind == "SCALAR" else 2) or not np.isfinite(actual).all():
        raise ValueError("FUSION_TARGET_COMPONENTS_REQUIRED")
    actual = project_prediction(actual, metadata)
    predicted = project_prediction(predicted, metadata)
    if baseline is not None:
        baseline = np.asarray(baseline, dtype=np.float64)
        if baseline.shape != actual.shape:
            raise ValueError("FUSION_BASELINE_COMMON_POPULATION_REQUIRED")
        baseline = project_prediction(baseline, metadata)
    nodes = metadata.get("node_ids", list(map(str, range(actual.shape[1]))))
    horizons = metadata.get("horizons_minutes", list(range(actual.shape[2])))
    if len(nodes) != actual.shape[1] or len(set(nodes)) != len(nodes) or len(horizons) != actual.shape[2]:
        raise ValueError("FUSION_NODE_OR_HORIZON_IDENTITY_MISMATCH")
    overall = _point(actual, predicted, baseline, kind)
    per_node = [{"node_id": node, **_point(actual[:, n], predicted[:, n], None if baseline is None else baseline[:, n], kind),
                 "per_horizon": [{"horizon_minutes": minutes,
                                  **_point(actual[:, n, h], predicted[:, n, h],
                                           None if baseline is None else baseline[:, n, h], kind)}
                                 for h, minutes in enumerate(horizons)]}
                for n, node in enumerate(nodes)]
    per_horizon = [{"horizon_minutes": minutes, **_point(actual[:, :, h], predicted[:, :, h], None if baseline is None else baseline[:, :, h], kind)}
                   for h, minutes in enumerate(horizons)]
    return {"metric_semantics_version": VERSION, "representation": kind, "global": overall,
            "selection_loss": overall["mae"], "per_node": per_node, "per_horizon": per_horizon,
            "weighting": "EQUAL_COMMON_ROWS_SOURCE_CODE_NODES_NOT_INDEPENDENT_PHYSICAL_STATIONS",
            "population_policy": "NO_CANDIDATE_SPECIFIC_FILTERING_NO_FILL", "physical_approved": False}
