"""Bounded development prediction adapters; no production approval or external downloads.

Inputs are raw oldest-to-newest lag windows, flattened as (N, L * D).
Targets are horizon-major (N, H * D). Scaling is fitted on training rows only.
Artifacts are server-produced ZIP envelopes, checked against a trusted manifest SHA
before deserializing an estimator. They must never be accepted as user uploads.
"""
from __future__ import annotations

import hashlib
import copy
import importlib.metadata
import io
import json
import math
import os
from pathlib import Path
import platform
import threading
import time
import zipfile

import numpy as np


FORMAT = "ocean-development-prediction-adapter-v1"
_TORCH_LOCK = threading.Lock()
_BASE = ("Persistence", "SeasonalNaive", "MovingAverage", "Harmonic", "Ridge",
         "RandomForest", "HistGradientBoosting", "XGBoost", "LightGBM", "LSTM", "GRU", "TCN", "PatchTST", "CNNLSTM",
         "ARIMA", "SARIMAX", "TFT", "iTransformer")
_NEURAL = {"LSTM", "GRU", "TCN", "PatchTST", "CNNLSTM", "TFT", "iTransformer"}
_STATISTICAL = {"ARIMA", "SARIMAX"}
_DETECTORS = ("IsolationForest", "OneClassSVM")
_SOURCES = {
    "numpy": ("https://numpy.org/doc/stable/", "BSD-3-Clause"),
    "scikit-learn": ("https://scikit-learn.org/stable/model_persistence.html", "BSD-3-Clause"),
    "torch": ("https://docs.pytorch.org/docs/stable/notes/serialization.html", "BSD-3-Clause"),
    "xgboost": ("https://xgboost.readthedocs.io/en/stable/python/python_api.html", "Apache-2.0"),
    "lightgbm": ("https://lightgbm.readthedocs.io/en/stable/Python-API.html", "MIT"),
    "statsmodels": ("https://www.statsmodels.org/stable/statespace.html", "BSD-3-Clause"),
}
_BLOCKED = {
    "ConvLSTM": ("Verified space-time grid, masks, and spatial observation split are missing.", "https://arxiv.org/abs/1506.04214"),
    "GNN": ("Station-edge or mesh topology, spatial holdout, and graph adapter are missing.", "https://pytorch-geometric.readthedocs.io/en/latest/"),
    "STGCN": ("Verified time-dependent station graph/edge geometry, spatial split and original ST-GCN port are missing.", "https://github.com/VeritasYin/STGCN_IJCAI-18"),
    "PhysicsInformed": ("Verified bathymetry, boundary forcing, physical units and solver contract are missing.", "https://github.com/maziarraissi/PINNs"),
    "PhysicsGuidedML": ("Physical units, bathymetry/forcing priors, a declared physical loss and executable adapter are missing.", "https://arxiv.org/abs/1710.11431"),
    "NumericalResidualCorrection": ("A versioned numerical forecast baseline aligned at issue/valid times is missing; residual correction adapter is not implemented.", "https://www.ecmwf.int/en/research/modelling-and-prediction"),
    "LSTMAutoencoder": ("A verified normal-only reference period, reconstruction window/threshold protocol and reconstruction adapter are not implemented.", "https://docs.pytorch.org/docs/stable/generated/torch.nn.LSTM.html"),
    "VAE": ("Latent reconstruction adapter, normal reference data and calibrated anomaly threshold are not implemented.", "https://arxiv.org/abs/1312.6114"),
    "TranAD": ("Original-author TranAD implementation has not been ported, licensed and evaluated on verified labeled anomaly windows.", "https://github.com/imperial-qore/TranAD"),
    "DriftDetection": ("A frozen reference distribution, event-label/threshold protocol and streaming change detector adapter are not implemented.", "https://riverml.xyz/latest/api/drift/"),
}


def _version(package):
    try:
        return importlib.metadata.version(package)
    except importlib.metadata.PackageNotFoundError:
        return None


def available_models():
    """Report executable adapters separately from unimplemented/data-blocked families."""
    result = []
    for model in _BASE + _DETECTORS:
        package = ("torch" if model in _NEURAL else
                   "statsmodels" if model in _STATISTICAL else
                   "xgboost" if model == "XGBoost" else
                   "lightgbm" if model == "LightGBM" else
                   "numpy" if model in _BASE[:4] else "scikit-learn")
        version = _version(package)
        source, license_id = _SOURCES[package]
        if model == "PatchTST":
            source = "https://github.com/yuqinie98/PatchTST/tree/204c21efe0b39603ad6e2ca640ef5896646ab1a9"
            license_id = "Apache-2.0; RevIN MIT; PyTorch BSD-3-Clause"
        elif model == "TFT":
            source = "https://github.com/google-research/google-research/tree/5b09c22d73a9d35eb6c5d2a99b95677a45053466/tft"
            license_id = "Apache-2.0 PyTorch adaptation; PyTorch BSD-3-Clause"
        elif model == "iTransformer":
            source = "https://github.com/thuml/iTransformer/tree/c2426e68ca13f74aaec08045c5c724d8ad328124"
            license_id = "MIT; PyTorch BSD-3-Clause"
        result.append({"id": model, "model_id": model,
                       "status": "AVAILABLE" if version else "UNAVAILABLE",
                       "reason": None if version else f"Required package {package} is not installed.",
                       "category": "NEURAL" if package == "torch" else "STATISTICAL" if model in _STATISTICAL else "BASELINE" if model in _BASE[:4] else "MACHINE_LEARNING",
                       "task": "ANOMALY_DETECTION" if model in _DETECTORS else "FORECASTING",
                       "library": package, "library_version": version, "license": license_id,
                       "source_url": source, "runtime": "CPU", "adapter_version": FORMAT})
    for model, (reason, source) in _BLOCKED.items():
        task = "ANOMALY_DETECTION" if model in {"LSTMAutoencoder", "VAE", "TranAD"} else "DRIFT_DETECTION" if model == "DriftDetection" else "FORECASTING"
        result.append({"id": model, "model_id": model, "status": "BLOCKED", "reason": reason,
                       "category": "EXTERNAL_ARCHITECTURE", "task": task, "source_url": source,
                       "license": "NOT_VENDORED_LICENSE_REVIEW_REQUIRED", "runtime": None,
                       "adapter_version": FORMAT})
    return result


