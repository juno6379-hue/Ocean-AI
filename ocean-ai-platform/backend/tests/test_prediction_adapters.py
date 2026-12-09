"""Synthetic contract tests, separate from the actual-source comparison receipts."""
import hashlib
import json
import subprocess
import sys

import numpy as np
import pytest

from app.ml.prediction_adapters import (
    PredictionAdapter, available_models, fit_model, predict_model, save_model, load_model,
    fit_anomaly_model, score_anomalies,
)


def examples():
    # Explicit synthetic clock sequence: three horizons and two observation channels.
    t = np.arange(180, dtype=float)
    series = np.column_stack([np.sin(t / 8), np.cos(t / 9) + t / 400])
    origins = range(11, 164)
    x = np.array([series[i - 11:i + 1].reshape(-1) for i in origins])
    y = np.array([series[[i + 1, i + 3, i + 6]].reshape(-1) for i in origins])
    config = {"observation_dimensions": 2, "target_dimensions": 6, "lookback_steps": 12,
              "horizons_minutes": [1, 3, 6], "cadence_seconds": 60, "seed": 42, "epochs": 2,
              "parameters": {"n_estimators": 8, "max_iter": 8, "hidden_size": 8,
                             "batch_size": 32, "seasonal_period_steps": 10},
              "x_validation": x[90:115], "y_validation": y[90:115]}
    return x[:90], y[:90], x[115:], y[115:], config


@pytest.mark.parametrize("model_id", ["Persistence", "SeasonalNaive", "MovingAverage", "Harmonic", "Ridge",
                                      "RandomForest", "HistGradientBoosting", "XGBoost", "LightGBM", "LSTM", "GRU", "TCN", "PatchTST", "CNNLSTM"])
