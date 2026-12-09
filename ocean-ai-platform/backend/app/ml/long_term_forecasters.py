"""Frozen long-horizon engineering candidates; fitting never receives TEST arrays.

The harmonic reference fits amplitudes/phases to TRAIN native clocks only. It is
not a physical astronomical tide prediction: nodal corrections, approved clock,
datum and physical sensor continuity are not available. NOAA constituent speeds
are fixed frequency references, not imported station amplitudes or forecasts.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from collections import OrderedDict
import copy
import hashlib
import json
import math
import re
import time
import threading

import numpy as np

from app.ml.prediction_adapters import PredictionAdapter, regression_metrics

PROFILE = "LONG_TERM_STUDY_V1"
HORIZONS = (10080, 20160, 43200)
NEURAL = {"LSTM", "GRU", "TCN", "PatchTST", "iTransformer"}
BASELINES = {"Persistence", "SeasonalNaive", "Harmonic"}
FAMILIES = ("Persistence", "SeasonalNaive", "Harmonic", "Ridge", "HistGradientBoosting",
            "XGBoost", "LightGBM", "LSTM", "GRU", "TCN", "PatchTST", "iTransformer")
TRAINING_OPTIONS = dict(min_epochs=15, patience=10, learning_rate=.001, lr_patience=4,
    lr_factor=.5, min_learning_rate=1e-5, min_delta=1e-7, weight_decay=0., gradient_clip_norm=1.)
# Fixed before any fit; only speeds are reused. All station coefficients are ours.
HARMONIC_SPEEDS = {"M2": 28.984104, "S2": 30., "N2": 28.43973, "K1": 15.041069,
                   "O1": 13.943035, "P1": 14.958931, "K2": 30.082138, "M4": 57.96821,
                   "SA": .0410686, "SSA": .0821373}
HARMONIC_SOURCE = "https://api.tidesandcurrents.noaa.gov/mdapi/prod/webapi/stations/8721604/harcon.json?units=metric"
_HARMONIC_CACHE = OrderedDict()
_HARMONIC_LOCK = threading.RLock()


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def candidate_specs(*, seeds=(20261209,)):
    """One seed per family in primary matrix; explicit extra seeds are robustness fits."""
    if (not isinstance(seeds, (list, tuple)) or not seeds or len(set(seeds)) != len(seeds)
            or any(type(s) is not int or not 0 <= s < 2**31 for s in seeds)):
        raise ValueError("seeds must be distinct explicit bounded integers")
    result = []
    for family in FAMILIES:
        variants = [(.1, seeds[0]), (1., seeds[0]), (10., seeds[0])] if family == "Ridge" else [(None, s) for s in seeds] if family in NEURAL else [(None, seeds[0])]
        for alpha, seed in variants:
            parameters = {"alpha": alpha} if alpha is not None else {}
            if family in NEURAL:
                parameters.update(hidden_size=32, batch_size=128)
            if family in {"PatchTST", "iTransformer"}:
                parameters.update(n_heads=4, n_layers=1)
            if family == "PatchTST":
                parameters.update(patch_len=2, stride=1)
            candidate_id = (family + ("-a" + format(alpha, "g") if alpha is not None else "")
                            + ("-s" + str(seed) if family in NEURAL else ""))
            result.append(dict(candidate_id=candidate_id, model_id=candidate_id, family=family,
                method=family, seed=seed, parameters=parameters,
                role="BASELINE" if family in BASELINES else "NEURAL" if family in NEURAL else "TRAINED",
                supported_modes=["DIRECT"] if family in BASELINES else ["DIRECT", "HARMONIC_RESIDUAL"]))
    return result


def native_seconds(values):
    """Native wall-clock arithmetic only: explicitly reject offsets/UTC assertions."""
    a = np.asarray(values)
    if a.dtype.kind == "M":
        result = a.astype("datetime64[s]")
    else:
        flat = []
        for item in a.flat:
            literal = str(item)
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?", literal):
                raise ValueError("Native clock must be an explicit naive second/minute literal")
            datetime.fromisoformat(literal)
            flat.append(literal)
        result = np.asarray(flat, dtype="datetime64[s]").reshape(a.shape)
    if np.isnat(result).any():
        raise ValueError("Native clock cannot be NaT")
    return result.astype(np.int64)


def _finite_matrix(values, name):
    a = np.asarray(values)
    if a.ndim != 2 or not all(a.shape) or a.size > 150_000_000 or a.shape[0] > 200_000:
        raise ValueError(name + " exceeds long-term resource bounds before numeric allocation")
    a = np.asarray(a, dtype=np.float64)
    if any(not np.isfinite(a[at:at+512]).all() for at in range(0,len(a),512)):
        raise ValueError(name + " must be a bounded finite matrix; no imputation")
    return a


def _stations(values, size, default="LOCAL"):
    result = np.asarray([default] * size if values is None else values, dtype=str)
    if result.shape != (size,) or any(not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", s) for s in result):
        raise ValueError("station_ids must identify every row with a stable nonempty source code")
    return result


class GlobalClockHarmonic:
    """Station-stratified OLS over fixed native-clock frequencies, TRAIN only."""

    def __init__(self):
        self.coefficients = {}
        self.fit_summary = {}

    @staticmethod
    def design(seconds):
        # A fixed epoch permits identical forecast phases after reload. Native
        # seconds are numerical coordinates; no conversion to UTC is performed.
        hours = np.asarray(seconds, dtype=np.float64).reshape(-1) / 3600.
        angles = np.remainder(hours[:, None] * np.asarray(list(HARMONIC_SPEEDS.values()))[None, :], 360.) * np.pi / 180.
        return np.column_stack([np.ones(len(hours)), np.sin(angles), np.cos(angles)])

    def fit(self, times, values, station_ids=None):
        clocks = native_seconds(times).reshape(-1)
        y = np.asarray(values, dtype=np.float64).reshape(-1)
        stations = _stations(station_ids, len(clocks))
        if y.shape != clocks.shape or not np.isfinite(y).all() or len(y) < 60:
            raise ValueError("Harmonic TRAIN source must contain aligned finite actual values")
        for station in sorted(set(stations)):
            keep = stations == station
            t, v = clocks[keep], y[keep]
            order = np.argsort(t, kind="stable"); t, v = t[order], v[order]
            duplicate = np.diff(t) == 0
            if np.any(v[1:][duplicate] != v[:-1][duplicate]):
                raise ValueError("Conflicting TRAIN target values at one native station clock")
            unique = np.r_[True, np.diff(t) != 0]; t, v = t[unique], v[unique]
            design = self.design(t)
            if len(t) < 60 or np.linalg.matrix_rank(design) < design.shape[1]:
                raise ValueError("Harmonic TRAIN frequency system is underdetermined")
            coef, _, _, _ = np.linalg.lstsq(design, v, rcond=None)
            self.coefficients[station] = coef.tolist()
        self.fit_summary = dict(architecture="TRAIN_FITTED_GLOBAL_NATIVE_CLOCK_FOURIER_OLS",
            station_coefficient_policy="SEPARATE_TRAIN_COEFFICIENTS_PER_STATION_NO_UNSEEN_STATION_CLAIM",
            train_observations=int(len(y)), train_stations=sorted(self.coefficients),
            constituent_speeds_degrees_per_native_hour=HARMONIC_SPEEDS,
            frequency_reference=HARMONIC_SOURCE, imported_station_amplitudes=False,
            phase_reference="FIXED_NATIVE_NUMERIC_EPOCH_NOT_GMT_ASTRONOMICAL_ARGUMENT",
            physical_astronomical_prediction=False, nodal_corrections_used=False,
            approved_timezone=False, approved_datum=False, test_used_for_training=False)
        return self

    def predict(self, times, station_ids=None):
        clocks = native_seconds(times)
        if clocks.ndim not in {1, 2}:
            raise ValueError("Harmonic forecast clocks must be a vector or horizon matrix")
        stations = _stations(station_ids, len(clocks))
        result = np.empty(clocks.shape, dtype=np.float64)
        for station in sorted(set(stations)):
            if station not in self.coefficients:
                raise ValueError("Harmonic has no TRAIN coefficients for station " + station)
            mask = stations == station
            result[mask] = (self.design(clocks[mask]) @ np.asarray(self.coefficients[station])).reshape(clocks[mask].shape)
        return result

    def state(self):
        return dict(coefficients=self.coefficients, fit_summary=self.fit_summary)

    @classmethod
    def restore(cls, state):
        model = cls();model.coefficients = state["coefficients"];model.fit_summary = state["fit_summary"]
        width = 1 + 2 * len(HARMONIC_SPEEDS)
        if (not model.coefficients or any(np.asarray(c).shape != (width,) or not np.isfinite(c).all()
                for c in model.coefficients.values())):
            raise ValueError("Invalid harmonic coefficient state")
        return model


def _cached_harmonic(times, values, stations):
    """Reuse only an identical TRAIN source; retain coefficients, never raw rows."""
    clocks = native_seconds(times).reshape(-1)
    observed = np.asarray(values, dtype=np.float64).reshape(-1)
    codes = _stations(stations, len(clocks))
    checksum = hashlib.sha256()
    for array in (clocks, observed, codes):
        checksum.update(str(array.dtype).encode()); checksum.update(str(array.shape).encode())
        checksum.update(np.ascontiguousarray(array).tobytes())
    key = checksum.hexdigest()
    with _HARMONIC_LOCK:
        if key in _HARMONIC_CACHE:
            state = _HARMONIC_CACHE.pop(key); _HARMONIC_CACHE[key] = state
            return GlobalClockHarmonic.restore(copy.deepcopy(state))
        model = GlobalClockHarmonic().fit(times, values, stations)
        model.fit_summary["train_source_numeric_sha256"] = key
        _HARMONIC_CACHE[key] = copy.deepcopy(model.state())
        while len(_HARMONIC_CACHE) > 8:
            _HARMONIC_CACHE.popitem(last=False)
        return model


def _shape_and_clocks(x, y, config, prefix):
    dimensions = config["observation_dimensions"]; lookback = config["lookback_steps"]
    xx = np.asarray(x)
    if xx.ndim == 3:
        if xx.shape[1:] != (lookback, dimensions):
            raise ValueError("Historical cube differs from declared lookback/features")
        xx = xx.reshape(len(xx), -1)
    xx = _finite_matrix(xx, prefix + " lag features"); yy = _finite_matrix(y, prefix + " tide targets")
    if xx.shape[1] != dimensions * lookback or yy.shape != (len(xx), len(HORIZONS)):
        raise ValueError("Long-term source/target shape does not match frozen layout")
    origin = native_seconds(config[prefix + "_origin_times"])
    target = native_seconds(config[prefix + "_target_times"])
    if origin.shape != (len(xx),) or target.shape != yy.shape:
        raise ValueError("Every lag row needs exact native issue and target clocks")
    if not np.all(target - origin[:, None] == np.asarray(HORIZONS)[None, :] * 60):
        raise ValueError("Long-term exact target clocks differ from declared 7/14/30 day horizons")
    station = _stations(config.get(prefix + "_station_ids"), len(xx), config.get("station", "LOCAL"))
    return xx, yy, origin, target, station


def _protocol(config):
    if config.get("training_profile", PROFILE) != PROFILE or tuple(config.get("horizons_minutes", ())) != HORIZONS:
        raise ValueError("Long-term profile must explicitly freeze the 7/14/30 day targets")
    if set(config) & {"x_test", "y_test", "test_predictions", "test_metrics", "test_target_times",
                      "test_features", "test_targets", "test_origin_times", "test_loss"}:
        raise ValueError("TEST arrays/metrics must never enter candidate fitting")
    split = config.get("split_boundaries", {})
    start = datetime.fromisoformat(split["start"])
    train_end = datetime.fromisoformat(split["train_end"])
    val_end = datetime.fromisoformat(split["validation_end"])
    if any(t.tzinfo is not None for t in (start, train_end, val_end)):
        raise ValueError("Long-term split clocks must preserve native clock basis")
    anniversary = start.replace(year=start.year + 10)
    if train_end < anniversary or not start < train_end < val_end:
        raise ValueError("Actual source TRAIN calendar period must cover at least ten years")
    if config.get("cadence_seconds") != 3600 or config.get("input_spacing_seconds", 3600) != 3600:
        raise ValueError("This protocol requires the declared source hourly aggregation")
    if config.get("lookback_steps") not in {6, 12, 24, 48, 72, 168}:
        raise ValueError("Lookback must be one of the six predeclared hourly windows")
    return start, train_end, val_end


def _residual_inputs(x, origin, stations, harmonic, config):
    cube = x.reshape(len(x), config["lookback_steps"], config["observation_dimensions"]).copy()
    seconds = origin[:, None] - np.arange(config["lookback_steps"] - 1, -1, -1)[None, :] * 3600
    tide_index = config.get("target_variable_indices", [0])[0]
    cube[:, :, tide_index] -= harmonic.predict(seconds.astype("datetime64[s]"), stations)
    return cube.reshape(len(x), -1)


def fit_candidate(spec, x_train, y_train, x_val, y_val, config, outdir, callback=None):
    """Fit one frozen candidate and export validation predictions, without TEST access."""
    started = time.perf_counter();config = dict(config); start, train_end, val_end = _protocol(config)
    family = spec.get("family"); mode = config.get("forecast_mode", "DIRECT")
    if family not in FAMILIES or mode not in spec.get("supported_modes", []):
        raise ValueError("Candidate family/mode is outside its frozen specification")
    canonical = {s["candidate_id"]: s for s in candidate_specs(seeds=(spec["seed"],))}
    if canonical.get(spec.get("candidate_id")) != spec:
        raise ValueError("Candidate settings differ from its predeclared specification")
    candidate = spec["candidate_id"]
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,120}", candidate):
        raise ValueError("Candidate artifact name is invalid")
    folder = Path(outdir)
    if (folder / (candidate + ".json")).exists() or (folder / (candidate + ".adapter")).exists():
        raise ValueError("Refusing to overwrite an existing candidate artifact")
    tx, ty, to, tt, ts = _shape_and_clocks(x_train, y_train, config, "train")
    vx, vy, vo, vt, vs = _shape_and_clocks(x_val, y_val, config, "validation")
    begin, boundary, vend = native_seconds([start.isoformat(), train_end.isoformat(), val_end.isoformat()])
    if np.any(tt < begin) or np.any(tt >= boundary) or np.any(vt < boundary) or np.any(vt >= vend):
        raise ValueError("Training/validation targets cross frozen split boundaries")
    if np.any(to - (config["lookback_steps"] - 1) * 3600 < begin) or np.any(vo < boundary):
        raise ValueError("TRAIN history or validation origin precedes its frozen causal release boundary")
    harmonic = None
    if family == "Harmonic" or mode == "HARMONIC_RESIDUAL":
        times = config.get("harmonic_train_times", config["train_target_times"])
        values = config.get("harmonic_train_values", ty.reshape(-1))
        stations = config.get("harmonic_train_station_ids")
        if stations is None:
            stations = (np.repeat(ts, len(HORIZONS)) if np.asarray(times).size == ty.size
                        else np.repeat(ts[0], np.asarray(times).size) if len(set(ts)) == 1 else None)
            if stations is None:
                raise ValueError("Pooled harmonic TRAIN source needs one station code per source value")
        seconds = native_seconds(times).reshape(-1)
        if np.any(seconds < begin) or np.any(seconds >= boundary):
            raise ValueError("Harmonic source includes a clock outside actual TRAIN")
        harmonic = _cached_harmonic(np.asarray(times).reshape(-1), values, stations)
    fit_y, fit_x, val_x, val_y = ty, tx, vx, vy
    if mode == "HARMONIC_RESIDUAL":
        fit_y = ty - harmonic.predict(tt.astype("datetime64[s]"), ts)
        val_y = vy - harmonic.predict(vt.astype("datetime64[s]"), vs)
        fit_x = _residual_inputs(tx, to, ts, harmonic, config)
        val_x = _residual_inputs(vx, vo, vs, harmonic, config)
    adapter = None
    if family == "Harmonic":
        prediction = harmonic.predict(vt.astype("datetime64[s]"), vs)
        summary = harmonic.fit_summary
    elif family == "SeasonalNaive":
        prediction = _finite_matrix(config["validation_seasonal_baseline"], "causal validation seasonal baseline")
        if prediction.shape != vy.shape:
            raise ValueError("Seasonal baseline must share the exact common target mask")
        summary = dict(architecture="EXACT_SOURCE_CAUSAL_SEASONAL_NAIVE", source_values_at_or_before_origin_required=True,
                       test_used_for_training=False)
    else:
        parameters = dict(spec["parameters"])
        adapter_config = dict(training_profile=PROFILE, device="cpu", seed=spec["seed"], parameters=parameters,
            observation_dimensions=config["observation_dimensions"], lookback_steps=config["lookback_steps"],
            target_variable_indices=config.get("target_variable_indices", [0]), target_dimensions=len(HORIZONS),
            cadence_seconds=3600, input_spacing_seconds=3600, horizons_minutes=list(HORIZONS),
            epochs=config.get("epochs", 300), training_options=dict(config.get("training_options", TRAINING_OPTIONS)))
        if family in NEURAL:
            adapter_config.update(x_validation=val_x, y_validation=val_y)
        adapter = PredictionAdapter(family, adapter_config).fit(fit_x, fit_y, progress_callback=callback)
        prediction = adapter.predict(val_x)
        if mode == "HARMONIC_RESIDUAL":
            prediction += harmonic.predict(vt.astype("datetime64[s]"), vs)
        summary = adapter.fit_summary
    summary = copy.deepcopy(summary)
    summary.update(input_variable_count=config["observation_dimensions"],
        target_variable_indices=list(config.get("target_variable_indices", [0])),
        output_variable_count=1,output_horizons_minutes=list(HORIZONS),
        known_future_observations_used=False,forecast_mode=mode,
        clock_basis="NATIVE_HOUR_AGGREGATION_END_LABEL",
        unit_approved=False,physical_sensor_continuity_approved=False)
    if adapter is not None:
        adapter.fit_summary = summary
    if family == "PatchTST":
        summary.update(cross_variable_mixing=False,effective_features=["TIDE"],
            multivariate_covariates_used=False,
            comparison_role="ORIGINAL_CHANNEL_INDEPENDENT_BASELINE")
    prediction = _finite_matrix(prediction, "validation predictions")
    if prediction.shape != vy.shape:
        raise ValueError("Validation prediction axes differ from the fixed tide target matrix")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (candidate + ".json")
    if path.exists() or (folder / (candidate + ".adapter")).exists():
        raise ValueError("Refusing to overwrite an existing candidate artifact")
    receipt = adapter.save_artifact(folder / (candidate + ".adapter")) if adapter is not None else None
    manifest = dict(schema_version="long-term-candidate-1", spec=spec, forecast_mode=mode,
        config={k:config[k] for k in ("training_profile", "observation_dimensions", "lookback_steps", "target_variable_indices", "split_boundaries", "station", "source_snapshot_sha256") if k in config},
        horizons_minutes=list(HORIZONS), input_spacing_seconds=3600,
        adapter=None if receipt is None else dict(file=Path(receipt["path"]).name, sha256=receipt["sha256"]),
        harmonic=None if harmonic is None else harmonic.state(), training_summary=summary,
        validation=regression_metrics(vy, prediction), elapsed_seconds=time.perf_counter()-started,
        source=config.get("source", "ACTUAL"), development_only=True, production_eligible=False, operational_writes=0,
        test_used_for_training=False, physical_astronomical_prediction=False)
    binary = json.dumps(manifest, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    if path.exists():
        raise ValueError("Refusing to overwrite an existing frozen candidate artifact")
    path.write_bytes(binary)
    artifact = dict(path=str(path), sha256=hashlib.sha256(binary).hexdigest(), candidate_id=candidate)
    return dict(candidate_id=candidate, family=family, seed=spec["seed"], artifact=artifact,
        training_summary=summary, validation=manifest["validation"], validation_predictions=prediction,
        elapsed_seconds=manifest["elapsed_seconds"], test_used_for_training=False)


def predict_candidate(artifact, x, origin_time, target_time, *, station_ids=None, seasonal_baseline=None):
    """Read a verified candidate artifact; never refit after seeing evaluation targets."""
    path = Path(artifact["path"]); binary = path.read_bytes()
    if hashlib.sha256(binary).hexdigest() != artifact["sha256"]:
        raise ValueError("Long-term candidate manifest digest mismatch")
    manifest = json.loads(binary)
    if manifest.get("schema_version") != "long-term-candidate-1":
        raise ValueError("Unknown long-term candidate format")
    config = manifest["config"];xx = np.asarray(x)
    if xx.ndim == 3:
        xx = xx.reshape(len(xx), -1)
    xx = _finite_matrix(xx, "prediction past lags")
    if xx.shape[1] != config["lookback_steps"] * config["observation_dimensions"]:
        raise ValueError("Prediction past feature width differs from fitted candidate")
    target = native_seconds(target_time); origin = native_seconds(origin_time)
    if origin.shape != (len(xx),) or target.shape != (len(xx), len(HORIZONS)):
        raise ValueError("Prediction target clocks do not align with input rows")
    if not np.all(target-origin[:,None]==np.asarray(HORIZONS)[None,:]*60):
        raise ValueError("Prediction horizons differ from frozen long-term artifact")
    stations = _stations(station_ids,len(xx),config.get("station","LOCAL"))
    harmonic = GlobalClockHarmonic.restore(manifest["harmonic"]) if manifest["harmonic"] else None
    family = manifest["spec"]["family"]
    if family == "Harmonic":
        return harmonic.predict(target.astype("datetime64[s]"), stations)
    if family == "SeasonalNaive":
        result = _finite_matrix(seasonal_baseline, "exact causal seasonal source baseline")
        if result.shape != target.shape:
            raise ValueError("Seasonal baseline differs from common forecast mask")
        return result
    descriptor = manifest["adapter"]
    model = PredictionAdapter.load_artifact(path.parent / descriptor["file"],expected_sha256=descriptor["sha256"])
    if manifest["forecast_mode"] == "HARMONIC_RESIDUAL":
        xx = _residual_inputs(xx,origin,stations,harmonic,config)
    prediction = model.predict(xx)
    if manifest["forecast_mode"] == "HARMONIC_RESIDUAL":
        prediction += harmonic.predict(target.astype("datetime64[s]"),stations)
    return prediction
