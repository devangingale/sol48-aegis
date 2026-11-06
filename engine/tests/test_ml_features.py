import numpy as np

from engine.ml.features import build_feature_matrix


def test_feature_matrix_uses_grid_variables_percentiles_and_pass_mask():
    layers = {
        "elevation_m": np.array([[0.0, 10.0], [20.0, 30.0]], dtype=np.float32),
        "unit_diversity_zone": np.array([[1.0, 4.0], [2.0, 3.0]], dtype=np.float32),
    }
    passed = np.array([[True, False], [True, True]])

    result = build_feature_matrix(layers, passed)

    assert result.names == ("elevation_m", "unit_diversity_zone")
    assert result.flat_indices.tolist() == [0, 2, 3]
    np.testing.assert_allclose(result.values[:, 0], [1.0, 0.5, 0.0])
    np.testing.assert_allclose(result.values[:, 1], [0.0, 0.5, 1.0])
    assert result.tables["elevation_m"]["higher_is_better"] is False


def test_feature_matrix_imputes_missing_grid_values_without_admitting_vetoed_cells():
    layers = {"elevation_m": np.array([[1.0, np.nan, 3.0]])}
    passed = np.array([[True, True, False]])

    result = build_feature_matrix(layers, passed)

    assert result.flat_indices.tolist() == [0, 1]
    np.testing.assert_allclose(result.values[:, 0], [0.5, 0.5])
