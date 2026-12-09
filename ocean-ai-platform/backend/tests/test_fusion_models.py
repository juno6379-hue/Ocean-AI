import copy
import hashlib
import io
import json
import zipfile

import numpy as np
import pytest
import torch

from app.ml.fusion import available_models, decode_prediction, evaluate, fit_model, load_model
from app.ml.fusion.graphs import GatedTemporal, TemporalNetwork, distance_graph


def metadata(kind="SCALAR", nodes=3, features=2):
    components = ["temperature"] if kind == "SCALAR" else ["sin", "cos"] if kind == "CIRCULAR" else ["numeric_x", "numeric_y"]
    return dict(representation=kind, node_ids=[f"SOURCE_{i}" for i in range(nodes)],
                source_ids=[f"EXACT_GROUP:SOURCE_{i}:depth0" for i in range(nodes)],
                feature_ids=components + [f"covariate{i}" for i in range(features-len(components))],
                target_components=components, horizons_minutes=[60, 360, 1440], cadence_seconds=3600,
                coordinates=[[36.274111, 126.457805], [33.2345, 126.409555], [35.652472, 126.19425]][:nodes],
                coordinate_evidence={"test_fixture_only": True}, physical_approved=False,
                direction_convention="DECLARED_NUMERIC_POLAR_SIN_COS" if kind != "SCALAR" else None,
                dataset_sha256="a"*64)


def dataset(kind="SCALAR"):
    rng = np.random.default_rng(4)
    x = rng.normal(size=(44, 3, 8, 2))
    if kind == "CIRCULAR":
        angles = x[..., 0]
        x = np.stack([np.sin(angles), np.cos(angles)], axis=-1)
    d = 1 if kind == "SCALAR" else 2
    # Three differently weighted exact past-node targets; synthetic only.
    y = np.stack([x[:, :, -1, :d]*.8 + np.roll(x[:, :, -2, :d], 1, axis=1)*.2 for _ in range(3)], axis=2)
    if kind == "CIRCULAR":
        y /= np.linalg.norm(y, axis=-1, keepdims=True)
    return x[:32], y[:32], x[32:], y[32:]


def spec(model):
    return dict(model_id=model, scope="POOLED", parameters={}, config=dict(seed=17, max_epochs=4,
                min_epochs=2, patience=2, batch_size=8, hidden_size=8, learning_rate=.01, synthetic_only=True))


def test_circular_metrics_wrap_and_no_linear_r2():
    def polar(degrees):
        return np.stack([np.sin(np.deg2rad(degrees)), np.cos(np.deg2rad(degrees))], axis=-1).reshape(2, 1, 1, 2)
    m = metadata("CIRCULAR", nodes=1); m["horizons_minutes"] = [60]
    result = evaluate(polar([359, 1]), polar([1, 359]), polar([340, 20]), m)
    assert result["global"]["mae"] == pytest.approx(2)
    assert result["global"]["rmse"] == pytest.approx(2)
    assert result["global"]["bias"] == pytest.approx(0)
    assert result["global"]["r2"] is None
    assert result["per_node"][0]["selection_loss"] == result["selection_loss"]
    np.testing.assert_allclose(decode_prediction(polar([359, 1])*7, m).flatten(), [359, 1])


def test_circular_undefined_direction_is_not_candidate_specific_drop():
    m = metadata("CIRCULAR", 1); m["horizons_minutes"] = [60]
    actual = np.ones((2, 1, 1, 2))
    with pytest.raises(ValueError, match="ZERO_DIRECTION"):
        evaluate(actual, np.zeros_like(actual), metadata=m)


def test_vector_signed_bias_distinct_from_mean_norm_and_resultant_speed():
    m = metadata("VECTOR_UV", 1); m["horizons_minutes"] = [60]
    actual = np.zeros((2, 1, 1, 2)); prediction = np.array([[3, 4], [-3, -4]]).reshape(actual.shape)
    value = evaluate(actual, prediction, metadata=m)["global"]
    assert value["mae"] == value["rmse"] == value["mean_vector_error_norm"] == 5
    assert value["u_bias"] == value["v_bias"] == value["vector_bias_norm"] == 0
    assert value["bias"] is None
    assert value["direction_status"] == "NO_NONZERO_ACTUAL_VECTOR"


def test_vector_zero_prediction_keeps_vector_population_direction_undefined():
    m = metadata("VECTOR_UV", 1); m["horizons_minutes"] = [60]
    actual = np.ones((3, 1, 1, 2))
    value = evaluate(actual, np.zeros_like(actual), metadata=m)["global"]
    assert value["samples"] == 3 and value["direction_mae"] is None
    assert value["direction_status"] == "UNDEFINED_PREDICTED_ZERO_VECTOR"


