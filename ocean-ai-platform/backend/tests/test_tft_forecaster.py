"""Synthetic architectural/causality checks, not actual-source accuracy receipts."""
import io
import json

import pytest
import torch
from torch import nn

from app.ml.tft_forecaster import (
    ARCHITECTURE, KNOWN_FEATURES, GatedResidualNetwork,
    InterpretableTemporalAttention, VariableSelectionNetwork, build_tft,
)


@pytest.fixture(autouse=True)
def bounded_cpu_threads():
    previous = torch.get_num_threads()
    torch.set_num_threads(1)
    yield
    torch.set_num_threads(previous)


def model(dimensions=1, horizons=(1, 10, 60), *, parameters=None, lookback=12, **metadata):
    config = {"horizons_minutes": list(horizons), "cadence_seconds": 60, **metadata}
    return build_tft(dimensions, dimensions * len(horizons), 8, lookback,
                     {"n_heads": 2, **(parameters or {})}, config)


@pytest.mark.parametrize("dimensions", [1, 2])
def test_scalar_and_vector_horizon_major_shape_and_actual_selection_weights(dimensions):
    torch.manual_seed(11)
    net = model(dimensions).eval()
    x = torch.randn(5, 12, dimensions)
    prediction, explanation = net.forward_with_diagnostics(x)
    assert prediction.shape == (5, 3 * dimensions)
    assert torch.isfinite(prediction).all()
    torch.testing.assert_close(net(x.flatten(1)), prediction, rtol=0, atol=0)
    assert explanation["historical_variable_weights"].shape == (5, 12, dimensions + len(KNOWN_FEATURES))
    assert explanation["future_variable_weights"].shape == (5, 3, len(KNOWN_FEATURES))
    torch.testing.assert_close(explanation["historical_variable_weights"].sum(-1), torch.ones(5, 12))
    torch.testing.assert_close(explanation["future_variable_weights"].sum(-1), torch.ones(5, 3))
    assert explanation["static_variable_weights"] is None
    assert net.model_metadata["covariates"]["single_observed_variable_degenerate"] is (dimensions == 1)
    assert net.model_metadata["covariates"]["static_dimensions"] == 0
    assert len([module for module in net.modules() if isinstance(module, nn.LSTM)]) == 2
    assert isinstance(net.historical_selection, VariableSelectionNetwork)
    assert isinstance(net.static_enrichment, GatedResidualNetwork)
    assert not any(isinstance(module, nn.Transformer) for module in net.modules())


def test_irregular_actual_horizon_minutes_and_intervals_are_inputs_not_ordinal_positions():
    net = model(2, (1, 10, 60)).eval()
    torch.testing.assert_close(net.future_known_features[:, 0] * 1440, torch.tensor([1., 10., 60.]))
    torch.testing.assert_close(net.future_known_features[:, 2] * 1440, torch.tensor([1., 9., 50.]))
    torch.testing.assert_close(net.future_known_features[:, 3], torch.ones(3))
    torch.testing.assert_close(net.past_known_features[:, 0] * 1440, torch.arange(-11., 1.))
    with torch.no_grad():
        net.point_head.weight.zero_()
        net.point_head.bias.copy_(torch.tensor([3., -7.]))
    # The exact channel sequence repeats for each explicitly declared horizon.
    torch.testing.assert_close(net(torch.randn(4, 12, 2)), torch.tensor([[3., -7.] * 3] * 4))
    metadata = json.loads(json.dumps(net.model_metadata))
    assert metadata["architecture"] == ARCHITECTURE
    assert metadata["horizons_minutes"] == [1, 10, 60]
    assert metadata["loss_head"] == "POINT_HEAD_FOR_EXTERNAL_MSE_NOT_ORIGINAL_QUANTILE_LOSS"
    assert metadata["covariates"]["absolute_clock_used"] is False
    assert metadata["covariates"]["external_future_covariates_used"] is False


