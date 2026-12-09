"""Actual original-author differential/gradient/restart tests; synthetic data only."""
import ast
import hashlib
import io
import json
import math
from pathlib import Path

import numpy as np
import pytest
import torch
from torch import nn
from torch.nn import functional as F

from app.ml.itransformer_forecaster import (
    VENDOR, UPSTREAM_COMMIT, build_itransformer, original_config, upstream_provenance,
)


@pytest.fixture(autouse=True)
def bounded_cpu_threads():
    before = torch.get_num_threads()
    torch.set_num_threads(1)
    try:
        yield
    finally:
        torch.set_num_threads(before)


def kwargs(dimensions=3, horizons=None):
    horizons = horizons or [1, 10, 60, 4320]
    return dict(input_dimensions=dimensions, output_dimensions=dimensions * len(horizons),
                lookback_steps=24, hidden_size=8, horizons_minutes=horizons,
                cadence_seconds=60, parameters={"n_heads": 2, "n_layers": 2})


def reference_original(config):
    """Execute original class bodies in an isolated namespace, not the runtime port.

    Unrelated original Reformer/Flow/Flash model families are not imported. Their
    optional third-party imports never participate in the original Model path.
    FullAttention/embedding/encoder/normalization/projection are all actual original
    source, with no mocked neural operations or rewritten reference algorithm.
    """
    namespace = dict(torch=torch, nn=nn, F=F, np=np, sqrt=math.sqrt, __name__="independent_original_itransformer")
    selected = [
        ("masking.py", {"TriangularCausalMask"}),
        ("Embed.py", {"DataEmbedding_inverted"}),
        ("SelfAttention_Family.py", {"FullAttention", "AttentionLayer"}),
        ("Transformer_EncDec.py", {"EncoderLayer", "Encoder"}),
        ("iTransformer.py", {"Model"}),
    ]
    for file, names in selected:
        original = (VENDOR / "upstream_original" / file).read_text(encoding="utf-8")
        tree = ast.parse(original)
        body = [node for node in tree.body if isinstance(node, ast.ClassDef) and node.name in names]
        assert {node.name for node in body} == names
        exec(compile(ast.Module(body=body, type_ignores=[]), "original-" + file, "exec"), namespace)
    return namespace["Model"](config)


def test_license_original_and_ported_sources_have_pinned_digests_and_identical_core_ast():
    provenance = upstream_provenance()
    assert provenance["commit"] == UPSTREAM_COMMIT
    assert provenance["license"] == "MIT"
    assert "THUML @ Tsinghua University" in (VENDOR / "LICENSE").read_text(encoding="utf-8")
    for descriptor in provenance["files"]:
        assert hashlib.sha256((VENDOR / descriptor["file"]).read_bytes()).hexdigest() == descriptor["vendored_sha256"]
        if not descriptor.get("original_copy"):
            continue
        original = (VENDOR / descriptor["original_copy"]).read_bytes()
        assert hashlib.sha256(original).hexdigest() == descriptor["original_sha256"]
        original_source = original.decode("utf-8")
        if descriptor["file"] == "iTransformer.py":
            # Exactly one approved compatibility assignment; all other model AST stays original.
            assert original_source.count("x_enc /= stdev") == 1
            original_source = original_source.replace("x_enc /= stdev", "x_enc = x_enc / stdev")
        original_classes = {n.name: n for n in ast.parse(original_source).body if isinstance(n, ast.ClassDef)}
        ported_classes = {n.name: n for n in ast.parse((VENDOR / descriptor["file"]).read_text(encoding="utf-8")).body if isinstance(n, ast.ClassDef)}
        for name in descriptor["preserved_original_classes"]:
            assert ast.dump(original_classes[name], include_attributes=False) == ast.dump(ported_classes[name], include_attributes=False)