def test_graph_actual_geometry_deterministic_and_invalid_coords_blocked():
    m = metadata(); adjacency, distance = distance_graph(m)
    assert adjacency.shape == (3, 3)
    np.testing.assert_allclose(adjacency.sum(axis=1), 1)
    np.testing.assert_allclose(distance, distance.T)
    assert np.all(np.diag(adjacency) == 0) and distance[0, 1] > 300
    bad = copy.deepcopy(m); bad["coordinates"][0][0] = 100
    with pytest.raises(ValueError, match="COORDINATES_INVALID"):
        distance_graph(bad)
    bad["coordinates"] = [[33, 126]]*3
    with pytest.raises(ValueError, match="COINCIDENT"):
        distance_graph(bad)


def test_causal_temporal_convolution_never_uses_future_timestep():
    torch.manual_seed(6)
    layer = GatedTemporal(2, 4)
    x = torch.randn(2, 2, 3, 10)
    changed = x.clone(); changed[..., 6:] += 100
    torch.testing.assert_close(layer(x)[..., :6], layer(changed)[..., :6], rtol=0, atol=0)


@pytest.mark.parametrize("model", ["TemporalGNN", "STGCN"])
def test_graph_receives_neighbor_history_and_parameter_gradients(model):
    adjacency, _ = distance_graph(metadata())
    torch.manual_seed(7)
    network = TemporalNetwork(model, 2, 8, 3, 1, adjacency)
    x = torch.randn(5, 3, 8, 2, requires_grad=True)
    value = network(x)
    value[:, 0].sum().backward()
    assert x.grad[:, 1:].abs().sum() > 0
    gradients = [(name, p.grad) for name, p in network.named_parameters() if "edge_logits" in name or "neighbor_linear" in name]
    assert gradients and all(g is not None and g.abs().sum() > 0 for _, g in gradients)
    assert value.shape == (5, 3, 3, 1)


@pytest.mark.parametrize("model", ["TemporalGRU", "TemporalCNN_NoGraph"])
def test_node_only_ablation_does_not_read_neighbor(model):
    torch.manual_seed(8)
    network = TemporalNetwork(model, 2, 8, 3, 1)
    x = torch.randn(4, 3, 8, 2)
    changed = x.clone(); changed[:, 1:] += 100
    torch.testing.assert_close(network(x)[:, 0], network(changed)[:, 0], atol=0, rtol=0)


@pytest.mark.parametrize("model", ["Persistence", "Ridge", "HistGradientBoosting", "TemporalGNN", "STGCN", "TemporalGRU", "TemporalCNN_NoGraph"])
def test_real_fit_artifact_fresh_reload_same_values_and_train_only_preprocessing(tmp_path, model):
    x, y, vx, vy = dataset()
    s = spec(model)
    if model in {"Ridge", "HistGradientBoosting"}:
        s["parameters"] = {"alpha": 1.} if model == "Ridge" else {"max_iter": 10}
    result = fit_model(s, x, y, vx + 50, vy, metadata(), tmp_path/model)
    reloaded = load_model(result["artifact"], metadata=metadata())
    np.testing.assert_allclose(reloaded.predict(vx + 50), result["validation_predictions"], rtol=0, atol=0)
    assert result["training_summary"]["test_used_for_training"] is False
    if model in {"TemporalGNN", "STGCN", "TemporalGRU", "TemporalCNN_NoGraph"}:
        np.testing.assert_allclose(reloaded.scales[0], x.mean(axis=(0, 1, 2)), atol=0, rtol=0)
        curve = result["training_summary"]["epoch_curve"]
        assert result["training_summary"]["best_epoch"] == min(curve, key=lambda p:p["validation_loss"])["epoch"]
        if model in {"TemporalGNN", "STGCN"}:
            assert any(v > 0 for v in result["training_summary"]["graph_gradient_maxabs"].values())
            assert any(v > 0 for v in result["training_summary"]["graph_best_parameter_change_maxabs"].values())


@pytest.mark.parametrize("kind", ["CIRCULAR", "VECTOR_UV"])
def test_typed_graph_fit_reload_projects_only_angles(tmp_path, kind):
    x, y, vx, vy = dataset(kind)
    m = metadata(kind)
    result = fit_model(spec("STGCN"), x, y, vx, vy, m, tmp_path)
    prediction = load_model(result["artifact"]).predict(vx)
    np.testing.assert_allclose(prediction, result["validation_predictions"], atol=0, rtol=0)
    if kind == "CIRCULAR":
        np.testing.assert_allclose(np.linalg.norm(prediction, axis=-1), 1, atol=1e-12)
    assert evaluate(vy, prediction, metadata=m)["global"]["samples"] == len(vy)*3*3


