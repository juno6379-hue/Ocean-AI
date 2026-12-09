"""Synthetic trainer-control tests, separate from the actual seasonal study."""
import copy
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import zipfile

import numpy as np
import pytest
import torch

import app.ml.prediction_adapters as adapters
from app.ml.prediction_adapters import PredictionAdapter, fit_model, load_model, save_model


def examples(lookback=8):
    time = np.arange(90, dtype=float)
    signal = np.sin(time / 7) + time / 200
    origins = np.arange(lookback - 1, lookback - 1 + 48)
    x = np.asarray([signal[index - lookback + 1:index + 1] for index in origins])
    y = np.asarray([[signal[index + 1], signal[index + 3]] for index in origins])
    config = {"observation_dimensions": 1, "target_dimensions": 2, "lookback_steps": lookback,
              "horizons_minutes": [1, 3], "cadence_seconds": 60, "input_spacing_seconds": 600,
              "device": "cpu", "seed": 20261209, "epochs": 50,
              "parameters": {"hidden_size": 8, "batch_size": 8},
              "x_validation": x[24:32], "y_validation": y[24:32],
              "training_profile": "SEASONAL_STUDY_V1",
              "training_options": {"min_epochs": 15, "patience": 10, "learning_rate": .001,
                                   "lr_patience": 1, "lr_factor": .5}}
    return x[:24], y[:24], x[32:], y[32:], config


def validation_trace(monkeypatch, values):
    """Exercise exact control decisions while retaining real TRAIN backprop."""
    original = torch.nn.functional.mse_loss
    calls = []

    def criterion(predicted, expected, *args, **kwargs):
        if torch.is_grad_enabled():
            return original(predicted, expected, *args, **kwargs)
        index = len(calls)
        value = values(index) if callable(values) else values[min(index, len(values) - 1)]
        calls.append(value)
        return torch.as_tensor(value, dtype=predicted.dtype, device=predicted.device)

    monkeypatch.setattr(torch.nn.functional, "mse_loss", criterion)
    return calls


def same_state(left, right):
    assert left.keys() == right.keys()
    for key in left:
        if isinstance(left[key], torch.Tensor):
            torch.testing.assert_close(left[key], right[key], rtol=0, atol=0)
        else:
            assert left[key] == right[key]


def test_minimum_epochs_and_validation_patience_restore_the_exact_best_checkpoint(monkeypatch, tmp_path):
    x, y, tx, _, config = examples()
    calls = validation_trace(monkeypatch, [1., .5, .25, .4])
    adapter = PredictionAdapter("LSTM", config)
    checkpoint, events = {}, []

    def progress(event):
        events.append(event)
        if event["stage"] == "EPOCH" and event["epoch"] == 3:
            checkpoint.update(copy.deepcopy(adapter.model.state_dict()))

    adapter.fit(x, y, progress)
    summary = adapter.fit_summary
    assert summary["actual_epochs"] == len(calls) == 15
    assert summary["best_epoch"] == summary["best_checkpoint_epoch"] == summary["checkpoint_epoch"] == 3
    assert summary["best_validation_loss"] == .25
    assert summary["stop_reason"] == summary["stopping_reason"] == "VALIDATION_PATIENCE"
    assert summary["minimum_epochs_reached"] and summary["validation_plateau_observed"]
    assert summary["sufficient_training"] and summary["converged"] and summary["protocol_completed"]
    assert summary["epochs_without_significant_improvement"] == 12
    assert len([event for event in events if event["stage"] == "EPOCH"]) == 15
    same_state(checkpoint, adapter.model.state_dict())
    artifact = tmp_path / "best.artifact"
    receipt = save_model(adapter, artifact)
    loaded = load_model(artifact, expected_sha256=receipt["sha256"])
    np.testing.assert_array_equal(loaded.predict(tx), adapter.predict(tx))
    assert loaded.fit_summary == summary