def _matrix(values, name, *, profile=None):
    result = np.asarray(values)
    if result.ndim != 2 or not result.shape[0] or not result.shape[1]:
        raise ValueError(f"{name} must be a nonempty two-dimensional matrix")
    long_term = profile == "LONG_TERM_STUDY_V1"
    max_elements, max_rows = (150_000_000, 200_000) if long_term else (20_000_000, 100_000)
    if result.size > max_elements or result.shape[0] > max_rows or result.shape[1] > 65_536:
        raise ValueError(f"{name} exceeds development resource bounds")
    result = np.asarray(result, dtype=np.float64)
    # Avoid an additional matrix-sized boolean allocation in the explicit large
    # research profile. Existing generic/lab limits remain unchanged.
    if any(not np.isfinite(result[at:at + 512]).all() for at in range(0, len(result), 512)):
        raise ValueError(f"{name} contains NaN or infinite values; no implicit imputation is allowed")
    return result


def _bounded(value, default, low, high, name):
    value = default if value is None else value
    if isinstance(value, bool) or not isinstance(value, (int, np.integer)) or not low <= int(value) <= high:
        raise ValueError(f"{name} must be an integer from {low} to {high}")
    return int(value)


def _json_safe(value):
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()
                if k not in {"x_validation", "y_validation", "train_origin_times", "val_origin_times"}}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _neural_factory_parameters(config, parameters):
    """Keep legacy construction intact; study training controls are not model inputs."""
    result = dict(parameters or {})
    if (config or {}).get("training_profile") in {"SEASONAL_STUDY_V1", "LONG_TERM_STUDY_V1"}:
        for key in ("batch_size", "patience", "epochs"):
            result.pop(key, None)
    return result


def _neural_training_protocol(config, parameters):
    """Freeze validated controls before training; never accept a TEST monitor."""
    profile = config.get("training_profile", "DEVELOPMENT_DEFAULT_V1")
    if profile not in {"DEVELOPMENT_DEFAULT_V1", "SEASONAL_STUDY_V1", "LONG_TERM_STUDY_V1"}:
        raise ValueError("Unknown neural training_profile")
    study = profile in {"SEASONAL_STUDY_V1", "LONG_TERM_STUDY_V1"}
    options = config.get("training_options", {})
    if not isinstance(options, dict):
        raise ValueError("training_options must be a mapping")
    allowed = {"min_epochs", "patience", "learning_rate", "lr_patience", "lr_factor",
               "min_learning_rate", "min_delta", "weight_decay", "gradient_clip_norm", "max_training_seconds"}
    if set(options) - allowed:
        raise ValueError("Unknown training_options: " + ", ".join(sorted(str(key) for key in set(options) - allowed)))
    if set(parameters) & (allowed - {"patience"}):
        raise ValueError("Neural training controls belong in config.training_options, not model parameters")
    forbidden = {"x_test", "y_test", "test_features", "test_targets", "test_origin_times", "test_loss", "test_metrics"}
    if set(config) & forbidden:
        raise ValueError("TEST data/metrics must remain outside neural training configuration")

    def real(key, default, low, high):
        value = options.get(key, default)
        if isinstance(value, bool) or not isinstance(value, (int, float, np.integer, np.floating)) or not math.isfinite(value) or not low <= value <= high:
            raise ValueError(f"{key} must be finite and in [{low}, {high}]")
        return float(value)

    epochs = _bounded(config.get("epochs", parameters.get("epochs")), 100 if study else 8,
                      50 if study else 1, 300 if study else 50, "epochs")
    minimum = _bounded(options.get("min_epochs"), 15 if study else 1, 10 if study else 1, epochs, "min_epochs")
    patience = _bounded(options.get("patience", parameters.get("patience")), 10 if study else 3,
                        10 if study else 1, 50 if study else 20, "patience")
    learning_rate = real("learning_rate", .001 if study else .003, 1e-6, .1)
    minimum_rate = real("min_learning_rate", min(1e-5, learning_rate), 1e-8, learning_rate)
    budget = options.get("max_training_seconds")
    if budget is not None:
        budget = real("max_training_seconds", None, .001, 86400)
    spacing = config.get("input_spacing_seconds", config.get("cadence_seconds"))
    if isinstance(spacing, bool) or not isinstance(spacing, (int, float, np.integer, np.floating)) or not math.isfinite(spacing) or not 0 < spacing <= 86400:
        raise ValueError("input_spacing_seconds must declare a positive finite native input interval")
    return {"schema_version": "neural-training-protocol-1", "profile": profile,
            "maximum_epochs": epochs, "min_epochs": minimum, "patience": patience,
            "learning_rate": learning_rate, "min_delta": real("min_delta", 1e-7, 0, 1),
            "optimizer": "ADAM", "weight_decay": real("weight_decay", 0, 0, .1),
            "gradient_clip_norm": real("gradient_clip_norm", 1, 1e-6, 100),
            "lr_scheduler": "REDUCE_ON_PLATEAU_VALIDATION_ONLY" if study else "DISABLED_LEGACY_PROFILE",
            "lr_patience": _bounded(options.get("lr_patience"), 4, 1, 50, "lr_patience"),
            "lr_factor": real("lr_factor", .5, .001, .999), "min_learning_rate": minimum_rate,
            "max_training_seconds": budget, "input_spacing_seconds": float(spacing),
            "input_spacing_policy": "DECLARED_NATIVE_ROW_SPACING_NO_TIMEZONE_OR_RESAMPLING_ASSERTION",
            "monitor": "VALIDATION_TRAIN_STANDARDIZED_MSE", "test_used_for_training": False,
            "batch_order": "FIXED_INPUT_ORDER_NO_SHUFFLE", "cpu_threads": 1 if study else None}


def regression_metrics(actual, predicted):
    actual, predicted = _matrix(actual, "actual"), _matrix(predicted, "predicted")
    if actual.shape != predicted.shape:
        raise ValueError("Evaluation shapes differ")
    error = predicted - actual
    mse = np.mean(error ** 2, axis=0)
    total = np.sum((actual - np.mean(actual, axis=0)) ** 2, axis=0)
    per_target = [{"mae": float(np.mean(np.abs(error[:, j]))), "rmse": float(np.sqrt(mse[j])),
                   "bias": float(np.mean(error[:, j])),
                   "r2": float(1 - np.sum(error[:, j] ** 2) / total[j]) if total[j] > 0 else None}
                  for j in range(actual.shape[1])]
    return {"rows": len(actual), "mae": float(np.mean(np.abs(error))),
            "rmse": float(np.sqrt(np.mean(error ** 2))), "bias": float(np.mean(error)),
            "per_target": per_target, "unit": "INPUT_TARGET_UNIT"}