@pytest.mark.parametrize("dimensions", [1, 2, 5])
def test_reference_original_outputs_input_and_parameter_gradients_match(dimensions):
    torch.manual_seed(314159)
    config_kwargs = kwargs(dimensions)
    wrapped = build_itransformer(**config_kwargs).eval()
    config, _, _ = original_config(**config_kwargs)
    reference = reference_original(config).eval()
    reference.load_state_dict(wrapped.core.state_dict(), strict=True)
    original_input = torch.randn(4, 24, dimensions)
    x = original_input.clone().requires_grad_(True)
    ref_x = original_input.clone().requires_grad_(True)
    prediction = wrapped(x)
    target = torch.randn_like(prediction)
    (prediction - target).square().mean().backward()
    # The unchanged original has a known in-place saved-tensor issue for input
    # gradients. This PyTorch context preserves its original saved values without
    # editing the reference source or replacing any neural operation.
    with torch.autograd.graph.allow_mutation_on_saved_tensors():
        expected = reference(ref_x, None, None, None).reshape(4, -1)
        torch.testing.assert_close(prediction, expected, rtol=0, atol=0)
        (expected - target).square().mean().backward()
    torch.testing.assert_close(x.grad, ref_x.grad, rtol=0, atol=0)
    for (name, parameter), (ref_name, ref_parameter) in zip(wrapped.core.named_parameters(), reference.named_parameters()):
        assert name == ref_name
        torch.testing.assert_close(parameter.grad, ref_parameter.grad, rtol=0, atol=0)
    torch.testing.assert_close(x.detach(), original_input, rtol=0, atol=0)
    assert wrapped.model_metadata["upstream"]["commit"] == UPSTREAM_COMMIT


def test_unmodified_original_parameter_training_matches_without_input_gradient_context():
    torch.manual_seed(42)
    args = kwargs(3)
    wrapped = build_itransformer(**args).train()
    config, _, _ = original_config(**args)
    reference = reference_original(config).train()
    reference.load_state_dict(wrapped.core.state_dict(), strict=True)
    x = torch.randn(4, 24, 3)
    target = torch.randn(4, 12)
    actual = wrapped(x)
    expected = reference(x, None, None, None).reshape(4, 12)
    torch.testing.assert_close(actual, expected, rtol=0, atol=0)
    F.mse_loss(actual, target).backward()
    F.mse_loss(expected, target).backward()
    for parameter, original in zip(wrapped.core.parameters(), reference.parameters()):
        torch.testing.assert_close(parameter.grad, original.grad, rtol=0, atol=0)


def test_original_input_gradient_bug_is_real_and_ported_compatibility_is_explicit():
    args = kwargs(2)
    config, _, _ = original_config(**args)
    original = reference_original(config)
    with pytest.raises(RuntimeError, match="inplace operation"):
        original(torch.randn(2, 24, 2, requires_grad=True), None, None, None).sum().backward()
    adapted = build_itransformer(**args)
    x = torch.randn(2, 24, 2, requires_grad=True)
    adapted(x).sum().backward()
    assert torch.isfinite(x.grad).all()
    assert "OUT_OF_PLACE_DIVISION_SAME_FORMULA" in adapted.model_metadata["normalization_compatibility"]


def test_inverted_embedding_attention_over_variates_and_time_projection_are_real():
    wrapped = build_itransformer(**kwargs(5)).eval()
    seen = {}
    def embedding_hook(_module, inputs, output):
        seen["embedding_input"] = tuple(inputs[0].shape)
        seen["embedding_output"] = tuple(output.shape)
    def attention_hook(_module, inputs, _output):
        seen["attention_query"] = tuple(inputs[0].shape)
    hooks = [wrapped.core.enc_embedding.register_forward_hook(embedding_hook),
             wrapped.core.encoder.attn_layers[0].attention.inner_attention.register_forward_hook(attention_hook)]
    try:
        output = wrapped(torch.randn(3, 24, 5))
    finally:
        for hook in hooks:hook.remove()
    assert seen["embedding_input"] == (3, 24, 5)
    assert seen["embedding_output"] == (3, 5, 8)
    assert seen["attention_query"] == (3, 5, 2, 4)
    assert wrapped.core.projector.in_features == 8
    assert wrapped.core.projector.out_features == 4
    assert output.shape == (3, 20)
    assert wrapped.model_metadata["output_native_step_offsets"] == [1, 10, 60, 4320]
    assert wrapped.model_metadata["pred_len_semantics"] == "COUNT_OF_SELECTED_HORIZON_SLOTS_NOT_CONTIGUOUS_NATIVE_STEPS"


def test_true_cpu_optimization_reduces_loss_and_weights_only_reload_matches():
    torch.manual_seed(20261209)
    args = kwargs(2, [1, 10, 60])
    wrapped = build_itransformer(**args).train()
    x = torch.randn(32, 24, 2)
    y = x[:, -1:, :].repeat(1, 3, 1).reshape(32, 6)
    optimizer = torch.optim.Adam(wrapped.parameters(), lr=0.01)
    with torch.no_grad():before = float(F.mse_loss(wrapped(x), y))
    for _ in range(20):
        optimizer.zero_grad()
        loss = F.mse_loss(wrapped(x), y)
        loss.backward()
        optimizer.step()
    wrapped.eval()
    with torch.no_grad():after = float(F.mse_loss(wrapped(x), y));expected = wrapped(x)
    assert after < before * 0.7
    assert next(wrapped.parameters()).device.type == "cpu"
    state = io.BytesIO()
    torch.save(wrapped.state_dict(), state)
    state.seek(0)
    reloaded = build_itransformer(**args).eval()
    reloaded.load_state_dict(torch.load(state, map_location="cpu", weights_only=True), strict=True)
    with torch.no_grad():torch.testing.assert_close(reloaded(x), expected, rtol=0, atol=0)