def test_scheduler_uses_only_validation_and_test_evaluation_cannot_change_training(monkeypatch):
    x, y, tx, ty, config = examples()
    validation_trace(monkeypatch, [.5])
    adapter = fit_model("LSTM", x, y, config)
    summary = copy.deepcopy(adapter.fit_summary)
    curve = summary["history"]
    assert len(curve) == 15
    assert all(point["validation_loss"] == .5 for point in curve)
    assert any(point["next_learning_rate"] < point["learning_rate"] for point in curve)
    assert all(point["next_learning_rate"] >= 1e-5 for point in curve)
    assert all(point["loss_unit"] == "TRAIN_STANDARDIZED_MSE" for point in curve)
    assert summary["training_protocol"]["monitor"] == "VALIDATION_TRAIN_STANDARDIZED_MSE"
    assert summary["training_protocol"]["test_used_for_training"] is False
    assert adapter.fit_summary["test_used_for_training"] is False
    state = copy.deepcopy(adapter.model.state_dict())
    normal = adapter.evaluate(tx, ty)
    changed_test = adapter.evaluate(tx, ty + 1e8)
    assert changed_test["mae"] > normal["mae"]
    assert adapter.fit_summary == summary
    same_state(state, adapter.model.state_dict())
    np.testing.assert_array_equal(adapter.x_mean, x.mean(axis=0))
    np.testing.assert_array_equal(adapter.y_mean, y.mean(axis=0))
    with pytest.raises(ValueError, match="TEST data/metrics"):
        fit_model("LSTM", x, y, {**config, "x_test": tx, "y_test": ty})


def test_maximum_epochs_is_not_reported_as_convergence_or_sufficient_training(monkeypatch):
    x, y, _, _, config = examples()
    validation_trace(monkeypatch, lambda epoch: 1 / (epoch + 1))
    adapter = fit_model("LSTM", x, y, config)
    summary = adapter.fit_summary
    assert summary["actual_epochs"] == summary["requested_epochs"] == summary["best_epoch"] == 50
    assert summary["stopping_reason"] == "MAX_EPOCHS"
    assert summary["minimum_epochs_reached"] and summary["protocol_completed"]
    assert summary["converged"] is False and summary["sufficient_training"] is False
    assert summary["additional_training_may_help"] is True
    assert summary["input_spacing_seconds"] == 600
    assert summary["native_cadence_seconds"] == 60
    assert summary["history_span_minutes"] == (config["lookback_steps"] - 1) * 10
    protocol = adapters._neural_training_protocol({**config, "lookback_steps": 144, "epochs": 100}, config["parameters"])
    assert protocol["maximum_epochs"] == 100 and protocol["min_epochs"] == 15 and protocol["patience"] == 10
    assert adapters._neural_training_protocol({**config, "epochs": 300}, config["parameters"])["maximum_epochs"] == 300


def test_partial_budget_epoch_is_discarded_and_never_becomes_the_returned_checkpoint(monkeypatch):
    x, y, _, _, config = examples()
    config["training_options"]["max_training_seconds"] = 1
    now, train_calls, saved = [0.], [0], {}
    monkeypatch.setattr(adapters.time, "perf_counter", lambda: now[0])
    original = adapters._neural_model

    def factory(*args, **kwargs):
        net = original(*args, **kwargs)
        forward = net.forward

        def tracked(inputs):
            if net.training and torch.is_grad_enabled():
                train_calls[0] += 1
                if train_calls[0] == 4:
                    now[0] = 2.
            return forward(inputs)

        net.forward = tracked
        return net

    monkeypatch.setattr(adapters, "_neural_model", factory)
    adapter = PredictionAdapter("LSTM", config)

    def progress(event):
        if event["stage"] == "EPOCH":
            saved.update(copy.deepcopy(adapter.model.state_dict()))

    adapter.fit(x, y, progress)
    summary = adapter.fit_summary
    assert summary["actual_epochs"] == summary["checkpoint_epoch"] == 1
    assert summary["discarded_partial_epoch"] == {"epoch": 2, "train_rows": 8, "validation_rows": 0}
    assert summary["stop_reason"] == summary["training_status"] == "BUDGET_STOP"
    assert summary["protocol_completed"] is False and summary["minimum_epochs_reached"] is False
    assert summary["converged"] is False and summary["sufficient_training"] is False
    same_state(saved, adapter.model.state_dict())