@pytest.mark.parametrize("config,parameters,match", [
    ({"cadence_seconds": 60}, {}, "horizons_minutes"),
    ({"horizons_minutes": [1, 10, 60]}, {}, "cadence_seconds"),
    ({"horizons_minutes": [1, 10], "cadence_seconds": 60}, {}, "dimensions"),
    ({"horizons_minutes": [1, 1, 60], "cadence_seconds": 60}, {}, "unique"),
    ({"horizons_minutes": [1, 60, 10], "cadence_seconds": 60}, {}, "increasing"),
    ({"horizons_minutes": [True, 10, 60], "cadence_seconds": 60}, {}, "positive"),
    ({"horizons_minutes": [1, 10, 60], "cadence_seconds": 300}, {}, "cadence multiple"),
    ({"horizons_minutes": [1, 10, 60], "cadence_seconds": float("nan")}, {}, "cadence_seconds"),
    ({"horizons_minutes": [1, 10, 60], "cadence_seconds": 60}, {"n_heads": 3}, "divisible"),
    ({"horizons_minutes": [1, 10, 60], "cadence_seconds": 60}, {"dropout": float("nan")}, "dropout"),
])
def test_rejects_missing_or_misaligned_horizon_contract(config, parameters, match):
    with pytest.raises(ValueError, match=match):
        build_tft(1, 3, 8, 12, parameters, config)


@pytest.mark.parametrize("unsupported", ["num_heads", "n_layers", "future_observations", "horizons_minutes", "random_typo"])
def test_unknown_parameters_cannot_silently_fall_back_to_a_different_model(unsupported):
    with pytest.raises(ValueError, match="Unsupported TFT parameters"):
        model(parameters={unsupported: 2})


def test_common_training_parameters_are_explicitly_accepted_but_not_refitted_by_the_module():
    net = model(parameters={"hidden_size": 8, "batch_size": 32, "patience": 3, "epochs": 2})
    assert net(torch.randn(2, 12, 1)).shape == (2, 3)
    assert not hasattr(net, "x_mean") and not hasattr(net, "y_scale")
    with pytest.raises(ValueError, match="differs from the factory"):
        model(parameters={"hidden_size": 12})


def test_shared_value_mean_head_attention_and_causal_mask():
    torch.manual_seed(23)
    layer = InterpretableTemporalAttention(8, heads=2).eval()
    values = torch.randn(3, 9, 8)
    original, weights = layer(values)
    assert layer.shared_value.out_features == 4
    shared = layer.shared_value(values).unsqueeze(1)
    reference = layer.projection((weights @ shared).mean(dim=1))
    torch.testing.assert_close(original, reference, rtol=0, atol=0)
    assert torch.count_nonzero(torch.triu(weights, diagonal=1)) == 0
    torch.testing.assert_close(weights.sum(-1), torch.ones(3, 2, 9))
    changed = values.clone()
    changed[:, 5:] += 100 * torch.randn_like(changed[:, 5:])
    perturbed, _ = layer(changed)
    torch.testing.assert_close(perturbed[:, :5], original[:, :5], rtol=0, atol=0)


def test_full_tft_earlier_horizon_cannot_use_later_decoder_features_or_gradients():
    torch.manual_seed(29)
    net = model().eval()
    x = torch.randn(4, 12, 1)
    net.future_known_features.requires_grad_(True)
    before = net(x)
    before[:, 0].sum().backward()
    assert net.future_known_features.grad is not None
    assert torch.count_nonzero(net.future_known_features.grad[1:]) == 0
    assert torch.count_nonzero(net.future_known_features.grad[0]) > 0
    with torch.no_grad():
        net.future_known_features[1:] += 200.0
    after = net(x)
    torch.testing.assert_close(before[:, 0], after[:, 0], rtol=1e-7, atol=1e-7)
    assert not torch.allclose(before[:, 1:], after[:, 1:])
    with pytest.raises(TypeError):
        net(x, future_targets=torch.ones(4, 3))
    with pytest.raises(TypeError):
        net(x, future_observations=torch.ones(4, 3, 1))


