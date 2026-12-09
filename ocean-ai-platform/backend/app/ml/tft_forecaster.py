# SPDX-License-Identifier: Apache-2.0
"""PyTorch TFT point-forecast adaptation for declared native-clock horizons.

Architecture: Lim et al., Temporal Fusion Transformers (arXiv:1912.09363),
and Google Research's Apache-2.0 ``tft/libs/tft_model.py``. This is a new
PyTorch implementation, not the upstream TensorFlow code or its benchmark.
See vendor/tft/provenance.json and LICENSE for the pinned references.

The existing adapter owns TRAIN-only scaling, loss, splits and persistence.
This module accepts past observations only. Known future inputs are generated
from declared cadence/horizon metadata; future observations are never inputs.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

import torch
from torch import Tensor, nn
from torch.nn import functional as F
from torch.nn.utils.rnn import pack_padded_sequence, pad_packed_sequence, pad_sequence


ARCHITECTURE = "TFT_PYTORCH_SPARSE_HORIZON_POINT_V1"
UPSTREAM = {
    "repository": "https://github.com/google-research/google-research",
    "commit": "5b09c22d73a9d35eb6c5d2a99b95677a45053466",
    "file": "tft/libs/tft_model.py",
    "sha256": "53f0046e12b9b79ffea096516b2278774e65d760df684f97600341b9abef9a2c",
    "license": "Apache-2.0",
    "paper": "https://arxiv.org/abs/1912.09363",
}
KNOWN_FEATURES = (
    "relative_native_minutes_div_1440",
    "signed_log1p_relative_cadence_steps",
    "interval_native_minutes_div_1440",
    "is_future_token",
)


def _integer(value, name, minimum, maximum):
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise ValueError(f"{name} must be an integer in [{minimum}, {maximum}]")
    return value


class GatedLinearUnit(nn.Module):
    """Independent linear value/gate projections, as in the TFT GLU."""

    def __init__(self, input_size, output_size, dropout=0.0):
        super().__init__()
        self.dropout = nn.Dropout(dropout)
        self.value = nn.Linear(input_size, output_size)
        self.gate = nn.Linear(input_size, output_size)

    def forward(self, x):
        x = self.dropout(x)
        return self.value(x) * torch.sigmoid(self.gate(x))


class GateAddNorm(nn.Module):
    def __init__(self, hidden_size, dropout=0.0):
        super().__init__()
        self.gate = GatedLinearUnit(hidden_size, hidden_size, dropout)
        self.norm = nn.LayerNorm(hidden_size)

    def forward(self, x, residual):
        return self.norm(residual + self.gate(x))


class GatedResidualNetwork(nn.Module):
    """TFT GRN: optional context, ELU, linear, GLU, residual and LayerNorm."""

    def __init__(self, input_size, hidden_size, output_size=None, *, context_size=None, dropout=0.0):
        super().__init__()
        output_size = hidden_size if output_size is None else output_size
        self.input_projection = nn.Linear(input_size, hidden_size)
        self.context_projection = nn.Linear(context_size, hidden_size, bias=False) if context_size else None
        self.hidden_projection = nn.Linear(hidden_size, output_size)
        self.skip = nn.Identity() if input_size == output_size else nn.Linear(input_size, output_size)
        self.gate = GatedLinearUnit(output_size, output_size, dropout)
        self.norm = nn.LayerNorm(output_size)

    def forward(self, x, context=None):
        hidden = self.input_projection(x)
        if context is not None:
            if self.context_projection is None:
                raise ValueError("This GRN has no declared context input")
            projected = self.context_projection(context)
            while projected.ndim < hidden.ndim:
                projected = projected.unsqueeze(-2)
            hidden = hidden + projected
        hidden = self.hidden_projection(F.elu(hidden))
        return self.norm(self.skip(x) + self.gate(hidden))


class VariableSelectionNetwork(nn.Module):
    """Per-variable embeddings/GRNs, contextual softmax weights and aggregation."""

    def __init__(self, variables, hidden_size, *, context_size=None, dropout=0.0):
        super().__init__()
        self.variables = _integer(variables, "variables", 1, 128)
        self.embeddings = nn.ModuleList(nn.Linear(1, hidden_size) for _ in range(variables))
        self.transforms = nn.ModuleList(
            GatedResidualNetwork(hidden_size, hidden_size, dropout=dropout) for _ in range(variables)
        )
        self.selection = GatedResidualNetwork(
            variables * hidden_size, hidden_size, variables,
            context_size=context_size, dropout=dropout,
        )

    def forward(self, values, context=None):
        if values.shape[-1] != self.variables:
            raise ValueError("Variable selection input does not match declared variables")
        embedded = [layer(values[..., index:index + 1]) for index, layer in enumerate(self.embeddings)]
        weights = torch.softmax(self.selection(torch.cat(embedded, dim=-1), context), dim=-1)
        transformed = torch.stack([grn(item) for grn, item in zip(self.transforms, embedded)], dim=-2)
        return (weights.unsqueeze(-1) * transformed).sum(dim=-2), weights


class InterpretableTemporalAttention(nn.Module):
    """TFT attention: head-specific Q/K, one shared V, mean heads (not concat).

    The returned weights are pre-dropout, causal, and zero for padding queries
    and keys. Fully masked rows remain zero instead of producing NaNs.
    """

    def __init__(self, hidden_size, heads=4, dropout=0.0):
        super().__init__()
        if hidden_size % heads:
            raise ValueError("hidden_size must be divisible by attention heads")
        self.heads, self.head_size = heads, hidden_size // heads
        self.query = nn.Linear(hidden_size, hidden_size, bias=False)
        self.key = nn.Linear(hidden_size, hidden_size, bias=False)
        self.shared_value = nn.Linear(hidden_size, self.head_size, bias=False)
        self.projection = nn.Linear(self.head_size, hidden_size, bias=False)
        self.dropout = nn.Dropout(dropout)

    def forward(self, values, padding_mask=None):
        batch, steps, _ = values.shape
        query = self.query(values).reshape(batch, steps, self.heads, self.head_size).transpose(1, 2)
        key = self.key(values).reshape(batch, steps, self.heads, self.head_size).transpose(1, 2)
        shared = self.shared_value(values).unsqueeze(1)
        scores = query @ key.transpose(-1, -2) / math.sqrt(self.head_size)
        allowed = torch.ones(steps, steps, dtype=torch.bool, device=values.device).tril()[None, None]
        if padding_mask is not None:
            if padding_mask.shape != (batch, steps) or padding_mask.dtype != torch.bool:
                raise ValueError("Attention padding mask must be boolean [batch, time]")
            allowed = allowed & ~padding_mask[:, None, None, :] & ~padding_mask[:, None, :, None]
        scores = scores.masked_fill(~allowed, torch.finfo(scores.dtype).min)
        weights = torch.softmax(scores, dim=-1).masked_fill(~allowed, 0.0)
        weights = weights / weights.sum(dim=-1, keepdim=True).clamp_min(torch.finfo(weights.dtype).tiny)
        heads = self.dropout(weights @ shared)
        output = self.dropout(self.projection(heads.mean(dim=1)))
        if padding_mask is not None:
            output = output.masked_fill(padding_mask.unsqueeze(-1), 0.0)
        return output, weights


def _masked_lstm(layer, values, initial_state, mask):
    """Run the fast LSTM path normally; compact/scatter explicitly masked inputs."""
    if not bool(mask.any()):
        return layer(values, initial_state)
    lengths = (~mask).sum(dim=1)
    if bool((lengths == 0).any()):
        raise ValueError("Every recurrent sequence needs at least one valid token")
    positions = [torch.nonzero(~row, as_tuple=False).flatten() for row in mask]
    compact = pad_sequence([values[index, at] for index, at in enumerate(positions)], batch_first=True)
    packed = pack_padded_sequence(compact, lengths.cpu(), batch_first=True, enforce_sorted=False)
    encoded, state = layer(packed, initial_state)
    encoded, _ = pad_packed_sequence(encoded, batch_first=True)
    restored = torch.zeros_like(values)
    for index, at in enumerate(positions):
        restored[index, at] = encoded[index, :len(at)]
    return restored, state


class TFTForecaster(nn.Module):
    """TFT point adaptation with a causal sparse-horizon decoder.

    ``x`` is [B,L,D], oldest to newest, or the equivalent [B,L*D] lag matrix.
    Output is [B,H*D], in configured horizon-major order. Optional static
    features are accepted only when their dimension is explicitly declared;
    the current adapter supplies none. No future-observation argument exists.
    """

    def __init__(self, input_dimensions, output_dimensions, hidden_size, lookback, parameters=None, config=None):
        super().__init__()
        if parameters is not None and not isinstance(parameters, Mapping):
            raise ValueError("TFT parameters must be a mapping")
        if config is not None and not isinstance(config, Mapping):
            raise ValueError("TFT config must be a mapping")
        p, config = dict(parameters or {}), dict(config or {})
        supported = {"hidden_size", "batch_size", "patience", "epochs", "n_heads", "dropout", "static_dimensions"}
        unknown = set(p) - supported
        if unknown:
            raise ValueError("Unsupported TFT parameters: " + ", ".join(sorted(str(key) for key in unknown)))
        self.input_dimensions = _integer(input_dimensions, "input_dimensions", 1, 64)
        self.output_dimensions = _integer(output_dimensions, "output_dimensions", 1, 128)
        self.hidden_size = _integer(hidden_size, "hidden_size", 4, 256)
        if "hidden_size" in p and p["hidden_size"] != hidden_size:
            raise ValueError("TFT hidden_size parameter differs from the factory architecture")
        self.lookback = _integer(lookback, "lookback", 2, 512)
        if output_dimensions % input_dimensions:
            raise ValueError("output_dimensions must equal horizon_count * input_dimensions")
        self.horizon_count = output_dimensions // input_dimensions
        raw_horizons = config.get("horizons_minutes")
        if not isinstance(raw_horizons, Sequence) or isinstance(raw_horizons, (str, bytes)):
            raise ValueError("Explicit horizons_minutes metadata is required")
        if len(raw_horizons) != self.horizon_count:
            raise ValueError("horizons_minutes must match horizon-major output dimensions")
        if any(isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0 for value in raw_horizons):
            raise ValueError("horizons_minutes must be finite positive numbers")
        self.horizons_minutes = tuple(float(value) for value in raw_horizons)
        if list(self.horizons_minutes) != sorted(set(self.horizons_minutes)):
            raise ValueError("horizons_minutes must be unique and increasing")
        cadence = config.get("cadence_seconds")
        if isinstance(cadence, bool) or not isinstance(cadence, (int, float)) or not math.isfinite(cadence) or cadence <= 0:
            raise ValueError("Explicit positive native cadence_seconds is required")
        self.cadence_seconds = float(cadence)
        steps = [minutes * 60 / cadence for minutes in self.horizons_minutes]
        if any(abs(value - round(value)) > 1e-8 for value in steps):
            raise ValueError("Each horizon must be an exact native cadence multiple")
        heads = p.get("n_heads", 4 if hidden_size % 4 == 0 else 1)
        self.heads = _integer(heads, "n_heads", 1, 8)
        if hidden_size % self.heads:
            raise ValueError("hidden_size must be divisible by n_heads")
        dropout = p.get("dropout", 0.0)
        if isinstance(dropout, bool) or not isinstance(dropout, (int, float)) or not math.isfinite(dropout) or not 0 <= dropout <= 0.5:
            raise ValueError("dropout must be finite and between 0 and 0.5")
        self.dropout_rate = float(dropout)
        self.static_dimensions = _integer(p.get("static_dimensions", 0), "static_dimensions", 0, 64)
        self.static_selection = VariableSelectionNetwork(self.static_dimensions, hidden_size, dropout=dropout) if self.static_dimensions else None
        self.selection_context = GatedResidualNetwork(hidden_size, hidden_size, dropout=dropout)
        self.enrichment_context = GatedResidualNetwork(hidden_size, hidden_size, dropout=dropout)
        self.initial_hidden = GatedResidualNetwork(hidden_size, hidden_size, dropout=dropout)
        self.initial_cell = GatedResidualNetwork(hidden_size, hidden_size, dropout=dropout)
        known_count = len(KNOWN_FEATURES)
        self.historical_selection = VariableSelectionNetwork(input_dimensions + known_count, hidden_size, context_size=hidden_size, dropout=dropout)
        self.future_selection = VariableSelectionNetwork(known_count, hidden_size, context_size=hidden_size, dropout=dropout)
        self.encoder = nn.LSTM(hidden_size, hidden_size, batch_first=True)
        self.decoder = nn.LSTM(hidden_size, hidden_size, batch_first=True)
        self.recurrent_skip = GateAddNorm(hidden_size, dropout)
        self.static_enrichment = GatedResidualNetwork(hidden_size, hidden_size, context_size=hidden_size, dropout=dropout)
        self.temporal_attention = InterpretableTemporalAttention(hidden_size, self.heads, dropout)
        self.attention_skip = GateAddNorm(hidden_size, dropout)
        self.positionwise = GatedResidualNetwork(hidden_size, hidden_size, dropout=dropout)
        self.final_skip = GateAddNorm(hidden_size, dropout)
        self.point_head = nn.Linear(hidden_size, input_dimensions)
        past_minutes = torch.arange(1 - lookback, 1, dtype=torch.float32) * (cadence / 60)
        future_minutes = torch.tensor(self.horizons_minutes, dtype=torch.float32)
        self.register_buffer("past_known_features", self._known_features(past_minutes, cadence / 60, future=False))
        self.register_buffer("future_known_features", self._known_features(future_minutes, cadence / 60, future=True))
        self.model_metadata = {
            "architecture": ARCHITECTURE,
            "upstream": dict(UPSTREAM),
            "components": ["CONTINUOUS_VARIABLE_EMBEDDINGS", "VARIABLE_SELECTION_GRN_SOFTMAX", "STATIC_CONTEXT_GRNS", "LSTM_ENCODER_DECODER", "STATIC_ENRICHMENT", "SHARED_VALUE_MEAN_HEAD_CAUSAL_ATTENTION", "GATED_RESIDUAL_SKIPS"],
            "output_mapping": "HORIZON_MAJOR_POINT_FORECAST_PER_DECLARED_SPARSE_HORIZON",
            "horizons_minutes": list(self.horizons_minutes),
            "cadence_seconds": self.cadence_seconds,
            "covariates": {
                "observed_dimensions": input_dimensions,
                "known_future_features": list(KNOWN_FEATURES),
                "known_future_source": "DECLARED_NATIVE_CADENCE_AND_RELATIVE_HORIZON_ONLY",
                "absolute_clock_used": False, "external_future_covariates_used": False,
                "future_observation_inputs_used": False,
                "static_dimensions": self.static_dimensions,
                "static_policy": "EXPLICIT_CALLER_SUPPLIED_STATIC_FEATURES_REQUIRED" if self.static_dimensions else "NO_SOURCE_STATIC_COVARIATES_ZERO_INPUT_LEARNED_CONSTANT_CONTEXT",
                "single_observed_variable_degenerate": input_dimensions == 1,
            },
            "training_preprocessing": "EXTERNAL_ADAPTER_TRAIN_ONLY_SCALING_REQUIRED",
            "loss_head": "POINT_HEAD_FOR_EXTERNAL_MSE_NOT_ORIGINAL_QUANTILE_LOSS",
            "limitations": [
                "PyTorch architecture adaptation, not the original TensorFlow benchmark implementation or a reproduced accuracy result.",
                "Selected irregular horizons are sparse decoder tokens with explicit interval features; the original decoder used a dense regular grid.",
                "Point estimates only; original quantile outputs, quantile calibration and prediction intervals are not implemented.",
                "Relative native-clock arithmetic does not confirm UTC, physical units, datum, sensor identity or future evidence availability.",
                "A scalar observed channel cannot yield comparative sensor importance; temporal selection also includes deterministic relative-time features.",
                "No absolute calendar or external future forcing is supplied. Static GRNs have learned constant context when source static covariates are absent.",
                "Padding output zeros are structural masked positions, never actual observations or valid forecast targets.",
            ],
        }

    @staticmethod
    def _known_features(minutes, cadence_minutes, *, future):
        first_gap = minutes[0] if future else torch.as_tensor(cadence_minutes, dtype=minutes.dtype)
        gaps = torch.cat([first_gap.reshape(1), minutes[1:] - minutes[:-1]])
        relative_steps = minutes / cadence_minutes
        return torch.stack([
            minutes / 1440.0,
            relative_steps.sign() * torch.log1p(relative_steps.abs()),
            gaps / 1440.0,
            torch.full_like(minutes, float(future)),
        ], dim=-1)

    def _signature(self):
        return {"architecture": ARCHITECTURE, "input_dimensions": self.input_dimensions, "output_dimensions": self.output_dimensions,
                "hidden_size": self.hidden_size, "lookback": self.lookback, "heads": self.heads,
                "dropout": self.dropout_rate, "static_dimensions": self.static_dimensions,
                "horizons_minutes": list(self.horizons_minutes), "cadence_seconds": self.cadence_seconds}

    def get_extra_state(self):
        return self._signature()

    def set_extra_state(self, state):
        if not isinstance(state, Mapping) or dict(state) != self._signature():
            raise ValueError("TFT artifact architecture/cadence/horizon metadata differs from the constructed model")

    @staticmethod
    def _mask(mask, batch, steps, device, name):
        if mask is None:
            return torch.zeros(batch, steps, dtype=torch.bool, device=device)
        if mask.shape != (batch, steps) or mask.dtype != torch.bool or mask.device != device:
            raise ValueError(f"{name} must be a boolean mask on the input device with shape [batch, time]")
        if bool(mask.all(dim=1).any()):
            raise ValueError(f"{name} cannot hide every token of a sequence")
        return mask

    def _forward(self, x, static_features=None, past_padding_mask=None, future_padding_mask=None):
        if x.ndim == 2 and x.shape[1] == self.lookback * self.input_dimensions:
            x = x.reshape(-1, self.lookback, self.input_dimensions)
        if x.ndim != 3 or tuple(x.shape[1:]) != (self.lookback, self.input_dimensions) or not x.shape[0] or not x.is_floating_point():
            raise ValueError("TFT expects a nonempty floating past lag tensor [B,L,D] or [B,L*D]")
        batch = x.shape[0]
        past_mask = self._mask(past_padding_mask, batch, self.lookback, x.device, "past_padding_mask")
        future_mask = self._mask(future_padding_mask, batch, self.horizon_count, x.device, "future_padding_mask")
        if not bool(torch.isfinite(x.masked_select(~past_mask.unsqueeze(-1))).all()):
            raise ValueError("Unmasked past observations must be finite; this model does not impute them")
        x = x.masked_fill(past_mask.unsqueeze(-1), 0.0)
        if self.static_selection is None:
            if static_features is not None:
                raise ValueError("No source static features were declared for this TFT")
            static = x.new_zeros(batch, self.hidden_size)
            static_weights = None
        else:
            if static_features is None or static_features.shape != (batch, self.static_dimensions) or not bool(torch.isfinite(static_features).all()):
                raise ValueError("Explicit finite static_features [B,static_dimensions] are required")
            static, static_weights = self.static_selection(static_features)
        selection_context = self.selection_context(static)
        enrichment_context = self.enrichment_context(static)
        initial_state = (self.initial_hidden(static).unsqueeze(0), self.initial_cell(static).unsqueeze(0))
        past_known = self.past_known_features.to(dtype=x.dtype).unsqueeze(0).expand(batch, -1, -1)
        future_known = self.future_known_features.to(dtype=x.dtype).unsqueeze(0).expand(batch, -1, -1)
        historical, historical_weights = self.historical_selection(torch.cat([x, past_known], dim=-1), selection_context)
        future, future_weights = self.future_selection(future_known, selection_context)
        historical = historical.masked_fill(past_mask.unsqueeze(-1), 0.0)
        future = future.masked_fill(future_mask.unsqueeze(-1), 0.0)
        encoded, state = _masked_lstm(self.encoder, historical, initial_state, past_mask)
        decoded, _ = _masked_lstm(self.decoder, future, state, future_mask)
        all_mask = torch.cat([past_mask, future_mask], dim=1)
        selected = torch.cat([historical, future], dim=1)
        local = self.recurrent_skip(torch.cat([encoded, decoded], dim=1), selected)
        enriched = self.static_enrichment(local, enrichment_context).masked_fill(all_mask.unsqueeze(-1), 0.0)
        attended, attention = self.temporal_attention(enriched, all_mask)
        attended = self.attention_skip(attended, enriched)
        fused = self.final_skip(self.positionwise(attended), local)
        predicted = self.point_head(fused[:, self.lookback:]).masked_fill(future_mask.unsqueeze(-1), 0.0)
        diagnostics = {
            "attention": attention,
            "mean_attention": attention.mean(dim=1),
            "historical_variable_weights": historical_weights.masked_fill(past_mask.unsqueeze(-1), 0.0),
            "future_variable_weights": future_weights.masked_fill(future_mask.unsqueeze(-1), 0.0),
            "static_variable_weights": static_weights,
            "padding_mask": all_mask,
            "historical_variable_names": [f"observed_{index}" for index in range(self.input_dimensions)] + list(KNOWN_FEATURES),
            "future_variable_names": list(KNOWN_FEATURES),
        }
        return predicted.reshape(batch, self.output_dimensions), diagnostics

    def forward(self, x, static_features=None, past_padding_mask=None, future_padding_mask=None):
        return self._forward(x, static_features, past_padding_mask, future_padding_mask)[0]

    def forward_with_diagnostics(self, x, static_features=None, past_padding_mask=None, future_padding_mask=None):
        """Return predictions plus actual learned weights; not causal fault attribution."""
        return self._forward(x, static_features, past_padding_mask, future_padding_mask)


def build_tft(input_dimensions, output_dimensions, hidden_size, lookback, parameters=None, config=None):
    """Factory used by the common adapter at fit and state_dict reload time."""
    return TFTForecaster(input_dimensions, output_dimensions, hidden_size, lookback, parameters, config)
