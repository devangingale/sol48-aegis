import numpy as np

from engine.score.normalise import VARIABLES, percentile


def test_percentile_flips_lower_is_better_and_ignores_nan():
    values = np.array([3.0, 1.0, 2.0, np.nan], dtype=np.float32)
    valid = np.array([True, True, True, True])
    higher = percentile(values, valid, higher_is_better=True)
    lower = percentile(values, valid, higher_is_better=False)
    np.testing.assert_allclose(higher[:3], [1.0, 0.0, 0.5])
    np.testing.assert_allclose(lower[:3], [0.0, 1.0, 0.5])
    assert np.isnan(higher[3]) and np.isnan(lower[3])
    assert higher.dtype == np.float32


def test_percentile_ties_and_single_valid_cell():
    ties = percentile(np.array([2.0, 2.0, 8.0]), np.ones(3, bool), True)
    np.testing.assert_allclose(ties, [0.25, 0.25, 1.0])
    one = percentile(np.array([8.0, np.nan]), np.array([True, True]), False)
    np.testing.assert_allclose(one[0], 0.5)
    assert np.isnan(one[1])


def test_variables_use_rev5_climate_group_and_omit_dust_p95():
    climate = {k for k, spec in VARIABLES.items() if spec.group == "climate"}
    assert climate == {"dust_mean", "storm_frac"}
    assert "dust_p95" not in VARIABLES