def test_historical_flatten_order_causal_normalization_and_batch_independence():
    torch.manual_seed(32)
    wrapped = build_itransformer(**kwargs(2)).eval()
    x = torch.randn(3, 24, 2)
    with torch.no_grad():
        prediction = wrapped(x)
        torch.testing.assert_close(wrapped(x.reshape(3, -1)), prediction, rtol=0, atol=0)
        # Another sample's distribution cannot alter normalization of sample zero.
        unrelated = x.clone(); unrelated[1:] += 5000
        torch.testing.assert_close(wrapped(unrelated)[0], prediction[0], rtol=0, atol=0)
        # Original per-window mean normalization and denormalization preserve a shift.
        torch.testing.assert_close(wrapped(x + 7.0), prediction + 7.0, rtol=1e-5, atol=1e-5)
    assert wrapped.model_metadata["future_covariates_used"] is False
    assert wrapped.model_metadata["timestamp_tokens_used"] is False


def test_single_variate_attention_is_degenerate_and_does_not_claim_spatial_analysis():
    wrapped = build_itransformer(**kwargs(1)).eval()
    wrapped.core.output_attention = True
    for layer in wrapped.core.encoder.attn_layers:
        layer.attention.inner_attention.output_attention = True
    with torch.no_grad():
        _, attention = wrapped.core(torch.randn(4, 24, 1), None, None, None)
    assert all(a.shape == (4, 2, 1, 1) for a in attention)
    assert all(torch.equal(a, torch.ones_like(a)) for a in attention)
    assert "NO_CROSS_VARIABLE_OR_SPATIAL" in wrapped.model_metadata["single_variate_limitation"]
    assert wrapped.model_metadata["spatial_geometry_used"] is False


def test_covariate_permutation_is_equivariant_not_time_token_attention():
    torch.manual_seed(11)
    wrapped = build_itransformer(**kwargs(5)).eval()
    x = torch.randn(2, 24, 5)
    permutation = [3, 0, 4, 1, 2]
    with torch.no_grad():
        baseline = wrapped(x).reshape(2, 4, 5)
        reordered = wrapped(x[:, :, permutation]).reshape(2, 4, 5)
    torch.testing.assert_close(reordered, baseline[:, :, permutation], rtol=1e-5, atol=1e-6)


@pytest.mark.parametrize("change", [
    {"horizons_minutes": [1, 1, 10, 60]}, {"horizons_minutes": [1, 10]},
    {"cadence_seconds": 300}, {"output_dimensions": 13},
    {"hidden_size": 9}, {"parameters": {"dropout": float("nan")}},
])
def test_incompatible_horizon_and_resource_contracts_are_rejected(change):
    with pytest.raises(ValueError):build_itransformer(**{**kwargs(), **change})


def test_nonfinite_or_future_augmented_shape_is_rejected():
    wrapped = build_itransformer(**kwargs()).eval()
    with pytest.raises(ValueError, match="nonfinite"):
        wrapped(torch.full((2, 24, 3), float("nan")))
    with pytest.raises(ValueError, match="historical windows"):
        wrapped(torch.randn(2, 25, 3))
    with pytest.raises(ValueError, match="width"):
        wrapped(torch.randn(2, 73))


@pytest.mark.parametrize("unknown", [{"alpha": 1.0}, {"n_head": 2}])
def test_unknown_model_parameter_keys_are_rejected_instead_of_silently_ignored(unknown):
    with pytest.raises(ValueError, match="Unknown iTransformer parameter keys"):
        build_itransformer(**{**kwargs(), "parameters": unknown})


def test_declared_common_training_and_model_options_can_share_parameter_dictionary():
    args = kwargs()
    args["parameters"] = dict(hidden_size=8, batch_size=32, patience=3, epochs=2,
                              n_heads=2, n_layers=1, d_ff=32, dropout=0.0, activation="relu")
    model = build_itransformer(**args)
    assert model.model_metadata["configuration"]["activation"] == "relu"
    assert model.model_metadata["configuration"]["d_ff"] == 32
    assert model(torch.randn(2, 24, 3)).shape == (2, 12)