def test_real_adapter_fits_multihorizon_and_reloads(model_id, tmp_path):
    entry = next(m for m in available_models() if m["id"] == model_id)
    if entry["status"] != "AVAILABLE":
        pytest.skip(entry["reason"])
    x, y, test_x, test_y, config = examples()
    events = []
    fitted = fit_model(model_id, x, y, config, events.append)
    predicted = predict_model(fitted, test_x)
    assert predicted.shape == test_y.shape
    assert np.isfinite(predicted).all()
    np.testing.assert_array_equal(fitted.x_mean, x.mean(axis=0))
    assert fitted.fit_summary["preprocessing_fit"] == "TRAIN_ONLY"
    assert fitted.evaluate(test_x, test_y)["rows"] == len(test_x)
    path = tmp_path / f"{model_id}.artifact"
    receipt = save_model(fitted, path)
    assert receipt["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert receipt["bytes"] == path.stat().st_size
    assert len(receipt["files"]) == 1
    loaded = load_model(path, expected_sha256=receipt["sha256"])
    np.testing.assert_allclose(loaded.predict(test_x), predicted, rtol=1e-6, atol=1e-6)
    assert loaded.health_check()["production_approved"] is False
    assert fitted.benchmark(test_x[:2], repeats=2)["p95_ms"] >= 0
    if model_id in {"LSTM", "GRU", "TCN", "PatchTST", "CNNLSTM"}:
        assert len([e for e in events if e["stage"] == "EPOCH"]) == fitted.fit_summary["actual_epochs"] == 2
        assert all(e["validation_loss"] is not None for e in fitted.fit_summary["history"])
        assert fitted.runtime["device"] == "cpu"
        assert fitted.fit_summary["early_stopping"] == "VALIDATION_ONLY"


def test_persistence_uses_last_observation_for_each_horizon():
    x, y, tx, _, config = examples()
    model = fit_model("Persistence", x, y, config)
    np.testing.assert_array_equal(model.predict(tx), np.tile(tx[:, -2:], (1, 3)))


def test_auxiliary_seasonal_lookup_preserves_exact_horizon_values_after_reload(tmp_path):
    x, y, _, _, config = examples()
    config.update(seasonal_auxiliary=True)
    # The engine supplies verified target-minus-season inputs, not target observations.
    auxiliary = np.tile(np.array([[2., 3., 5., 7., 11., 13.]]), (len(x), 1))
    model = fit_model("SeasonalNaive", auxiliary, y, config)
    np.testing.assert_array_equal(model.predict(auxiliary[:2]), auxiliary[:2])
    path = tmp_path / "season.artifact"
    receipt = save_model(model, path)
    np.testing.assert_array_equal(load_model(path, expected_sha256=receipt["sha256"]).predict(auxiliary[:2]), auxiliary[:2])


def test_seasonal_native_phase_and_harmonic_are_causal():
    config = {"lookback_steps": 60, "observation_dimensions": 1, "target_dimensions": 2,
              "horizons_minutes": [1, 3], "cadence_seconds": 60,
              "parameters": {"seasonal_period_steps": 12, "period_hours": [0.2]}}
    past = np.arange(-59, 1)
    x = np.array([np.sin((past + phase) * 2 * np.pi / 12) for phase in range(8)])
    y = np.array([[np.sin((phase + h) * 2 * np.pi / 12) for h in [1, 3]] for phase in range(8)])
    for model_id in ["SeasonalNaive", "Harmonic"]:
        model = fit_model(model_id, x, y, config)
        np.testing.assert_allclose(model.predict(x), y, atol=1e-8)


def test_trusted_hash_required_and_checked_before_joblib_load(tmp_path, monkeypatch):
    import joblib
    x, y, _, _, config = examples()
    model = fit_model("Ridge", x, y, config)
    path = tmp_path / "ridge.artifact"
    receipt = save_model(model, path)
    def never_load(*_args, **_kwargs):
        pytest.fail("Deserialization must not run before the SHA check")
    monkeypatch.setattr(joblib, "load", never_load)
    with pytest.raises(ValueError, match="trusted server-manifest"):
        load_model(path, expected_sha256=None)
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        load_model(path, expected_sha256="0" * 64)
    path.write_bytes(path.read_bytes() + b"tamper")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        load_model(path, expected_sha256=receipt["sha256"])


def test_scaling_never_uses_validation_or_heldout_values():
    x, y, tx, _, config = examples()
    config.update(x_validation=np.full((3, x.shape[1]), 1e10), y_validation=np.full((3, y.shape[1]), -1e10))
    fitted = fit_model("Ridge", x, y, config)
    np.testing.assert_allclose(fitted.x_mean, x.mean(axis=0), rtol=0, atol=0)
    np.testing.assert_allclose(fitted.y_mean, y.mean(axis=0), rtol=0, atol=0)
    baseline = fitted.predict(tx)
    other = fit_model("Ridge", x, y, {**config, "x_validation": tx, "y_validation": np.zeros((len(tx), 6))})
    np.testing.assert_array_equal(other.predict(tx), baseline)


def test_artifact_restarts_in_fresh_python_process(tmp_path):
    x, y, tx, _, config = examples()
    model = fit_model("GRU", x, y, config)
    artifact, values = tmp_path / "gru.artifact", tmp_path / "x.npy"
    receipt = save_model(model, artifact)
    np.save(values, tx[:3], allow_pickle=False)
    program = "import json,numpy as np;from app.ml.prediction_adapters import load_model;print(json.dumps(load_model(" + repr(str(artifact)) + ",expected_sha256=" + repr(receipt["sha256"]) + ").predict(np.load(" + repr(str(values)) + ",allow_pickle=False)).tolist()))"
    completed = subprocess.run([sys.executable, "-c", program], capture_output=True, text=True, check=True, timeout=45)
    np.testing.assert_allclose(np.array(json.loads(completed.stdout)), model.predict(tx[:3]), rtol=1e-6, atol=1e-6)


@pytest.mark.parametrize("model_id", ["IsolationForest", "OneClassSVM"])
def test_anomaly_models_have_real_score_interface_but_no_false_forecast_metrics(model_id, tmp_path):
    x, y, tx, _, config = examples()
    config.update(target_dimensions=1, horizons_minutes=[1])
    fitted = fit_model(model_id, x, y[:, :1], {**config, "observation_dimensions": 1, "lookback_steps": x.shape[1]})
    assert fitted.predict(tx).shape == (len(tx), 1)
    with pytest.raises(ValueError, match="verified binary labels"):
        fitted.evaluate(tx, y[:len(tx), :1])
    assert next(m for m in available_models() if m["id"] == model_id)["task"] == "ANOMALY_DETECTION"


@pytest.mark.parametrize("model_id", ["IsolationForest", "OneClassSVM"])
def test_unsupervised_anomaly_fit_uses_no_fabricated_targets_and_reloads(model_id, tmp_path):
    x, _, tx, _, _ = examples()
    fitted = fit_anomaly_model(model_id, x)
    assert fitted.fit_summary["target_labels_used"] is False
    scores = score_anomalies(fitted, tx)
    receipt = save_model(fitted, tmp_path / "anomaly.artifact")
    reloaded = load_model(tmp_path / "anomaly.artifact", expected_sha256=receipt["sha256"])
    np.testing.assert_allclose(score_anomalies(reloaded, tx), scores, rtol=0, atol=0)


def test_invalid_values_width_horizon_and_unported_architecture_fail_explicitly():
    x, y, _, _, config = examples()
    with pytest.raises(ValueError, match="NaN"):
        fit_model("Ridge", x * np.nan, y, config)
    with pytest.raises(ValueError, match="width"):
        fit_model("Ridge", x[:, 1:], y, config)
    with pytest.raises(ValueError, match="exact native cadence"):
        fit_model("Ridge", x, y, {**config, "horizons_minutes": [0.5, 3, 6]})
    with pytest.raises(ValueError, match="not been ported"):
        PredictionAdapter("iTransformer", config)
    with pytest.raises(ValueError, match="CPU only"):
        fit_model("Ridge", x, y, {**config, "device": "cuda"})
    blocked = next(m for m in available_models() if m["id"] == "ConvLSTM")
    assert blocked["status"] == "BLOCKED" and "grid" in blocked["reason"]


def test_patchtst_really_uses_original_pinned_patching_attention_and_revin(tmp_path):
    from pathlib import Path
    from app.ml.vendor.patchtst.PatchTST import Model
    from app.ml.vendor.patchtst.PatchTST_backbone import TSTiEncoder
    from app.ml.vendor.patchtst.RevIN import RevIN
    import app.ml.prediction_adapters as module
    provenance_path = Path(module.__file__).parent / "vendor" / "patchtst" / "provenance.json"
    provenance = json.loads(provenance_path.read_text(encoding="utf-8"))
    assert provenance["commit"] == "204c21efe0b39603ad6e2ca640ef5896646ab1a9"
    for descriptor in provenance["files"]:
        assert hashlib.sha256((provenance_path.parent / descriptor["file"]).read_bytes()).hexdigest() == descriptor["vendored_sha256"]
    x, y, tx, _, config = examples()
    fitted = fit_model("PatchTST", x, y, config)
    assert isinstance(fitted.model.core, Model)
    assert isinstance(fitted.model.core.model.backbone, TSTiEncoder)
    assert isinstance(fitted.model.core.model.revin_layer, RevIN)
    assert fitted.runtime["upstream"]["license"] == "Apache-2.0"
    assert fitted.fit_summary["actual_epochs"] == 2
    assert fitted.predict(tx).shape == (len(tx), 6)
