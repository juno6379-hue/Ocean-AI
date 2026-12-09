"""Isolated, typed four-dimensional fusion adapters.

Only TRAIN arrays fit preprocessing. Neural checkpoint/early stopping use VAL
only. TEST is neither an argument nor a permitted training configuration key.
Artifacts are server-generated files bound to an externally trusted SHA; this
module is not an untrusted pickle upload facility.
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
import os
from pathlib import Path
import threading
import time
import uuid
import zipfile

import numpy as np

from .metrics import evaluate, project_prediction, representation

FORMAT = "fusion-forecast-artifact-1"
BASE = ("Persistence", "Ridge", "HistGradientBoosting", "LSTM", "GRU", "iTransformer")
NEW = ("TemporalGRU", "TemporalCNN_NoGraph", "TemporalGNN", "STGCN")
GRAPH = ("TemporalGNN", "STGCN")
_LOCK = threading.RLock()


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _sha(value):
    return hashlib.sha256(value).hexdigest()


def available_models():
    references = json.loads((Path(__file__).parent / "sources.json").read_text(encoding="utf-8"))
    from app.ml.prediction_adapters import available_models as original_catalog
    original = {row["model_id"]: row for row in original_catalog()}
    return [{"model_id": name, "family": name, "status": original[name]["status"] if name in BASE else "AVAILABLE",
             "scopes": ["POOLED"] if name in GRAPH else ["LOCAL", "POOLED"],
             "minimum_nodes": 3 if name in GRAPH else 1,
             "representations": ["SCALAR", "CIRCULAR", "VECTOR_UV"],
             "implementation": "FROZEN_ADAPTER_TYPED_WRAPPER" if name in BASE else "INDEPENDENT_ENGINEERING_VARIANT",
             "sources": [{"url": original[name]["source_url"]}] if name in BASE else references["references"],
             "license": original[name]["license"] if name in BASE else "INDEPENDENT_SOURCE_PYTORCH_BSD3_NO_UPSTREAM_CODE_COPIED",
             "library_version": original[name].get("library_version") if name in BASE else None}
            for name in BASE + NEW] + [{"model_id": "ConvLSTM", "family": "ConvLSTM", "status": "BLOCKED",
              "scopes": [], "reason_codes": ["NO_VERIFIED_REGULAR_SPATIAL_GRID_WITH_CELL_LINEAGE"],
              "reason": "Point-station coordinates cannot be relabeled as an observed regular raster."}]


def _metadata(metadata, nodes, features, dimensions, horizons):
    value = copy.deepcopy(metadata)
    kind = representation(value)
    if dimensions != (1 if kind == "SCALAR" else 2):
        raise ValueError("FUSION_TARGET_REPRESENTATION_SHAPE_MISMATCH")
    if len(value.get("node_ids", [])) != nodes or len(set(value["node_ids"])) != nodes:
        raise ValueError("FUSION_EXACT_NODE_ORDER_REQUIRED")
    if len(value.get("source_ids", [])) != nodes or not all(isinstance(s, str) and s for s in value["source_ids"]):
        raise ValueError("FUSION_SOURCE_IDENTITY_REQUIRED")
    if len(value.get("feature_ids", [])) != features or len(value.get("target_components", [])) != dimensions:
        raise ValueError("FUSION_FEATURE_COMPONENT_IDENTITY_REQUIRED")
    if value["feature_ids"][:dimensions] != value["target_components"]:
        raise ValueError("FUSION_TARGET_COMPONENTS_MUST_BE_FIRST_INPUT_FEATURES")
    if len(value.get("horizons_minutes", [])) != horizons:
        raise ValueError("FUSION_HORIZON_IDENTITY_REQUIRED")
    if kind != "SCALAR" and not value.get("direction_convention"):
        raise ValueError("FUSION_EXPLICIT_DIRECTION_CONVENTION_REQUIRED")
    # JSON serialization also rejects nonfinite values in source metadata.
    _json(value)
    return value


def _arrays(x, y=None):
    x = np.asarray(x, dtype=np.float64)
    if x.ndim != 4 or min(x.shape) < 1 or not np.isfinite(x).all():
        raise ValueError("FUSION_FINITE_ORIGIN_NODE_LOOKBACK_FEATURE_ARRAY_REQUIRED")
    if x.size > 50_000_000 or x.shape[1] > 325 or x.shape[2] > 2048 or x.shape[3] > 64:
        raise ValueError("FUSION_DEVELOPMENT_ARRAY_RESOURCE_LIMIT")
    if y is None:
        return x
    y = np.asarray(y, dtype=np.float64)
    if y.ndim != 4 or y.shape[:2] != x.shape[:2] or min(y.shape) < 1 or not np.isfinite(y).all():
        raise ValueError("FUSION_FINITE_COMMON_TARGET_ARRAY_REQUIRED")
    return x, y


def _config(spec):
    value = dict(spec.get("config") or {})
    forbidden = {"x_test", "y_test", "test_features", "test_targets", "test_loss", "test_metrics"}
    if (set(value) | set(spec)) & forbidden:
        raise ValueError("FUSION_TEST_DATA_FORBIDDEN_IN_FIT")
    allowed = {"seed", "max_epochs", "min_epochs", "patience", "learning_rate", "batch_size", "hidden_size",
               "horizons_minutes", "cadence_seconds", "target_dimensions", "synthetic_only", "min_delta", "graph_k"}
    if set(value) - allowed:
        raise ValueError("FUSION_UNKNOWN_TRAINING_CONFIGURATION:" + ",".join(sorted(set(value) - allowed)))
    result = {"seed": spec.get("seed", value.get("seed", 20261209)), "max_epochs": 300, "min_epochs": 30,
              "patience": 20, "learning_rate": .001, "batch_size": 128, "hidden_size": 16, "min_delta": 1e-7,
              "synthetic_only": False, "graph_k": 2, **value}
    if result["synthetic_only"] not in (True, False):
        raise ValueError("FUSION_SYNTHETIC_MARKER_MUST_BE_BOOLEAN")
    low = 1 if result["synthetic_only"] else 30
    for key, minimum, maximum in (("max_epochs", low, 300), ("min_epochs", low, 300), ("patience", 1, 50),
                                   ("batch_size", 1, 1024), ("hidden_size", 4, 128), ("seed", 0, 2**32-1)):
        if type(result[key]) is not int or not minimum <= result[key] <= maximum:
            raise ValueError("FUSION_TRAINING_INTEGER_BOUND:" + key)
    if result["min_epochs"] > result["max_epochs"]:
        raise ValueError("FUSION_MIN_EPOCHS_EXCEED_MAXIMUM")
    if not isinstance(result["learning_rate"], (float, int)) or isinstance(result["learning_rate"], bool) or not 1e-6 <= result["learning_rate"] <= .1:
        raise ValueError("FUSION_LEARNING_RATE_INVALID")
    if not isinstance(result["min_delta"], (float, int)) or not 0 <= result["min_delta"] <= 1:
        raise ValueError("FUSION_MIN_DELTA_INVALID")
    return result


class FusionModel:
    def __init__(self, manifest, *, base=None, network=None, scales=None):
        self.manifest, self.base, self.network, self.scales = manifest, base, network, scales
        self.metadata = manifest["metadata"]

    def predict(self, x, metadata=None):
        if metadata is not None and _sha(_json(metadata)) != self.manifest["metadata_sha256"]:
            raise ValueError("FUSION_PREDICTION_SOURCE_OR_NODE_ORDER_MISMATCH")
        x = _arrays(x)
        nodes, lookback, features = self.manifest["shape"]
        if list(x.shape[1:]) != [nodes, lookback, features]:
            raise ValueError("FUSION_PREDICTION_INPUT_SHAPE_MISMATCH")
        if self.base is not None:
            from app.ml.prediction_adapters import predict_model
            with _LOCK:
                import torch
                previous = torch.get_num_threads()
                torch.set_num_threads(1)
                try:
                    out = predict_model(self.base, x.reshape(-1, lookback * features))
                finally:
                    torch.set_num_threads(previous)
            out = out.reshape(len(x), nodes, self.manifest["horizons"], self.manifest["dimensions"])
        else:
            import torch
            means, scales, ymean, yscale = self.scales
            standardized = (x - means) / scales
            pieces = []
            with _LOCK:
                previous = torch.get_num_threads()
                torch.set_num_threads(1)
                try:
                    self.network.eval()
                    with torch.no_grad():
                        for at in range(0, len(x), 128):
                            pieces.append(self.network(torch.as_tensor(standardized[at:at+128], dtype=torch.float32)).numpy())
                finally:
                    torch.set_num_threads(previous)
            out = np.concatenate(pieces).astype(np.float64) * yscale + ymean
        return project_prediction(out, self.metadata)

    def health_check(self):
        return {"status": "READY", "model_id": self.manifest["model_id"], "format": FORMAT,
                "deployment_scope": "LOCAL_DEVELOPMENT_ARTIFACT", "production_approved": False}


def _graph_fit(model_id, x, y, vx, vy, config, metadata, parameters, callback):
    import torch
    from .graphs import TemporalNetwork, distance_graph
    if set(parameters) - {"graph_k"}:
        raise ValueError("FUSION_UNKNOWN_GRAPH_MODEL_PARAMETERS")
    adjacency = None
    graph_metadata = None
    if model_id in GRAPH:
        k = parameters.get("graph_k", config["graph_k"])
        adjacency, distances = distance_graph(metadata, k=k)
        graph_metadata = {"method": "ACTUAL_COORDINATE_HAVERSINE_KNN_INVERSE_DISTANCE_ROW_NORMALIZED",
                          "k": k, "adjacency": adjacency.tolist(), "distance_km": distances.tolist(),
                          "node_ids": metadata["node_ids"], "physical_connectivity_approved": False,
                          "historical_location_approved": False,
                          "limitations": ["Geometric edges can cross land; no hydrodynamic or bathymetric connectivity is asserted."]}
    xmean, xscale = x.mean(axis=(0, 1, 2)), x.std(axis=(0, 1, 2))
    xscale = np.where(xscale < 1e-12, 1., xscale)
    ymean, yscale = y.mean(axis=(0, 1)), y.std(axis=(0, 1))
    if representation(metadata) == "CIRCULAR":
        ymean, yscale = np.zeros_like(ymean), np.ones_like(yscale)
    else:
        yscale = np.where(yscale < 1e-12, 1., yscale)
    xx = torch.as_tensor((x - xmean) / xscale, dtype=torch.float32)
    yy = torch.as_tensor((y - ymean) / yscale, dtype=torch.float32)
    vxx = torch.as_tensor((vx - xmean) / xscale, dtype=torch.float32)
    vyy = torch.as_tensor((vy - ymean) / yscale, dtype=torch.float32)
    normalize = representation(metadata) == "CIRCULAR"
    with _LOCK:
        threads = torch.get_num_threads()
        deterministic = torch.are_deterministic_algorithms_enabled()
        warn_only = torch.is_deterministic_algorithms_warn_only_enabled()
        torch.set_num_threads(1)
        torch.use_deterministic_algorithms(True)
        try:
            with torch.random.fork_rng(devices=[]):
                torch.manual_seed(config["seed"])
                network = TemporalNetwork(model_id, x.shape[-1], config["hidden_size"], y.shape[-2], y.shape[-1], adjacency)
                initial = {k: v.detach().clone() for k, v in network.state_dict().items()}
                optimizer = torch.optim.Adam(network.parameters(), lr=config["learning_rate"])
                scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(optimizer, mode="min", patience=4, factor=.5, min_lr=1e-5)
                best, significant, best_epoch, stale = float("inf"), float("inf"), 0, 0
                best_state, curve, graph_gradients = None, [], {}
                started = time.perf_counter()
                reason = "MAX_EPOCHS"
                def loss_value(prediction, target):
                    if normalize:
                        prediction = torch.nn.functional.normalize(prediction, p=2, dim=-1, eps=1e-12)
                    return torch.mean((prediction - target) ** 2)
                for epoch in range(1, config["max_epochs"] + 1):
                    network.train(); total = 0.
                    for at in range(0, len(xx), config["batch_size"]):
                        optimizer.zero_grad(set_to_none=True)
                        prediction = network(xx[at:at+config["batch_size"]])
                        loss = loss_value(prediction, yy[at:at+config["batch_size"]])
                        if not torch.isfinite(loss):
                            raise ValueError("FUSION_NONFINITE_TRAINING_LOSS")
                        loss.backward()
                        for name, parameter in network.named_parameters():
                            if "edge_logits" in name or "neighbor_linear.weight" in name:
                                graph_gradients[name] = max(graph_gradients.get(name, 0.), float(parameter.grad.abs().max()) if parameter.grad is not None else 0.)
                        torch.nn.utils.clip_grad_norm_(network.parameters(), 1.)
                        optimizer.step()
                        total += float(loss.detach()) * len(xx[at:at+config["batch_size"]])
                    network.eval()
                    with torch.no_grad():
                        val_loss = sum(float(loss_value(network(vxx[at:at+128]), vyy[at:at+128])) * len(vxx[at:at+128])
                                       for at in range(0, len(vxx), 128)) / len(vxx)
                    if not np.isfinite(val_loss):
                        raise ValueError("FUSION_NONFINITE_VALIDATION_LOSS")
                    if val_loss < best:
                        best, best_epoch = val_loss, epoch
                        best_state = {k: v.detach().clone() for k, v in network.state_dict().items()}
                    if val_loss < significant - config["min_delta"]:
                        significant, stale = val_loss, 0
                    else:
                        stale += 1
                    event = {"epoch": epoch, "train_loss": total / len(xx), "validation_loss": val_loss,
                             "learning_rate": float(optimizer.param_groups[0]["lr"]), "best_epoch": best_epoch,
                             "checkpoint_monitor": "VALIDATION_ONLY", "test_used_for_training": False}
                    curve.append(event)
                    if callback is not None:
                        callback(event)
                    scheduler.step(val_loss)
                    if epoch >= config["min_epochs"] and stale >= config["patience"]:
                        reason = "VALIDATION_PATIENCE"; break
                if best_state is None:
                    raise ValueError("FUSION_NO_FINITE_VALIDATION_CHECKPOINT")
                network.load_state_dict(best_state); network.eval()
                deltas = {name: float((best_state[name] - initial[name]).abs().max()) for name in graph_gradients}
                if model_id in GRAPH and (not graph_gradients or not any(v > 0 for k, v in graph_gradients.items() if "edge_logits" in k)
                                          or not any(v > 0 for k, v in deltas.items() if "neighbor_linear" in k)):
                    raise ValueError("FUSION_GRAPH_PARAMETERS_DID_NOT_LEARN")
                summary = {"actual_epochs": len(curve), "best_epoch": best_epoch, "best_validation_loss": best,
                           "stop_reason": reason, "sufficiently_trained": reason == "VALIDATION_PATIENCE",
                           "maximum_epochs": config["max_epochs"], "min_epochs": config["min_epochs"],
                           "patience": config["patience"], "epoch_curve": curve, "checkpoint_selection": "VALIDATION_ONLY",
                           "test_used_for_training": False, "training_rows": len(x), "validation_rows": len(vx),
                           "training_seconds": time.perf_counter() - started,
                           "preprocessing": "TRAIN_ONLY_FEATURE_STANDARDIZATION_AND_TRAIN_ONLY_TARGET_STANDARDIZATION",
                           "loss": "NORMALIZED_SIN_COS_CHORD_MSE" if normalize else "TRAIN_STANDARDIZED_TARGET_MSE",
                           "graph_gradient_maxabs": graph_gradients, "graph_best_parameter_change_maxabs": deltas,
                           "graph": graph_metadata, "synthetic_only": config["synthetic_only"],
                           "architecture": model_id, "engineering_variant": True,
                           "future_neighbor_targets_used": False}
                return network, (xmean, xscale, ymean, yscale), summary
        finally:
            torch.set_num_threads(threads)
            torch.use_deterministic_algorithms(deterministic, warn_only=warn_only)


def fit_model(spec, x_train, y_train, x_val, y_val, metadata, outdir, callback=None):
    model_id = spec.get("model_id")
    if model_id not in BASE + NEW:
        raise ValueError("FUSION_ADAPTER_UNAVAILABLE:" + str(model_id))
    x, y = _arrays(x_train, y_train); vx, vy = _arrays(x_val, y_val)
    if x.shape[1:] != vx.shape[1:] or y.shape[1:] != vy.shape[1:]:
        raise ValueError("FUSION_TRAIN_VALIDATION_IDENTITY_MISMATCH")
    metadata = _metadata(metadata, x.shape[1], x.shape[3], y.shape[3], y.shape[2])
    y, vy = project_prediction(y, metadata), project_prediction(vy, metadata)
    config = _config(spec)
    if model_id in GRAPH and spec.get("scope", "POOLED") != "POOLED":
        raise ValueError("FUSION_GRAPH_SCOPE_MUST_BE_POOLED")
    if "target_dimensions" in config and config["target_dimensions"] != y.shape[-1]:
        raise ValueError("FUSION_CONFIG_TARGET_COMPONENT_COUNT_MISMATCH")
    if config.get("horizons_minutes", metadata["horizons_minutes"]) != metadata["horizons_minutes"]:
        raise ValueError("FUSION_CONFIG_HORIZON_MISMATCH")
    parameters = copy.deepcopy(spec.get("parameters") or {})
    if model_id in BASE:
        allowed = {"Persistence": set(), "Ridge": {"alpha"}, "HistGradientBoosting": {"max_iter"},
                   "LSTM": {"hidden_size", "batch_size"}, "GRU": {"hidden_size", "batch_size"},
                   "iTransformer": {"hidden_size", "batch_size", "n_heads", "n_layers", "d_ff", "dropout", "activation"}}[model_id]
        if set(parameters) - allowed:
            raise ValueError("FUSION_UNKNOWN_BASE_MODEL_PARAMETERS")
    manifest = {"format": FORMAT, "model_id": model_id, "spec": copy.deepcopy(spec), "config": config,
                "metadata": metadata, "metadata_sha256": _sha(_json(metadata)), "shape": list(x.shape[1:]),
                "horizons": y.shape[2], "dimensions": y.shape[3], "preprocessing_fit_split": "TRAIN",
                "test_used_for_training": False, "source_module_sha256": _source_hashes(),
                "frozen_adapter_dependency_sha256": _base_dependency_hashes(model_id)}
    base, network, scales = None, None, None
    if model_id in BASE:
        from app.ml.prediction_adapters import fit_model as frozen_fit
        lookback, features, dimensions = x.shape[2], x.shape[3], y.shape[3]
        frozen_config = {"training_profile": "LONG_TERM_STUDY_V1", "observation_dimensions": features,
                         "target_variable_indices": list(range(dimensions)), "target_dimensions": y.shape[2] * dimensions,
                         "lookback_steps": lookback, "horizons_minutes": metadata["horizons_minutes"],
                         "cadence_seconds": metadata.get("cadence_seconds", 3600), "seed": config["seed"], "device": "cpu",
                         "epochs": config["max_epochs"], "parameters": parameters,
                         "x_validation": vx.reshape(-1, lookback * features), "y_validation": vy.reshape(-1, y.shape[2] * dimensions),
                         "training_options": {"min_epochs": config["min_epochs"], "patience": config["patience"],
                                              "learning_rate": config["learning_rate"], "min_delta": config["min_delta"]}}
        if model_id in {"LSTM", "GRU", "iTransformer"}:
            frozen_config["parameters"].setdefault("batch_size", config["batch_size"])
            frozen_config["parameters"].setdefault("hidden_size", config["hidden_size"])
        base = frozen_fit(model_id, x.reshape(-1, lookback * features), y.reshape(-1, y.shape[2] * dimensions), frozen_config, callback)
        summary, runtime = copy.deepcopy(base.fit_summary), copy.deepcopy(base.runtime)
        summary.update(target_projection="NORMALIZED_SIN_COS_AT_INFERENCE" if representation(metadata) == "CIRCULAR" else "IDENTITY",
                       synthetic_only=config["synthetic_only"], test_used_for_training=False)
    else:
        network, scales, summary = _graph_fit(model_id, x, y, vx, vy, config, metadata, parameters, callback)
        import torch
        runtime = {"device": "cpu", "torch": torch.__version__, "numpy": np.__version__, "cpu_threads": 1,
                   "cuda_available": bool(torch.cuda.is_available()), "deterministic_algorithms": True,
                   "reproducibility_scope": "SAME_RUNTIME_CPU_THREADS_AND_BATCHING"}
    manifest.update(training_summary=summary, runtime=runtime)
    model = FusionModel(manifest, base=base, network=network, scales=scales)
    predictions = model.predict(vx)
    output = Path(outdir).resolve(); output.mkdir(parents=True, exist_ok=True)
    artifact = save_model(model, output / "model.fusion")
    return {"artifact": artifact, "training_summary": summary, "runtime": runtime,
            "validation_predictions": predictions, "validation_metrics": evaluate(vy, predictions, metadata=metadata)}


def _source_hashes():
    folder = Path(__file__).parent
    paths = sorted(folder.glob("*.py")) + [folder / "sources.json"]
    return {path.name: _sha(path.read_bytes()) for path in paths}


def _base_dependency_hashes(model_id):
    if model_id not in BASE:
        return {}
    folder = Path(__file__).parent.parent
    names = ["prediction_adapters.py"] + (["itransformer_forecaster.py"] if model_id == "iTransformer" else [])
    return {name: _sha((folder / name).read_bytes()) for name in names}


def save_model(model, path):
    path = Path(path).resolve(); path.parent.mkdir(parents=True, exist_ok=True)
    content = io.BytesIO(); manifest = copy.deepcopy(model.manifest)
    with zipfile.ZipFile(content, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        if model.base is not None:
            from app.ml.prediction_adapters import save_model as frozen_save
            temporary = path.with_name("." + path.name + "." + uuid.uuid4().hex + ".inner")
            try:
                receipt = frozen_save(model.base, temporary)
                binary = temporary.read_bytes()
            finally:
                temporary.unlink(missing_ok=True)
            manifest["inner_sha256"] = receipt["sha256"]
            archive.writestr("base.artifact", binary)
        else:
            import torch
            state = io.BytesIO(); torch.save(model.network.state_dict(), state)
            binary = state.getvalue(); manifest["state_sha256"] = _sha(binary)
            archive.writestr("state.pt", binary)
            arrays = io.BytesIO()
            np.savez(arrays, x_mean=model.scales[0], x_scale=model.scales[1], y_mean=model.scales[2], y_scale=model.scales[3])
            binary = arrays.getvalue(); manifest["scales_sha256"] = _sha(binary)
            archive.writestr("scales.npz", binary)
        archive.writestr("manifest.json", _json(manifest))
    binary = content.getvalue()
    temporary = path.with_name("." + path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with temporary.open("xb") as stream:
            stream.write(binary); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return {"path": str(path), "sha256": _sha(binary), "bytes": len(binary), "format": FORMAT,
            "metadata_sha256": manifest["metadata_sha256"]}


def load_model(path_or_descriptor, expected_sha256=None, metadata=None):
    if isinstance(path_or_descriptor, dict):
        path = Path(path_or_descriptor["path"]).resolve()
        expected_sha256 = expected_sha256 or path_or_descriptor.get("sha256")
    else:
        path = Path(path_or_descriptor).resolve()
    if not isinstance(expected_sha256, str) or len(expected_sha256) != 64:
        raise ValueError("FUSION_TRUSTED_SERVER_ARTIFACT_SHA_REQUIRED")
    if path.stat().st_size > 512 * 1024 * 1024:
        raise ValueError("FUSION_ARTIFACT_SIZE_LIMIT")
    binary = path.read_bytes()
    if _sha(binary) != expected_sha256:
        raise ValueError("FUSION_ARTIFACT_SHA_MISMATCH")
    with zipfile.ZipFile(io.BytesIO(binary)) as archive:
        if len(archive.infolist()) > 3 or sum(e.file_size for e in archive.infolist()) > 1024 * 1024 * 1024:
            raise ValueError("FUSION_ARTIFACT_ENVELOPE_LIMIT")
        manifest = json.loads(archive.read("manifest.json"))
        if manifest.get("format") != FORMAT or _sha(_json(manifest["metadata"])) != manifest.get("metadata_sha256"):
            raise ValueError("FUSION_ARTIFACT_METADATA_BINDING_INVALID")
        if manifest.get("source_module_sha256") != _source_hashes():
            raise ValueError("FUSION_ARTIFACT_IMPLEMENTATION_CHANGED")
        if manifest.get("frozen_adapter_dependency_sha256") != _base_dependency_hashes(manifest["model_id"]):
            raise ValueError("FUSION_ARTIFACT_FROZEN_DEPENDENCY_CHANGED")
        if manifest["runtime"].get("device") != "cpu":
            raise ValueError("FUSION_ARTIFACT_CPU_RUNTIME_REQUIRED")
        if metadata is not None and _sha(_json(metadata)) != manifest["metadata_sha256"]:
            raise ValueError("FUSION_ARTIFACT_SOURCE_OR_NODE_ORDER_MISMATCH")
        model_id = manifest["model_id"]
        if model_id in BASE:
            from app.ml.prediction_adapters import load_model as frozen_load
            payload = archive.read("base.artifact")
            if _sha(payload) != manifest["inner_sha256"]:
                raise ValueError("FUSION_INNER_ARTIFACT_SHA_MISMATCH")
            temporary = path.with_name("." + path.name + "." + uuid.uuid4().hex + ".replay")
            try:
                with temporary.open("xb") as stream:
                    stream.write(payload)
                base = frozen_load(temporary, expected_sha256=manifest["inner_sha256"])
            finally:
                temporary.unlink(missing_ok=True)
            return FusionModel(manifest, base=base)
        if model_id not in NEW:
            raise ValueError("FUSION_SAVED_MODEL_UNAVAILABLE")
        import torch
        from .graphs import TemporalNetwork
        if manifest["runtime"].get("torch") != torch.__version__ or manifest["runtime"].get("numpy") != np.__version__:
            raise ValueError("FUSION_ARTIFACT_RUNTIME_VERSION_CHANGED")
        payload = archive.read("state.pt")
        scale_payload = archive.read("scales.npz")
        if _sha(payload) != manifest["state_sha256"] or _sha(scale_payload) != manifest["scales_sha256"]:
            raise ValueError("FUSION_STATE_OR_PREPROCESSOR_SHA_MISMATCH")
        graph = manifest["training_summary"].get("graph")
        adjacency = np.asarray(graph["adjacency"]) if graph is not None else None
        network = TemporalNetwork(model_id, manifest["shape"][-1], manifest["config"]["hidden_size"],
                                  manifest["horizons"], manifest["dimensions"], adjacency)
        network.load_state_dict(torch.load(io.BytesIO(payload), map_location="cpu", weights_only=True)); network.eval()
        with np.load(io.BytesIO(scale_payload), allow_pickle=False) as values:
            scales = tuple(values[key].copy() for key in ("x_mean", "x_scale", "y_mean", "y_scale"))
        return FusionModel(manifest, network=network, scales=scales)