class PredictionAdapter:
    """One real adapter instance with a shared lifecycle and persisted fitted state."""

    def __init__(self, model_id, config=None):
        if model_id not in _BASE + _DETECTORS:
            reason = _BLOCKED.get(model_id, ("Unknown adapter", ""))[0]
            raise ValueError(f"{model_id}: {reason}")
        self.model_id = model_id
        self.config = dict(config or {})
        self.parameters = dict(self.config.get("parameters") or {})
        self.model = None
        self.fitted = False
        self.fit_summary = {}
        self.runtime = {}
        self.x_mean = self.x_scale = self.y_mean = self.y_scale = None

    def validate_inputs(self, x, y=None):
        x = _matrix(x, "lag features", profile=self.config.get("training_profile"))
        dimensions = _bounded(self.config.get("observation_dimensions"), 1, 1, 64, "observation_dimensions")
        indices = list(range(dimensions))
        if self.config.get("training_profile") == "LONG_TERM_STUDY_V1":
            indices = self.config.get("target_variable_indices", [0])
            if (not isinstance(indices, list) or not indices or len(set(indices)) != len(indices)
                    or any(type(i) is not int or not 0 <= i < dimensions for i in indices)):
                raise ValueError("Long-term target_variable_indices must select distinct historical variables")
        self.target_variable_indices = indices
        self.target_observation_dimensions = len(indices)
        lookback = _bounded(self.config.get("lookback_steps"), x.shape[1] // dimensions, 1, 65_536, "lookback_steps")
        auxiliary = self.model_id == "SeasonalNaive" and self.config.get("seasonal_auxiliary") is True
        if auxiliary and x.shape[1] != self.config.get("target_dimensions"):
            raise ValueError("Seasonal auxiliary features must match horizon-major target width")
        if not auxiliary and x.shape[1] != lookback * dimensions:
            raise ValueError("lag feature width must equal lookback_steps * observation_dimensions")
        if self.fitted and x.shape[1] != self.n_features:
            raise ValueError("Prediction feature width differs from fitted model")
        if y is not None:
            y = _matrix(y, "targets", profile=self.config.get("training_profile"))
            if len(y) != len(x) or y.shape[1] % self.target_observation_dimensions or y.shape[1] > 128:
                raise ValueError("Targets must be horizon-major and align with lag rows")
            configured = self.config.get("target_dimensions", y.shape[1])
            if configured != y.shape[1]:
                raise ValueError("target_dimensions differs from actual target width")
            self.n_targets = y.shape[1]
        self.observation_dimensions, self.lookback_steps = dimensions, lookback
        self.n_features = x.shape[1]
        return x, y

    def prepare_features(self, x, *, fit=False):
        x, _ = self.validate_inputs(x)
        if fit:
            self.x_mean = np.mean(x, axis=0)
            self.x_scale = np.std(x, axis=0)
            self.x_scale = np.where(self.x_scale < 1e-12, 1.0, self.x_scale)
        if self.x_mean is None:
            raise ValueError("Training-only preprocessing has not been fitted")
        return (x - self.x_mean) / self.x_scale

    def _horizons(self):
        cadence = self.config.get("cadence_seconds")
        if isinstance(cadence, bool) or not isinstance(cadence, (int, float)) or not math.isfinite(cadence) or cadence <= 0:
            raise ValueError("Positive verified native cadence_seconds is required")
        n_horizons = self.n_targets // self.target_observation_dimensions
        horizons = self.config.get("horizons_minutes")
        if horizons is None:
            horizons = [self.config.get("horizon_minutes", cadence / 60)]
        if len(horizons) != n_horizons:
            raise ValueError("horizons_minutes length differs from horizon-major target count")
        if self.config.get("training_profile") == "LONG_TERM_STUDY_V1":
            if any(isinstance(h, bool) or not isinstance(h, (int, float)) or not 0 < h <= 43200 for h in horizons):
                raise ValueError("Long-term horizons must be finite positive minutes <= 43200")
        steps = np.asarray(horizons, dtype=float) * 60 / cadence
        if not np.isfinite(steps).all() or np.any(steps <= 0) or not np.allclose(steps, np.round(steps), atol=1e-9, rtol=0):
            raise ValueError("Forecast horizons must be positive exact native cadence multiples")
        return np.round(steps).astype(int), float(cadence)

    def fit(self, x, y, progress_callback=None):
        start = time.perf_counter()
        x, y = self.validate_inputs(x, y)
        if len(x) < 2:
            raise ValueError("At least two training examples are required")
        detector = self.model_id in _DETECTORS
        if detector:
            self.n_targets = 1
        elif y is None:
            raise ValueError("Forecasting adapters require actual training targets")
        else:
            self._horizons()
        if self.config.get("device") == "cuda" and self.model_id not in _NEURAL:
            raise ValueError("This development adapter supports CPU only")
        self.seed = _bounded(self.config.get("seed"), 42, 0, 2**31 - 1, "seed")
        self.runtime = {"python": platform.python_version(), "platform": platform.system(), "device": "cpu",
                        "libraries": {p: _version(p) for p in _SOURCES}, "licenses": {p: v[1] for p, v in _SOURCES.items()},
                        "sources": {p: v[0] for p, v in _SOURCES.items()}, "seed": self.seed}
        self.y_mean, self.y_scale = ((np.zeros(1), np.ones(1)) if detector else (np.mean(y, axis=0), np.std(y, axis=0)))
        self.y_scale = np.where(self.y_scale < 1e-12, 1.0, self.y_scale)
        scaled_x = self.prepare_features(x, fit=True)
        scaled_y = None if detector else (y - self.y_mean) / self.y_scale
        self.fit_summary = {"train_rows": len(x), "validation_rows": 0, "actual_epochs": 0,
                            "preprocessing_fit": "TRAIN_ONLY", "target_order": "HORIZON_MAJOR",
                            "lag_order": "OLDEST_TO_NEWEST", "history": []}
        if detector:
            self.fit_summary.update(task="ANOMALY_DETECTION", target_order="NO_TARGET_LABELS_UNSUPERVISED",
                                    target_labels_used=False, threshold_policy="ESTIMATOR_DEFAULT_ZERO_NOT_DOMAIN_APPROVED")
        if self.model_id == "SeasonalNaive":
            if self.config.get("seasonal_auxiliary") is True:
                self.fit_summary["seasonal_policy"] = "ENGINE_EXACT_CAUSAL_LOOKUP_COMMON_ORIGINS_NO_FUTURE_INPUT"
            else:
                _, cadence = self._horizons()
                raw_season = self.parameters.get("seasonal_period_steps", 86400 / cadence)
                if not float(raw_season).is_integer():
                    raise ValueError("Seasonal period must be an exact native cadence count")
                self.season = _bounded(int(raw_season), 1, 1, self.lookback_steps, "seasonal_period_steps")
        elif self.model_id == "MovingAverage":
            self.window = _bounded(self.parameters.get("window_steps"), min(self.lookback_steps, 6), 1, self.lookback_steps, "window_steps")
        elif self.model_id == "Harmonic":
            # Engineering candidate periods, not station-calibrated harmonic constants.
            periods = np.asarray(self.parameters.get("period_hours", [12.4206012, 12.0, 23.934472, 25.819338]), dtype=float)
            if periods.ndim != 1 or not 1 <= len(periods) <= 8 or not np.isfinite(periods).all() or np.any(periods <= 0):
                raise ValueError("Harmonic period_hours must contain 1..8 positive finite values")
            if self.lookback_steps < 2 * len(periods) + 1:
                raise ValueError("Insufficient lookback for harmonic basis rank")
            steps, cadence = self._horizons()
            def basis(times):
                phase = np.asarray(times)[:, None] * cadence / 3600 * 2 * np.pi / periods[None, :]
                return np.column_stack([np.ones(len(times)), np.sin(phase), np.cos(phase)])
            past = basis(np.arange(1 - self.lookback_steps, 1))
            self.harmonic_operator = basis(steps) @ np.linalg.pinv(past, rcond=1e-7)
            self.fit_summary["harmonic_period_hours"] = periods.tolist()
            self.fit_summary["harmonic_policy"] = "LOCAL_WINDOW_LEAST_SQUARES_ENGINEERING_PERIODS_NO_UTC_OR_DATUM_CLAIM"
        elif self.model_id in _STATISTICAL:
            from app.ml.statistical_forecasters import fit_statistical_forecaster
            self.model = fit_statistical_forecaster(self.model_id, x, y, self.config, progress_callback)
            self.fit_summary.update(self.model.fit_summary)
        elif self.model_id in _NEURAL:
            self._fit_neural(scaled_x, scaled_y, progress_callback)
        elif self.model_id != "Persistence":
            self._fit_estimator(scaled_x, scaled_y)
        self.fitted = True
        self.fit_summary["fit_seconds"] = time.perf_counter() - start
        if progress_callback:
            progress_callback({"stage": "ADAPTER_FIT_COMPLETE", "model_id": self.model_id, **self.fit_summary})
        return self

    def _fit_estimator(self, x, y):
        from sklearn.multioutput import MultiOutputRegressor
        p, seed = self.parameters, self.seed
        if self.model_id == "Ridge":
            from sklearn.linear_model import Ridge
            alpha = float(p.get("alpha", 1.0))
            if not math.isfinite(alpha) or alpha <= 0:
                raise ValueError("Ridge alpha must be positive and finite")
            self.model = Ridge(alpha=alpha)
        elif self.model_id == "RandomForest":
            from sklearn.ensemble import RandomForestRegressor
            self.model = RandomForestRegressor(n_estimators=_bounded(p.get("n_estimators"), 64, 1, 300, "n_estimators"),
                max_depth=_bounded(p.get("max_depth"), 8, 1, 20, "max_depth"), min_samples_leaf=2, n_jobs=1, random_state=seed)
        elif self.model_id == "HistGradientBoosting":
            from sklearn.ensemble import HistGradientBoostingRegressor
            estimator = HistGradientBoostingRegressor(max_iter=_bounded(p.get("max_iter"), 80, 1, 300, "max_iter"),
                max_leaf_nodes=15, learning_rate=0.06, early_stopping=False, random_state=seed)
            self.model = MultiOutputRegressor(estimator, n_jobs=1)
        elif self.model_id == "XGBoost":
            from xgboost import XGBRegressor
            estimator = XGBRegressor(n_estimators=_bounded(p.get("n_estimators"), 80, 1, 300, "n_estimators"),
                max_depth=_bounded(p.get("max_depth"), 4, 1, 12, "max_depth"), learning_rate=0.06,
                tree_method="hist", n_jobs=1, random_state=seed, device="cpu", objective="reg:squarederror")
            self.model = MultiOutputRegressor(estimator, n_jobs=1)
        elif self.model_id == "LightGBM":
            from lightgbm import LGBMRegressor
            estimator = LGBMRegressor(n_estimators=_bounded(p.get("n_estimators"), 80, 1, 300, "n_estimators"),
                max_depth=6, num_leaves=15, learning_rate=0.06, n_jobs=1, random_state=seed,
                verbosity=-1, deterministic=True, force_col_wise=True)
            self.model = MultiOutputRegressor(estimator, n_jobs=1)
        elif self.model_id == "IsolationForest":
            from sklearn.ensemble import IsolationForest
            self.model = IsolationForest(n_estimators=80, random_state=seed, n_jobs=1, contamination="auto")
            self.model.fit(x)
            self.fit_summary["score_policy"] = "NEGATIVE_DECISION_FUNCTION_HIGHER_IS_ANOMALOUS_NO_LABELED_ACCURACY_CLAIM"
            return
        elif self.model_id == "OneClassSVM":
            from sklearn.svm import OneClassSVM
            if len(x) > 5000:
                raise ValueError("OneClassSVM is limited to 5000 training examples")
            self.model = OneClassSVM(nu=0.05, gamma="scale")
            self.model.fit(x)
            self.fit_summary["score_policy"] = "NEGATIVE_DECISION_FUNCTION_HIGHER_IS_ANOMALOUS_NO_LABELED_ACCURACY_CLAIM"
            return
        else:
            raise ValueError("Estimator adapter is not implemented")
        from threadpoolctl import threadpool_limits
        with threadpool_limits(limits=1):
            self.model.fit(x, y)

    def _fit_neural(self, x, y, callback):
        import torch
        protocol = _neural_training_protocol(self.config, self.parameters)
        study = protocol["profile"] in {"SEASONAL_STUDY_V1", "LONG_TERM_STUDY_V1"}
        epochs, minimum, patience = protocol["maximum_epochs"], protocol["min_epochs"], protocol["patience"]
        batch = _bounded(self.parameters.get("batch_size"), 128, 8, 1024, "batch_size")
        self.hidden_size = _bounded(self.parameters.get("hidden_size"), 24, 4, 128, "hidden_size")
        requested = self.config.get("device", "cpu")
        if requested not in {"cpu", "cuda", "auto"}:
            raise ValueError("device must be cpu, cuda, or auto")
        if study and requested != "cpu":
            raise ValueError("Research study profiles are declared CPU-only training profiles")
        cuda = bool(torch.cuda.is_available())
        if requested == "cuda" and not cuda:
            raise ValueError("CUDA was requested but is not available")
        self.device = "cuda" if cuda and requested in {"cuda", "auto"} else "cpu"
        protocol.update(seed=self.seed, batch_size=batch, hidden_size=self.hidden_size,
                        lookback_steps=self.lookback_steps, observation_dimensions=self.observation_dimensions,
                        target_dimensions=self.n_targets, cpu_threads=1,
                        history_span_seconds=(self.lookback_steps - 1) * protocol["input_spacing_seconds"],
                        deterministic_algorithms=study, reproducibility_scope="SAME_RUNTIME_AND_DEVICE_ONLY")
        self.runtime.update(device=self.device, cuda_available=cuda, cuda_version=torch.version.cuda,
                            training_protocol=copy.deepcopy(protocol))
        self.fit_summary.update(training_protocol=copy.deepcopy(protocol), training_profile=protocol["profile"],
                                input_spacing_seconds=protocol["input_spacing_seconds"],
                                native_cadence_seconds=self.config.get("cadence_seconds"),
                                history_span_minutes=protocol["history_span_seconds"] / 60,
                                maximum_epochs=epochs, min_epochs=minimum, requested_epochs=epochs,
                                checkpoint_monitor="VALIDATION_ONLY", test_used_for_training=False)
        if self.model_id == "PatchTST":
            source = Path(__file__).parent / "vendor" / "patchtst" / "provenance.json"
            provenance = json.loads(source.read_text(encoding="utf-8"))
            self.runtime["upstream"] = {"repository": provenance["repository"], "commit": provenance["commit"],
                                        "license": provenance["license"], "revin_license": provenance["revin_license"],
                                        "provenance_sha256": hashlib.sha256(source.read_bytes()).hexdigest()}
            self.fit_summary["architecture"] = "ORIGINAL_AUTHOR_PATCHTST_SUPERVISED_CHANNEL_INDEPENDENT_PATCH_ATTENTION_REVIN"
            self.fit_summary["output_mapping"] = "ORIGINAL_H_OUTPUT_POSITIONS_TRAINED_AGAINST_DECLARED_HORIZON_MAJOR_TARGETS"
        validation_x, validation_y = self.config.get("x_validation"), self.config.get("y_validation")
        if (validation_x is None) != (validation_y is None):
            raise ValueError("Both validation feature and target arrays are required")
        if study and validation_x is None:
            raise ValueError("Research study profiles require frozen validation features and targets")
        vx = vy = None
        if validation_x is not None:
            vx = _matrix(validation_x, "validation features", profile=self.config.get("training_profile"))
            vy = _matrix(validation_y, "validation targets", profile=self.config.get("training_profile"))
            if vx.shape[1] != self.n_features or vy.shape != (len(vx), self.n_targets):
                raise ValueError("Validation feature/target shape differs from training")
            vx, vy = (vx - self.x_mean) / self.x_scale, (vy - self.y_mean) / self.y_scale
            self.fit_summary["validation_rows"] = len(vx)
        self.fit_summary["early_stopping"] = "VALIDATION_ONLY" if vx is not None else "DISABLED_NO_VALIDATION"
        with _TORCH_LOCK:
            previous_threads = torch.get_num_threads()
            previous_deterministic = torch.are_deterministic_algorithms_enabled()
            previous_warn_only = torch.is_deterministic_algorithms_warn_only_enabled()
            torch.set_num_threads(1)
            if study:
                torch.use_deterministic_algorithms(True)
            try:
                with torch.random.fork_rng(devices=[]):
                    torch.manual_seed(self.seed)
                    factory_parameters = _neural_factory_parameters(self.config, self.parameters)
                    self.model = _neural_model(self.model_id, self.observation_dimensions, self.n_targets, self.hidden_size,
                                               self.lookback_steps, factory_parameters, self.config).to(self.device)
                    architecture = getattr(self.model, "model_metadata", None)
                    if architecture is not None:
                        self.fit_summary["architecture_details"] = _json_safe(architecture)
                        self.runtime["architecture_provenance"] = _json_safe(architecture)
                    optimizer = torch.optim.Adam(self.model.parameters(), lr=protocol["learning_rate"],
                                                 weight_decay=protocol["weight_decay"])
                    scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(
                        optimizer, mode="min", factor=protocol["lr_factor"], patience=protocol["lr_patience"],
                        threshold=protocol["min_delta"], threshold_mode="abs", min_lr=protocol["min_learning_rate"]
                    ) if study else None
                    xx = torch.as_tensor(x.reshape(-1, self.lookback_steps, self.observation_dimensions), dtype=torch.float32, device=self.device)
                    yy = torch.as_tensor(y, dtype=torch.float32, device=self.device)
                    if vx is not None:
                        vxx = torch.as_tensor(vx.reshape(-1, self.lookback_steps, self.observation_dimensions), dtype=torch.float32, device=self.device)
                        vyy = torch.as_tensor(vy, dtype=torch.float32, device=self.device)
                    best_loss, significant_best, best_state, best_epoch, stale = float("inf"), float("inf"), None, None, 0
                    significant_epoch, checkpoint_epoch = None, None
                    reason = "MAX_EPOCHS"
                    started = time.perf_counter()
                    budget = protocol["max_training_seconds"]
                    expired = lambda: budget is not None and time.perf_counter() - started >= budget
                    for epoch in range(1, epochs + 1):
                        if expired():
                            reason = "BUDGET_STOP"
                            break
                        self.model.train()
                        loss_sum, processed = 0.0, 0
                        rate_used = float(optimizer.param_groups[0]["lr"])
                        for at in range(0, len(xx), batch):
                            if expired():
                                break
                            optimizer.zero_grad(set_to_none=True)
                            predicted = self.model(xx[at:at + batch])
                            loss = torch.nn.functional.mse_loss(predicted, yy[at:at + batch])
                            if not torch.isfinite(loss):
                                raise ValueError("Neural training loss is not finite")
                            loss.backward()
                            torch.nn.utils.clip_grad_norm_(self.model.parameters(), protocol["gradient_clip_norm"], error_if_nonfinite=True)
                            optimizer.step()
                            loss_sum += float(loss.detach().cpu()) * len(predicted)
                            processed += len(predicted)
                        if processed != len(xx):
                            self.fit_summary["discarded_partial_epoch"] = {"epoch": epoch, "train_rows": processed, "validation_rows": 0}
                            reason = "BUDGET_STOP"
                            break
                        self.model.eval()
                        validation_loss = None
                        if vx is not None:
                            validation_sum, validated = 0.0, 0
                            with torch.no_grad():
                                for at in range(0, len(vxx), batch):
                                    if expired():
                                        break
                                    prediction = self.model(vxx[at:at + batch])
                                    value = torch.nn.functional.mse_loss(prediction, vyy[at:at + batch])
                                    if not torch.isfinite(value):
                                        raise ValueError("Neural validation loss is not finite")
                                    validation_sum += float(value.cpu()) * len(prediction)
                                    validated += len(prediction)
                            if validated != len(vxx):
                                self.fit_summary["discarded_partial_epoch"] = {"epoch": epoch, "train_rows": processed, "validation_rows": validated}
                                reason = "BUDGET_STOP"
                                break
                            validation_loss = validation_sum / len(vxx)
                            # The saved checkpoint is the exact minimum; min_delta only governs patience/scheduling.
                            if validation_loss < best_loss:
                                best_loss, best_epoch, checkpoint_epoch = validation_loss, epoch, epoch
                                best_state = {k: v.detach().cpu().clone() if isinstance(v, torch.Tensor) else copy.deepcopy(v)
                                              for k, v in self.model.state_dict().items()}
                            if validation_loss < significant_best - protocol["min_delta"]:
                                significant_best, stale, significant_epoch = validation_loss, 0, epoch
                            else:
                                stale += 1
                            if scheduler is not None:
                                scheduler.step(validation_loss)
                        else:
                            # Legacy no-validation runs retain the last complete epoch, never a partial budget update.
                            checkpoint_epoch = epoch
                            best_state = {k: v.detach().cpu().clone() if isinstance(v, torch.Tensor) else copy.deepcopy(v)
                                          for k, v in self.model.state_dict().items()}
                        event = {"epoch": epoch, "train_loss": loss_sum / len(xx), "validation_loss": validation_loss,
                                 "loss_unit": "TRAIN_STANDARDIZED_MSE", "device": self.device,
                                 "learning_rate": rate_used, "next_learning_rate": float(optimizer.param_groups[0]["lr"]),
                                 "best_epoch": best_epoch, "best_validation_loss": best_loss if best_epoch is not None else None,
                                 "epochs_without_significant_improvement": stale, "min_epochs": minimum, "patience": patience}
                        self.fit_summary["history"].append(event)
                        self.fit_summary["actual_epochs"] = epoch
                        if callback:
                            callback({"stage": "EPOCH", "model_id": self.model_id, **event})
                        if expired():
                            reason = "BUDGET_STOP"
                            break
                        if vx is not None and epoch >= minimum and stale >= patience:
                            reason = "VALIDATION_PATIENCE"
                            break
                    if best_state is not None:
                        self.model.load_state_dict(best_state)
                    self.model.cpu().eval()
                    observed = vx is not None and self.fit_summary["actual_epochs"] >= minimum and stale >= patience
                    converged = reason == "VALIDATION_PATIENCE"
                    self.fit_summary.update(
                        stopping_reason=reason, stop_reason=reason, training_status="BUDGET_STOP" if reason == "BUDGET_STOP" else "COMPLETED",
                        protocol_completed=reason != "BUDGET_STOP", sufficient_training=converged, converged=converged,
                        validation_plateau_observed=observed, minimum_epochs_reached=self.fit_summary["actual_epochs"] >= minimum,
                        best_checkpoint_epoch=best_epoch, best_epoch=best_epoch,
                        best_validation_loss=best_loss if best_epoch is not None else None,
                        checkpoint_epoch=checkpoint_epoch, restored_best_checkpoint=best_state is not None,
                        checkpoint_basis="MINIMUM_COMPLETED_EPOCH_VALIDATION_MSE" if vx is not None else "LAST_COMPLETED_TRAINING_EPOCH_NO_VALIDATION",
                        epochs_without_significant_improvement=stale, last_significant_improvement_epoch=significant_epoch,
                        final_learning_rate=float(optimizer.param_groups[0]["lr"]), training_wall_seconds=time.perf_counter() - started,
                        convergence_basis="VALIDATION_PATIENCE_RULE_NOT_PROOF_OF_GLOBAL_OPTIMUM",
                        additional_training_may_help=not converged,
                    )
                    if callback:
                        callback({"stage": "TRAINING_STOP", "model_id": self.model_id,
                                  **{key: self.fit_summary[key] for key in ("stopping_reason", "actual_epochs", "best_epoch", "best_validation_loss", "converged", "sufficient_training")}})
                    if best_state is None:
                        raise ValueError("BUDGET_STOP_BEFORE_COMPLETED_EPOCH: no validated checkpoint is available")
            finally:
                if study:
                    torch.use_deterministic_algorithms(previous_deterministic, warn_only=previous_warn_only)
                torch.set_num_threads(previous_threads)

    def predict(self, x):
        if not self.fitted:
            raise ValueError("Adapter has not been fitted")
        x, _ = self.validate_inputs(x)
        if self.model_id == "SeasonalNaive" and self.config.get("seasonal_auxiliary") is True:
            return x.copy()
        cube = x.reshape(-1, self.lookback_steps, self.observation_dimensions)
        horizons = self.n_targets // self.target_observation_dimensions
        if self.model_id == "Persistence":
            result = np.tile(cube[:, -1, self.target_variable_indices], (1, horizons))
        elif self.model_id == "MovingAverage":
            result = np.tile(np.mean(cube[:, -self.window:, :], axis=1), (1, horizons))
        elif self.model_id == "SeasonalNaive":
            steps, _ = self._horizons()
            offsets = steps - np.ceil(steps / self.season).astype(int) * self.season
            result = cube[:, self.lookback_steps - 1 + offsets, :].reshape(len(x), -1)
        elif self.model_id == "Harmonic":
            result = np.einsum("hl,nld->nhd", self.harmonic_operator, cube).reshape(len(x), -1)
        elif self.model_id in _STATISTICAL:
            result = self.model.predict(x)
        elif self.model_id in _NEURAL:
            import torch
            xx = torch.as_tensor(self.prepare_features(x).reshape(cube.shape), dtype=torch.float32)
            self.model.eval()
            with torch.no_grad(), _TORCH_LOCK:
                result = np.concatenate([self.model(xx[at:at + 256]).cpu().numpy() for at in range(0, len(xx), 256)], axis=0).astype(np.float64) * self.y_scale + self.y_mean
        elif self.model_id in _DETECTORS:
            result = -np.asarray(self.model.decision_function(self.prepare_features(x)), dtype=np.float64).reshape(-1, 1)
        else:
            from threadpoolctl import threadpool_limits
            with threadpool_limits(limits=1):
                result = np.asarray(self.model.predict(self.prepare_features(x)), dtype=np.float64).reshape(len(x), -1)
            result = result * self.y_scale + self.y_mean
        if result.shape != (len(x), 1 if self.model_id in _DETECTORS else self.n_targets) or not np.isfinite(result).all():
            raise ValueError("Adapter returned an invalid prediction matrix")
        return result

    def evaluate(self, x, y):
        if self.model_id in _DETECTORS:
            raise ValueError("Unsupervised anomaly scores require separate verified binary labels and threshold evaluation")
        return regression_metrics(y, self.predict(x))

    def benchmark(self, x, repeats=5):
        repeats = _bounded(repeats, 5, 1, 50, "repeats")
        x, _ = self.validate_inputs(x)
        durations = []
        rss_before = None
        try:
            import psutil
            rss_before = psutil.Process().memory_info().rss
        except ImportError:
            pass
        self.predict(x[:1])
        for _ in range(repeats):
            start = time.perf_counter()
            self.predict(x)
            durations.append((time.perf_counter() - start) * 1000)
        return {"rows": len(x), "repeats": repeats, "p50_ms": float(np.median(durations)),
                "p95_ms": float(np.percentile(durations, 95)), "process_rss_before_bytes": rss_before,
                "inference_device": "cpu", "scope": "LOCAL_DEVELOPMENT_BATCH_INFERENCE"}

    def health_check(self):
        return {"status": "READY" if self.fitted else "UNFITTED", "model_id": self.model_id,
                "adapter_version": FORMAT, "runtime": self.runtime, "production_approved": False}

    def save_artifact(self, path):
        if not self.fitted:
            raise ValueError("Cannot save an unfitted adapter")
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        metadata = {"format": FORMAT, "model_id": self.model_id, "config": _json_safe(self.config),
                    "fit_summary": self.fit_summary, "runtime": self.runtime,
                    "n_features": self.n_features, "n_targets": self.n_targets,
                    "observation_dimensions": self.observation_dimensions, "lookback_steps": self.lookback_steps,
                    "window": getattr(self, "window", None), "season": getattr(self, "season", None),
                    "hidden_size": getattr(self, "hidden_size", None), "seed": self.seed,
                    "x_mean": self.x_mean.tolist(), "x_scale": self.x_scale.tolist(),
                    "y_mean": self.y_mean.tolist(), "y_scale": self.y_scale.tolist()}
        payload = io.BytesIO()
        with zipfile.ZipFile(payload, "w", compression=zipfile.ZIP_DEFLATED) as envelope:
            envelope.writestr("metadata.json", json.dumps(metadata, allow_nan=False, separators=(",", ":")))
            if self.model_id in _STATISTICAL:
                envelope.writestr("statistical.json", json.dumps(self.model.to_state(), allow_nan=False, separators=(",", ":")))
            elif self.model_id in _NEURAL:
                import torch
                state = io.BytesIO()
                torch.save(self.model.state_dict(), state)
                envelope.writestr("state.pt", state.getvalue())
            elif self.model is not None:
                import joblib
                state = io.BytesIO()
                joblib.dump(self.model, state, compress=0, protocol=5)
                envelope.writestr("estimator.joblib", state.getvalue())
            elif self.model_id == "Harmonic":
                state = io.BytesIO()
                np.save(state, self.harmonic_operator, allow_pickle=False)
                envelope.writestr("harmonic.npy", state.getvalue())
        binary = payload.getvalue()
        temporary = path.with_name(path.name + f".{os.getpid()}.{threading.get_ident()}.tmp")
        temporary.write_bytes(binary)
        os.replace(temporary, path)
        return {"path": str(path), "sha256": hashlib.sha256(binary).hexdigest(), "bytes": len(binary),
                "format": FORMAT, "files": [{"path": str(path), "sha256": hashlib.sha256(binary).hexdigest(), "bytes": len(binary)}]}

    @classmethod
    def load_artifact(cls, path, *, expected_sha256):
        path = Path(path)
        if not isinstance(expected_sha256, str) or len(expected_sha256) != 64:
            raise ValueError("A trusted server-manifest SHA-256 is required before deserialization")
        if path.stat().st_size > 256 * 1024 * 1024:
            raise ValueError("Artifact exceeds development size bound")
        binary = path.read_bytes()
        if hashlib.sha256(binary).hexdigest() != expected_sha256:
            raise ValueError("Artifact SHA-256 mismatch; model was not deserialized")
        with zipfile.ZipFile(io.BytesIO(binary)) as envelope:
            entries = envelope.infolist()
            if sum(e.file_size for e in entries) > 512 * 1024 * 1024 or len(entries) > 3:
                raise ValueError("Artifact envelope exceeds safe size or entry count")
            metadata = json.loads(envelope.read("metadata.json"))
            if metadata.get("format") != FORMAT:
                raise ValueError("Unsupported adapter artifact format")
            adapter = cls(metadata["model_id"], metadata["config"])
            for key in ("n_features", "n_targets", "observation_dimensions", "lookback_steps", "window", "season", "hidden_size", "seed"):
                setattr(adapter, key, metadata.get(key))
            for key in ("x_mean", "x_scale", "y_mean", "y_scale"):
                setattr(adapter, key, np.asarray(metadata[key], dtype=np.float64))
            adapter.runtime, adapter.fit_summary = metadata["runtime"], metadata["fit_summary"]
            if adapter.model_id in _STATISTICAL:
                from app.ml.statistical_forecasters import FixedCoefficientForecaster
                if adapter.runtime["libraries"].get("statsmodels") != _version("statsmodels"):
                    raise ValueError("Artifact runtime version mismatch for statsmodels")
                adapter.model = FixedCoefficientForecaster.from_state(json.loads(envelope.read("statistical.json")))
            elif adapter.model_id in _NEURAL:
                import torch
                adapter.model = _neural_model(adapter.model_id, adapter.observation_dimensions, adapter.n_targets, adapter.hidden_size,
                                              adapter.lookback_steps, adapter.parameters, adapter.config)
                adapter.model.load_state_dict(torch.load(io.BytesIO(envelope.read("state.pt")), map_location="cpu", weights_only=True))
                adapter.model.eval()
            elif "estimator.joblib" in envelope.namelist():
                import joblib
                package = "xgboost" if adapter.model_id == "XGBoost" else "lightgbm" if adapter.model_id == "LightGBM" else "scikit-learn"
                if adapter.runtime["libraries"].get(package) != _version(package):
                    raise ValueError(f"Artifact runtime version mismatch for {package}")
                adapter.model = joblib.load(io.BytesIO(envelope.read("estimator.joblib")))
            elif adapter.model_id == "Harmonic":
                adapter.harmonic_operator = np.load(io.BytesIO(envelope.read("harmonic.npy")), allow_pickle=False)
            adapter.fitted = True
            return adapter

    def deploy(self, path):
        """Materialize and reload a development artifact; does not alter production serving."""
        receipt = self.save_artifact(path)
        reloaded = self.load_artifact(path, expected_sha256=receipt["sha256"])
        return {**receipt, "health": reloaded.health_check(), "deployment_scope": "LOCAL_DEVELOPMENT_ARTIFACT", "production_approved": False}


def _neural_model(model_id, input_dimensions, output_dimensions, hidden_size, lookback_steps=None, parameters=None, config=None):
    import torch
    parameters = _neural_factory_parameters(config or {}, parameters or {})

    if model_id == "TFT":
        from app.ml.tft_forecaster import build_tft
        return build_tft(input_dimensions, output_dimensions, hidden_size, lookback_steps, parameters, config)
    if model_id == "iTransformer":
        from app.ml.itransformer_forecaster import build_itransformer
        return build_itransformer(input_dimensions=input_dimensions, output_dimensions=output_dimensions,
            lookback_steps=lookback_steps, hidden_size=hidden_size, parameters=parameters,
            horizons_minutes=(config or {}).get("horizons_minutes"), cadence_seconds=(config or {}).get("cadence_seconds"),
            training_profile=(config or {}).get("training_profile"), target_variable_indices=(config or {}).get("target_variable_indices"))

    if model_id == "PatchTST":
        from types import SimpleNamespace
        from app.ml.vendor.patchtst.PatchTST import Model
        p = parameters or {}
        long_term = (config or {}).get("training_profile") == "LONG_TERM_STUDY_V1"
        selected_indices = ((config or {}).get("target_variable_indices", [0])
                            if long_term else list(range(input_dimensions)))
        selected_horizons = output_dimensions // len(selected_indices)
        patch = _bounded(p.get("patch_len"), min(8, lookback_steps), 2, lookback_steps, "patch_len")
        stride = _bounded(p.get("stride"), max(1, patch // 2), 1, patch, "stride")
        heads = _bounded(p.get("n_heads"), 4, 1, 8, "n_heads")
        if hidden_size % heads:
            raise ValueError("PatchTST hidden_size must be divisible by n_heads")
        config = SimpleNamespace(enc_in=input_dimensions, seq_len=lookback_steps, pred_len=selected_horizons,
            e_layers=_bounded(p.get("n_layers"), 1, 1, 4, "n_layers"), n_heads=heads, d_model=hidden_size, d_ff=hidden_size * 2,
            dropout=0.0, fc_dropout=0.0, head_dropout=0.0, individual=False, patch_len=patch, stride=stride, padding_patch="end",
            revin=True, affine=True, subtract_last=False, decomposition=False, kernel_size=25)

        class OriginalPatchTSTWrapper(torch.nn.Module):
            def __init__(self):
                super().__init__()
                self.core = Model(config, norm="LayerNorm")
                self.model_metadata = {
                    "architecture": "ORIGINAL_AUTHOR_PATCHTST_CHANNEL_INDEPENDENT",
                    "output_mapping": "ORIGINAL_H_BY_INPUT_VARIABLE_OUTPUT_SELECT_DECLARED_TARGET_VARIABLES",
                    "target_variable_indices": list(selected_indices),
                    "input_variable_count": input_dimensions,
                    "cross_variable_mixing": False,
                    "multivariate_covariates_used": False,
                    "effective_input_variable_indices": list(selected_indices),
                    "effective_features": ["TIDE"] if long_term else ["INPUT_VARIABLE_" + str(i) for i in selected_indices],
                    "comparison_role": "ORIGINAL_CHANNEL_INDEPENDENT_BASELINE" if long_term else "CHANNEL_INDEPENDENT_FORECASTS",
                    "limitation": "OTHER_VARIABLE_TOKENS_CANNOT_AFFECT_SELECTED_TIDE_FORECAST",
                }

            def forward(self, x):
                return self.core(x)[:, :, selected_indices].reshape(x.shape[0], -1)

        return OriginalPatchTSTWrapper()

    class SequenceModel(torch.nn.Module):
        def __init__(self):
            super().__init__()
            if model_id in {"LSTM", "GRU"}:
                recurrent = torch.nn.LSTM if model_id == "LSTM" else torch.nn.GRU
                self.encoder = recurrent(input_dimensions, hidden_size, batch_first=True)
            elif model_id == "CNNLSTM":
                self.convolution = torch.nn.Conv1d(input_dimensions, hidden_size, kernel_size=3, padding=2)
                self.encoder = torch.nn.LSTM(hidden_size, hidden_size, batch_first=True)
            else:
                self.first = torch.nn.Conv1d(input_dimensions, hidden_size, kernel_size=3, dilation=1, padding=2)
                self.second = torch.nn.Conv1d(hidden_size, hidden_size, kernel_size=3, dilation=2, padding=4)
            self.head = torch.nn.Linear(hidden_size, output_dimensions)

        def forward(self, x):
            if model_id in {"LSTM", "GRU"}:
                encoded, _ = self.encoder(x)
                final = encoded[:, -1, :]
            elif model_id == "CNNLSTM":
                convolution = torch.relu(self.convolution(x.transpose(1, 2)))[:, :, :-2]
                encoded, _ = self.encoder(convolution.transpose(1, 2))
                final = encoded[:, -1, :]
            else:
                encoded = torch.relu(self.first(x.transpose(1, 2)))[:, :, :-2]
                encoded = torch.relu(self.second(encoded))[:, :, :-4]
                final = encoded[:, :, -1]
            return self.head(final)

    return SequenceModel()


def fit_model(model_id, x_train, y_train, config, progress_callback=None):
    return PredictionAdapter(model_id, config).fit(x_train, y_train, progress_callback)


def predict_model(fitted, x):
    return fitted.predict(x)


def save_model(fitted, path):
    return fitted.save_artifact(path)


def load_model(path, *, expected_sha256):
    return PredictionAdapter.load_artifact(path, expected_sha256=expected_sha256)


def fit_anomaly_model(model_id, x_train, config=None, progress_callback=None):
    """Fit a genuine unsupervised detector without fabricated forecast target labels."""
    if model_id not in _DETECTORS:
        raise ValueError("An anomaly score adapter is required")
    return PredictionAdapter(model_id, config).fit(x_train, None, progress_callback)


def score_anomalies(fitted, x):
    if fitted.model_id not in _DETECTORS:
        raise ValueError("Forecasting output cannot be presented as an anomaly score")
    return fitted.predict(x)