def test_budget_before_a_validated_epoch_cannot_produce_a_fitted_random_model(monkeypatch):
    x, y, _, _, config = examples()
    config["training_options"]["max_training_seconds"] = 1
    now = [0.]
    monkeypatch.setattr(adapters.time, "perf_counter", lambda: now[0])
    original = adapters._neural_model

    def factory(*args, **kwargs):
        net = original(*args, **kwargs)
        forward = net.forward

        def tracked(inputs):
            now[0] = 2.
            return forward(inputs)

        net.forward = tracked
        return net

    monkeypatch.setattr(adapters, "_neural_model", factory)
    adapter = PredictionAdapter("LSTM", config)
    with pytest.raises(ValueError, match="BUDGET_STOP_BEFORE_COMPLETED_EPOCH"):
        adapter.fit(x, y)
    assert adapter.fitted is False
    assert adapter.fit_summary["actual_epochs"] == 0
    assert adapter.fit_summary["training_status"] == "BUDGET_STOP"


@pytest.mark.parametrize("model_id", ["TFT", "iTransformer"])
def test_study_controls_never_reach_strict_architecture_parameters_and_reload_is_identical(monkeypatch, tmp_path, model_id):
    x, y, tx, _, config = examples()
    validation_trace(monkeypatch, [1.])
    config["parameters"].update(epochs=50, patience=10, n_heads=2)
    if model_id == "TFT":
        import app.ml.tft_forecaster as module
        name = "build_tft"
    else:
        import app.ml.itransformer_forecaster as module
        name = "build_itransformer"
    original, received = getattr(module, name), []

    def factory(*args, **kwargs):
        parameters = kwargs.get("parameters", args[4] if model_id == "TFT" and len(args) > 4 else None)
        received.append(copy.deepcopy(parameters))
        assert not set(parameters or {}) & {"batch_size", "epochs", "patience", "learning_rate", "min_epochs"}
        return original(*args, **kwargs)

    monkeypatch.setattr(module, name, factory)
    adapter = fit_model(model_id, x, y, config)
    artifact = tmp_path / (model_id + ".artifact")
    receipt = save_model(adapter, artifact)
    loaded = load_model(artifact, expected_sha256=receipt["sha256"])
    assert len(received) == 2 and received[0] == received[1] == {"hidden_size": 8, "n_heads": 2}
    np.testing.assert_array_equal(adapter.predict(tx), loaded.predict(tx))
    assert adapter.fit_summary["best_epoch"] == loaded.fit_summary["best_epoch"] == 1


def test_old_profile_epoch_limit_and_factory_parameters_remain_unchanged(tmp_path):
    x, y, tx, _, config = examples()
    config.pop("training_profile")
    config.pop("training_options")
    config["epochs"] = 2
    config["parameters"].update(patience=2, dropout=.1)
    original = copy.deepcopy(config["parameters"])
    assert adapters._neural_factory_parameters(config, config["parameters"]) == original
    adapter = fit_model("LSTM", x, y, config)
    assert config["parameters"] == original
    assert adapter.fit_summary["actual_epochs"] == 2
    assert adapter.fit_summary["training_protocol"]["learning_rate"] == .003
    assert adapter.fit_summary["training_protocol"]["lr_scheduler"] == "DISABLED_LEGACY_PROFILE"
    assert adapters._neural_training_protocol({**config, "epochs": 50}, original)["maximum_epochs"] == 50
    with pytest.raises(ValueError, match="epochs"):
        adapters._neural_training_protocol({**config, "epochs": 51}, original)
    artifact = tmp_path / "legacy.artifact"
    save_model(adapter, artifact)
    # Simulate an older v1 envelope whose summary predates all new protocol fields.
    output = io.BytesIO()
    with zipfile.ZipFile(artifact) as source, zipfile.ZipFile(output, "w") as target:
        for name in source.namelist():
            body = source.read(name)
            if name == "metadata.json":
                metadata = json.loads(body)
                metadata["fit_summary"] = {key: metadata["fit_summary"][key] for key in ("train_rows", "validation_rows", "actual_epochs", "history", "early_stopping")}
                body = json.dumps(metadata).encode()
            target.writestr(name, body)
    artifact.write_bytes(output.getvalue())
    loaded = load_model(artifact, expected_sha256=hashlib.sha256(artifact.read_bytes()).hexdigest())
    np.testing.assert_array_equal(loaded.predict(tx), adapter.predict(tx))