def test_hash_tamper_rejected_before_deserialization(tmp_path):
    x, y, vx, vy = dataset()
    result = fit_model(spec("TemporalGRU"), x, y, vx, vy, metadata(), tmp_path)
    path = result["artifact"]["path"]
    with open(path, "ab") as stream:
        stream.write(b"tampered")
    with pytest.raises(ValueError, match="SHA_MISMATCH"):
        load_model(result["artifact"])


def test_source_order_and_feature_context_are_bound(tmp_path):
    x, y, vx, vy = dataset()
    result = fit_model(spec("Persistence"), x, y, vx, vy, metadata(), tmp_path)
    changed = metadata(); changed["node_ids"] = changed["node_ids"][::-1]
    with pytest.raises(ValueError, match="SOURCE_OR_NODE_ORDER"):
        load_model(result["artifact"], metadata=changed)
    with pytest.raises(ValueError, match="SOURCE_OR_NODE_ORDER"):
        load_model(result["artifact"]).predict(vx, metadata=changed)


def test_no_test_monitor_or_fake_grid_catalog(tmp_path):
    x, y, vx, vy = dataset(); bad = spec("STGCN"); bad["config"]["test_loss"] = 0
    with pytest.raises(ValueError, match="TEST_DATA_FORBIDDEN"):
        fit_model(bad, x, y, vx, vy, metadata(), tmp_path)
    grid = next(v for v in available_models() if v["model_id"] == "ConvLSTM")
    assert grid["status"] == "BLOCKED" and "GRID" in grid["reason_codes"][0]


def test_local_graph_and_unknown_parameter_rejected(tmp_path):
    x, y, vx, vy = dataset(); bad = spec("STGCN"); bad["scope"] = "LOCAL"
    with pytest.raises(ValueError, match="SCOPE_MUST_BE_POOLED"):
        fit_model(bad, x, y, vx, vy, metadata(), tmp_path)
    bad = spec("STGCN"); bad["parameters"]["ignored_option"] = 1
    with pytest.raises(ValueError, match="UNKNOWN_GRAPH_MODEL_PARAMETERS"):
        fit_model(bad, x, y, vx, vy, metadata(), tmp_path)


@pytest.mark.parametrize("model", ["LSTM", "GRU", "iTransformer"])
def test_frozen_neural_typed_multivariate_wrapper_really_fits_reloads(tmp_path, model):
    x, y, vx, vy = dataset("CIRCULAR")
    # Existing study adapter's minimum50 epoch budget remains unchanged.
    s = spec(model); s["config"].update(max_epochs=50, min_epochs=10, patience=10)
    result = fit_model(s, x, y, vx, vy, metadata("CIRCULAR"), tmp_path/model)
    np.testing.assert_allclose(load_model(result["artifact"]).predict(vx), result["validation_predictions"], atol=0, rtol=0)
    assert result["training_summary"]["actual_epochs"] >= 10
    assert result["validation_predictions"].shape == vy.shape
    np.testing.assert_allclose(np.linalg.norm(result["validation_predictions"], axis=-1), 1, atol=1e-12)


def test_node_horizon_metrics_keep_exact_selected_context_and_counts():
    m = metadata(nodes=2); m["horizons_minutes"] = [60, 360]
    actual = np.ones((5, 2, 2, 1))
    prediction = actual + np.array([[1., 7.], [12., 19.]]).reshape(1, 2, 2, 1)
    result = evaluate(actual, prediction, metadata=m)
    assert result["global"]["samples"] == 20
    for n, errors in enumerate([[1., 7.], [12., 19.]]):
        node = result["per_node"][n]
        assert node["samples"] == 10
        for h, error in enumerate(errors):
            cell = node["per_horizon"][h]
            assert cell["horizon_minutes"] == m["horizons_minutes"][h]
            assert cell["samples"] == 5
            assert cell["mae"] == cell["rmse"] == cell["bias"] == cell["selection_loss"] == error


def test_base_unknown_parameter_and_correct_catalog_provenance(tmp_path):
    x, y, vx, vy = dataset(); bad = spec("Ridge"); bad["parameters"]["ignored_option"] = 1
    with pytest.raises(ValueError, match="UNKNOWN_BASE_MODEL_PARAMETERS"):
        fit_model(bad, x, y, vx, vy, metadata(), tmp_path)
    catalog = {m["model_id"]:m for m in available_models()}
    assert catalog["Ridge"]["license"] == "BSD-3-Clause"
    assert "scikit-learn" in catalog["Ridge"]["sources"][0]["url"]
    assert "thuml/iTransformer" in catalog["iTransformer"]["sources"][0]["url"]
