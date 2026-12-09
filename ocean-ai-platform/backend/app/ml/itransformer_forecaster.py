"""Pinned original-author iTransformer with a declared sparse-horizon head.

The model treats observation variables as tokens and projects the time axis into
each token embedding. The wrapper only validates historical inputs and flattens
the original (B,H,D) output. Global preprocessing remains the caller's TRAIN-only
responsibility. No known-future covariates, clocks, coordinates or data are made up.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from types import SimpleNamespace

import torch
from torch import nn

from app.ml.vendor.itransformer.iTransformer import Model as OriginalITransformer


UPSTREAM_COMMIT = "c2426e68ca13f74aaec08045c5c724d8ad328124"
VENDOR = Path(__file__).parent / "vendor" / "itransformer"


def upstream_provenance(*, verify=True):
    """Check both retained originals and the exact selected-class runtime copies."""
    path = VENDOR / "provenance.json"
    binary = path.read_bytes()
    provenance = json.loads(binary)
    if provenance.get("commit") != UPSTREAM_COMMIT or provenance.get("license") != "MIT":
        raise ValueError("iTransformer pinned source identity or license differs")
    if verify:
        for descriptor in provenance["files"]:
            runtime_path = VENDOR / descriptor["file"]
            if hashlib.sha256(runtime_path.read_bytes()).hexdigest() != descriptor["vendored_sha256"]:
                raise ValueError("iTransformer vendored source digest mismatch: " + descriptor["file"])
            original_copy = descriptor.get("original_copy")
            if original_copy and hashlib.sha256((VENDOR / original_copy).read_bytes()).hexdigest() != descriptor["original_sha256"]:
                raise ValueError("iTransformer retained original digest mismatch: " + descriptor["file"])
    return {**provenance, "provenance_sha256": hashlib.sha256(binary).hexdigest()}


def _integer(value, name, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be an integer between {low} and {high}")
    return value


def _real(value, name, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{name} must be a finite number between {low} and {high}")
    return float(value)


def original_config(*, input_dimensions, output_dimensions, lookback_steps, hidden_size=24,
                    parameters=None, horizons_minutes=None, cadence_seconds=None, training_profile=None):
    """Build original constructor arguments without substituting another architecture."""
    dimensions = _integer(input_dimensions, "input_dimensions", 1, 64)
    targets = _integer(output_dimensions, "output_dimensions", 1, 128)
    lookback = _integer(lookback_steps, "lookback_steps", 2, 4096)
    hidden = _integer(hidden_size, "hidden_size", 4, 256)
    if targets % dimensions:
        raise ValueError("output_dimensions must be H * input_dimensions in horizon-major order")
    h_count = targets // dimensions
    if not isinstance(horizons_minutes, (list, tuple)) or len(horizons_minutes) != h_count:
        raise ValueError("Exactly H explicitly selected horizons_minutes are required")
    maximum = 43200 if training_profile == "LONG_TERM_STUDY_V1" else 4320
    horizons = [_real(value, "horizon_minutes", 1e-6, maximum) for value in horizons_minutes]
    if horizons != sorted(set(horizons)):
        raise ValueError("Selected horizons must be unique and increasing")
    cadence = _real(cadence_seconds, "cadence_seconds", 1e-6, 86400)
    if any(not math.isclose(h * 60 / cadence, round(h * 60 / cadence), rel_tol=0, abs_tol=1e-9) for h in horizons):
        raise ValueError("Every selected horizon must match an exact native cadence multiple")
    if parameters is not None and not isinstance(parameters, dict):
        raise ValueError("parameters must be a mapping of declared training/model options")
    p = dict(parameters or {})
    allowed = {"hidden_size", "batch_size", "patience", "epochs",
               "n_heads", "n_layers", "d_ff", "dropout", "activation"}
    unknown = set(p) - allowed
    if unknown:
        raise ValueError("Unknown iTransformer parameter keys: " + ", ".join(sorted(str(k) for k in unknown)))
    heads = _integer(p.get("n_heads", 4), "n_heads", 1, 8)
    if hidden % heads:
        raise ValueError("hidden_size must be divisible by n_heads")
    layers = _integer(p.get("n_layers", 1), "n_layers", 1, 4)
    feedforward = _integer(p.get("d_ff", hidden * 2), "d_ff", hidden, 1024)
    dropout = _real(p.get("dropout", 0.0), "dropout", 0, 0.5)
    activation = p.get("activation", "gelu")
    if activation not in {"gelu", "relu"}:
        raise ValueError("activation must be gelu or relu")
    return SimpleNamespace(seq_len=lookback, pred_len=h_count, output_attention=False,
                           use_norm=True, d_model=hidden, embed="fixed", freq="h", dropout=dropout,
                           class_strategy="projection", factor=1, n_heads=heads,
                           d_ff=feedforward, e_layers=layers, activation=activation), horizons, cadence


class ITransformerForecaster(nn.Module):
    """Original inverted embedding + variate attention + time-axis projection."""

    def __init__(self, *, input_dimensions, output_dimensions, lookback_steps,
                 hidden_size=24, parameters=None, horizons_minutes=None, cadence_seconds=None, training_profile=None):
        super().__init__()
        config, horizons, cadence = original_config(input_dimensions=input_dimensions,
            output_dimensions=output_dimensions, lookback_steps=lookback_steps, hidden_size=hidden_size,
            parameters=parameters, horizons_minutes=horizons_minutes, cadence_seconds=cadence_seconds,
            training_profile=training_profile)
        provenance = upstream_provenance()
        self.input_dimensions = input_dimensions
        self.output_dimensions = output_dimensions
        self.lookback_steps = lookback_steps
        self.core = OriginalITransformer(config)
        self.model_metadata = {
            "architecture": "ORIGINAL_AUTHOR_ITRANSFORMER_INVERTED_VARIATE_TOKENS",
            "output_mapping": "ORIGINAL_H_OUTPUT_SLOTS_TRAINED_ON_DECLARED_HORIZON_MAJOR_TARGETS",
            "output_horizons_minutes": horizons,
            "output_native_step_offsets": [int(round(h * 60 / cadence)) for h in horizons],
            "pred_len_semantics": "COUNT_OF_SELECTED_HORIZON_SLOTS_NOT_CONTIGUOUS_NATIVE_STEPS",
            "time_embedding": "EACH_VARIABLE_PAST_LOOKBACK_PROJECTED_L_TO_D_MODEL",
            "attention_axis": "HISTORICAL_OBSERVATION_VARIABLES",
            "variate_tokens": input_dimensions,
            "single_variate_limitation": (
                "ONE_TOKEN_ATTENTION_HAS_NO_CROSS_VARIABLE_OR_SPATIAL_RELATIONSHIP"
                if input_dimensions == 1 else None),
            "normalization": "ORIGINAL_CAUSAL_PER_SAMPLE_PAST_WINDOW_MEAN_VARIANCE_WITH_DENORMALIZATION",
            "normalization_compatibility": "OUT_OF_PLACE_DIVISION_SAME_FORMULA_ENABLES_INPUT_GRADIENTS_PYTORCH_2_12",
            "external_scaling": "CALLER_TRAIN_ONLY_SCALING_UNCHANGED",
            "future_covariates_used": False,
            "timestamp_tokens_used": False,
            "spatial_geometry_used": False,
            "upstream": {"repository": provenance["repository"], "commit": provenance["commit"],
                         "license": provenance["license"], "provenance_sha256": provenance["provenance_sha256"]},
            "configuration": {"lookback_steps": lookback_steps, "selected_horizons": config.pred_len,
                              "hidden_size": hidden_size, "n_heads": config.n_heads,
                              "n_layers": config.e_layers, "d_ff": config.d_ff,
                              "dropout": config.dropout, "activation": config.activation},
        }

    def forward(self, x):
        if not isinstance(x, torch.Tensor) or not x.is_floating_point():
            raise ValueError("iTransformer input must be a floating-point historical tensor")
        if x.ndim == 2:
            if x.shape[1] != self.lookback_steps * self.input_dimensions:
                raise ValueError("Flattened input width differs from L * D")
            x = x.reshape(x.shape[0], self.lookback_steps, self.input_dimensions)
        if x.ndim != 3 or x.shape[1:] != (self.lookback_steps, self.input_dimensions) or not x.shape[0]:
            raise ValueError("iTransformer requires (B,L,D) historical windows with fixed feature order")
        if x.numel() > 12_000_000 or not torch.isfinite(x).all():
            raise ValueError("Historical window exceeds bounds or contains nonfinite values")
        output = self.core(x, None, None, None)
        # The optional original attention diagnostic does not change predictions.
        if isinstance(output, tuple):
            output = output[0]
        return output.reshape(x.shape[0], self.output_dimensions)


def build_itransformer(*, input_dimensions, output_dimensions, lookback_steps,
                       hidden_size=24, parameters=None, horizons_minutes=None, cadence_seconds=None,
                       training_profile=None, target_variable_indices=None):
    if training_profile != "LONG_TERM_STUDY_V1":
        if target_variable_indices is not None:
            raise ValueError("Target variable selection requires the explicit long-term research profile")
        return ITransformerForecaster(input_dimensions=input_dimensions, output_dimensions=output_dimensions,
            lookback_steps=lookback_steps, hidden_size=hidden_size, parameters=parameters,
            horizons_minutes=horizons_minutes, cadence_seconds=cadence_seconds)
    indices = [0] if target_variable_indices is None else target_variable_indices
    if (not isinstance(indices, list) or not indices or len(set(indices)) != len(indices)
            or any(type(i) is not int or not 0 <= i < input_dimensions for i in indices)
            or output_dimensions % len(indices)):
        raise ValueError("Long-term output mapping must select distinct input variable tokens")
    horizons = output_dimensions // len(indices)
    core = ITransformerForecaster(input_dimensions=input_dimensions, output_dimensions=horizons * input_dimensions,
        lookback_steps=lookback_steps, hidden_size=hidden_size, parameters=parameters,
        horizons_minutes=horizons_minutes, cadence_seconds=cadence_seconds, training_profile=training_profile)

    class TargetVariableSelection(nn.Module):
        """Retain original input-variable attention; supervise selected output variables."""

        def __init__(self):
            super().__init__()
            self.core = core
            self.model_metadata = {**core.model_metadata, "training_profile": training_profile,
                "output_mapping": "ORIGINAL_H_BY_INPUT_VARIABLE_OUTPUT_SELECT_DECLARED_TARGET_VARIABLES",
                "target_variable_indices": list(indices), "target_dimensions": output_dimensions,
                "unselected_outputs_supervised": False,
                "maximum_selected_horizon_minutes": 43200}

        def forward(self, x):
            return self.core(x).reshape(x.shape[0], horizons, input_dimensions)[:, :, indices].reshape(x.shape[0], output_dimensions)

    return TargetVariableSelection()
