"""Vector bias semantics: magnitude errors and cancelling signed errors differ."""
import numpy as np
import pytest

from app.ml.comparison_runner import ComparisonBlocked
from app.ml.typed_adapters import typed_metrics


def test_opposite_component_errors_cancel_bias_without_hiding_absolute_error():
    result = typed_metrics(np.zeros((2, 2)), [[1., 0.], [-1., 0.]], "VECTOR_UV")
    assert result["u_bias"] == result["v_bias"] == result["vector_bias_norm"] == 0.
    assert result["mae"] == result["rmse"] == result["mean_vector_error_norm"] == 1.
    assert result["bias"] == result["legacy_bias_mean_vector_error_norm"] == 1.
    assert result["bias_definition"] == "LEGACY_MEAN_VECTOR_ERROR_NORM_NOT_SIGNED_COMPONENT_BIAS"
    assert result["metric_semantics_version"] == "VECTOR_UV_ERROR_METRICS_2"


def test_systematic_bias_retains_signed_uv_components_and_norm():
    actual = np.asarray([[10., -20.], [30., 40.], [-5., 6.]])
    result = typed_metrics(actual, actual + [-3., 4.], "VECTOR_UV")
    assert result["u_bias"] == -3.
    assert result["v_bias"] == 4.
    assert result["vector_bias_norm"] == result["mean_vector_error_norm"] == 5.
    assert result["u_rmse"] == 3.
    assert result["v_rmse"] == 4.


def test_vector_norm_metrics_are_rotation_invariant_component_bias_rotates():
    actual = np.asarray([[1., 2.], [3., -1.], [7., 5.]])
    predicted = actual + np.asarray([[3., 0.], [-1., 2.], [4., -1.]])
    rotation = np.asarray([[0., -1.], [1., 0.]])
    original = typed_metrics(actual, predicted, "VECTOR_UV")
    rotated = typed_metrics(actual @ rotation.T, predicted @ rotation.T, "VECTOR_UV")
    for field in ("mae", "rmse", "bias", "mean_vector_error_norm", "vector_bias_norm"):
        assert rotated[field] == pytest.approx(original[field], rel=1e-14, abs=1e-14)
    assert rotated["u_bias"] == pytest.approx(-original["v_bias"])
    assert rotated["v_bias"] == pytest.approx(original["u_bias"])


def test_existing_vector_mae_rmse_and_legacy_bias_definitions_are_unchanged():
    actual = np.asarray([[1., 5.], [7., 9.], [-3., 2.]])
    predicted = np.asarray([[4., 1.], [8., 11.], [-1., 1.]])
    norms = np.linalg.norm(predicted - actual, axis=1)
    result = typed_metrics(actual, predicted, "VECTOR_UV")
    assert result["mae"] == result["bias"] == float(norms.mean())
    assert result["rmse"] == float(np.sqrt(np.mean(norms ** 2)))
    assert result["sample_count"] == 3 and result["coverage"] == 1.
    assert result["vector_bias_norm"] <= result["mean_vector_error_norm"]


@pytest.mark.parametrize("actual,predicted", [([], []), ([[1.]], [[2.]]),
                         ([[1., 2., 3.]], [[4., 5., 6.]]),
                         ([[[1., 2.]]], [[[3., 4.]]])])
def test_vector_metrics_reject_empty_or_non_uv_pairs(actual, predicted):
    with pytest.raises(ComparisonBlocked, match="VECTOR_METRICS_REQUIRE_NONEMPTY_UV_PAIRS"):
        typed_metrics(actual, predicted, "VECTOR_UV")


def test_scalar_and_wrapped_direction_metrics_keep_existing_signed_bias():
    scalar = typed_metrics([[1.], [3.]], [[2.], [1.]], "SCALAR")
    assert scalar["bias"] == -.5
    assert scalar["mae"] == 1.5
    assert "metric_semantics_version" not in scalar
    angles = np.radians([359., 1.])
    actual = np.column_stack([np.cos(angles), np.sin(angles)])
    angles = np.radians([1., 359.])
    predicted = np.column_stack([np.cos(angles), np.sin(angles)])
    circular = typed_metrics(actual, predicted, "CIRCULAR_DEGREES")
    assert circular["bias"] == pytest.approx(0., abs=1e-12)
    assert circular["mae"] == pytest.approx(2.)
    assert "u_bias" not in circular
