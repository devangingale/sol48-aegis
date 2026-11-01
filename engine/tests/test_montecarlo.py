import numpy as np
import pytest

from engine.score.montecarlo import convergence_grid, run_mc, run_mc_grid


def test_run_mc_is_deterministic_and_renormalises_nan_variables():
    pcts = {
        "slope_p90_deg": np.array([1.0, 0.0, np.nan], dtype=np.float32),
        "roughness_m": np.array([0.0, 1.0, np.nan], dtype=np.float32),
        "insolation_wm2": np.array([np.nan, np.nan, np.nan], dtype=np.float32),
    }
    a = run_mc(pcts, "survivability", n_runs=80, seed=19)
    b = run_mc(pcts, "survivability", n_runs=80, seed=19)
    np.testing.assert_array_equal(a.mean_pct_rank, b.mean_pct_rank)
    assert a.mean_pct_rank.dtype == np.float32
    assert np.isfinite(a.mean_pct_rank[:2]).all()
    assert np.isnan(a.mean_pct_rank[2])


def test_run_mc_rejects_inconsistent_shapes_and_unknown_axis():
    with pytest.raises(ValueError, match="shape"):
        run_mc({"slope_p90_deg": np.ones(2), "roughness_m": np.ones(3)}, "survivability", 2)
    with pytest.raises(ValueError, match="axis"):
        run_mc({"slope_p90_deg": np.ones(2)}, "other", 2)


def test_run_mc_grid_returns_only_mean_percentile_rank():
    pcts = {"unit_diversity_zone": np.array([0.0, 0.5, 1.0], dtype=np.float32)}
    got = run_mc_grid(pcts, "science", n_runs=32, seed=7)
    assert isinstance(got, np.ndarray)
    assert got.shape == (3,) and got.dtype == np.float32
    np.testing.assert_allclose(got, [0.0, 50.0, 100.0])


def test_run_mc_averages_tied_scores():
    pcts = {"unit_diversity_zone": np.array([0.0, 0.0, 1.0], dtype=np.float32)}
    got = run_mc_grid(pcts, "science", n_runs=4, seed=7)
    np.testing.assert_allclose(got, [25.0, 25.0, 100.0])


def test_convergence_reports_p99_standard_error_for_independent_halves():
    pcts = {"unit_diversity_zone": np.linspace(0.0, 1.0, 120, dtype=np.float32)}
    se = convergence_grid(pcts, "science", n_runs=300, sample_size=100, seed=4)
    assert isinstance(se, float)
    assert 0.0 <= se <= 2.0


def test_convergence_grid_can_be_reproduced_with_seed():
    pcts = {"unit_diversity_zone": np.linspace(0.0, 1.0, 120, dtype=np.float32)}
    a = convergence_grid(pcts, "science", n_runs=300, sample_size=100, seed=4)
    b = convergence_grid(pcts, "science", n_runs=300, sample_size=100, seed=4)
    assert a == b