def test_padding_is_excluded_from_lstm_attention_and_selection_without_imputation():
    torch.manual_seed(31)
    net = model().eval()
    x = torch.randn(2, 12, 1)
    past_mask = torch.zeros(2, 12, dtype=torch.bool)
    past_mask[0, :3] = True
    past_mask[1, [0, 4, 7]] = True
    future_mask = torch.tensor([[False, True, False], [False, True, False]])
    original, explanation = net.forward_with_diagnostics(x, past_padding_mask=past_mask, future_padding_mask=future_mask)
    changed = x.clone()
    changed[past_mask] = float("nan")
    replay = net(changed, past_padding_mask=past_mask, future_padding_mask=future_mask)
    torch.testing.assert_close(original, replay, rtol=0, atol=0)
    assert torch.isfinite(replay).all()
    assert torch.count_nonzero(replay[:, 1]) == 0
    mask = explanation["padding_mask"]
    attention = explanation["attention"]
    assert torch.count_nonzero(attention.masked_select(mask[:, None, :, None])) == 0
    assert torch.count_nonzero(attention.masked_select(mask[:, None, None, :])) == 0
    assert torch.count_nonzero(explanation["historical_variable_weights"].masked_select(past_mask.unsqueeze(-1))) == 0
    with pytest.raises(ValueError, match="finite"):
        net(changed)
    with pytest.raises(ValueError, match="every token"):
        net(x, past_padding_mask=torch.ones_like(past_mask))
    with pytest.raises(ValueError, match="boolean"):
        net(x, past_padding_mask=past_mask.float())


def test_explicit_static_inputs_condition_tft_and_absent_metadata_is_not_invented():
    torch.manual_seed(37)
    x = torch.randn(3, 12, 1)
    net = model(parameters={"static_dimensions": 2}).eval()
    with pytest.raises(ValueError, match="static_features"):
        net(x)
    static = torch.tensor([[1., 0.], [0., 1.], [1., 1.]])
    result, explanation = net.forward_with_diagnostics(x, static)
    assert explanation["static_variable_weights"].shape == (3, 2)
    torch.testing.assert_close(explanation["static_variable_weights"].sum(-1), torch.ones(3))
    assert not torch.allclose(result, net(x, static + 10))
    with pytest.raises(ValueError, match="No source static"):
        model().eval()(x, static)
    assert model().model_metadata["covariates"]["static_policy"] == "NO_SOURCE_STATIC_COVARIATES_ZERO_INPUT_LEARNED_CONSTANT_CONTEXT"


def test_real_backpropagation_reduces_point_loss_with_finite_gradients():
    torch.manual_seed(41)
    net = model(horizons=(1, 3), lookback=8)
    x = torch.randn(12, 8, 1)
    target = torch.cat([x[:, -1] * .6 + .2, x[:, -1] * .3 - .1], dim=1)
    optimizer = torch.optim.Adam(net.parameters(), lr=.01)
    initial = float(nn.functional.mse_loss(net(x), target).detach())
    for _ in range(40):
        optimizer.zero_grad(set_to_none=True)
        loss = nn.functional.mse_loss(net(x), target)
        assert torch.isfinite(loss)
        loss.backward()
        assert all(parameter.grad is not None and torch.isfinite(parameter.grad).all() for parameter in net.parameters())
        torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
        optimizer.step()
    final = float(nn.functional.mse_loss(net(x), target).detach())
    assert final < initial * .5


def test_state_dict_reload_is_deterministic_and_rejects_changed_horizon_contract():
    torch.manual_seed(43)
    original = model(2).eval()
    x = torch.randn(4, 12, 2)
    predicted = original(x)
    binary = io.BytesIO()
    torch.save(original.state_dict(), binary)
    state = torch.load(io.BytesIO(binary.getvalue()), weights_only=True)
    torch.manual_seed(47)
    restored = model(2).eval()
    restored.load_state_dict(state)
    torch.testing.assert_close(restored(x), predicted, rtol=0, atol=0)
    assert restored.model_metadata == original.model_metadata
    altered = model(2, horizons=(1, 11, 60)).eval()
    with pytest.raises(ValueError, match="artifact architecture/cadence/horizon"):
        altered.load_state_dict(state)


@pytest.mark.parametrize("shape", [(2, 11, 1), (2, 12, 2), (2, 13), (0, 12, 1)])
def test_invalid_lag_shapes_do_not_silently_relabel_inputs(shape):
    with pytest.raises(ValueError, match="past lag tensor"):
        model().eval()(torch.zeros(*shape))