def test_study_best_checkpoint_predictions_match_a_fresh_python_process(monkeypatch, tmp_path):
    x, y, tx, _, config = examples()
    validation_trace(monkeypatch, [1., .2, .4])
    adapter = fit_model("LSTM", x, y, config)
    path = tmp_path / "new-process.artifact"
    receipt = save_model(adapter, path)
    expected = adapter.predict(tx[:3])
    code = """import json,sys,numpy as np
from app.ml.prediction_adapters import load_model
model=load_model(sys.argv[1],expected_sha256=sys.argv[2])
print(json.dumps({'predictions':model.predict(np.asarray(json.load(sys.stdin))).tolist(),'best_epoch':model.fit_summary['best_epoch']}))
"""
    result = subprocess.run([sys.executable, "-c", code, str(path), receipt["sha256"]],
                            input=json.dumps(tx[:3].tolist()), text=True, capture_output=True,
                            cwd=Path(__file__).resolve().parents[1], check=True, timeout=30)
    restored = json.loads(result.stdout)
    np.testing.assert_allclose(restored["predictions"], expected, rtol=1e-7, atol=1e-7)
    assert restored["best_epoch"] == 2


@pytest.mark.parametrize("options,match", [
    ({"learning_rate": float("nan")}, "learning_rate"),
    ({"learning_rate": 0}, "learning_rate"),
    ({"learning_rate": True}, "learning_rate"),
    ({"min_epochs": 9}, "min_epochs"),
    ({"patience": 3}, "patience"),
    ({"lr_factor": 1}, "lr_factor"),
    ({"lr_patience": 0}, "lr_patience"),
    ({"min_learning_rate": .01}, "min_learning_rate"),
    ({"gradient_clip_norm": float("inf")}, "gradient_clip_norm"),
    ({"max_training_seconds": 0}, "max_training_seconds"),
    ({"test_loss": 0}, "Unknown training_options"),
])
def test_invalid_protocol_settings_fail_before_training(options, match):
    _, _, _, _, config = examples()
    config["training_options"].update(options)
    with pytest.raises(ValueError, match=match):
        adapters._neural_training_protocol(config, config["parameters"])


def test_research_profile_rejects_short_caps_missing_validation_gpu_and_bad_seed():
    x, y, _, _, config = examples()
    for epochs in [3, 49, 301]:
        with pytest.raises(ValueError, match="epochs"):
            fit_model("LSTM", x, y, {**config, "epochs": epochs})
    for key, value, match in [("training_profile", "typo", "training_profile"),
                              ("device", "auto", "CPU-only"), ("seed", True, "seed")]:
        with pytest.raises(ValueError, match=match):
            fit_model("LSTM", x, y, {**config, key: value})
    no_validation = {key: value for key, value in config.items() if key not in {"x_validation", "y_validation"}}
    with pytest.raises(ValueError, match="frozen validation"):
        fit_model("LSTM", x, y, no_validation)


def test_rng_threads_and_deterministic_flags_are_restored_after_a_training_failure(monkeypatch):
    x, y, _, _, config = examples()
    original = adapters._neural_model
    before_threads = torch.get_num_threads()
    before_deterministic = torch.are_deterministic_algorithms_enabled()
    before_rng = torch.random.get_rng_state().clone()

    def factory(*args, **kwargs):
        net = original(*args, **kwargs)
        net.forward = lambda batch: torch.full((len(batch), 2), float("nan"))
        return net

    monkeypatch.setattr(adapters, "_neural_model", factory)
    with pytest.raises(ValueError, match="training loss is not finite"):
        fit_model("LSTM", x, y, config)
    assert torch.get_num_threads() == before_threads
    assert torch.are_deterministic_algorithms_enabled() == before_deterministic
    torch.testing.assert_close(torch.random.get_rng_state(), before_rng, rtol=0, atol=0)
