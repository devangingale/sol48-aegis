import numpy as np
import pytest

from engine.config.settings import load_settings, value
from engine.score.montecarlo import _rank_pct, convergence_grid, run_mc, run_mc_grid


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
    assert a.p_top_k[2] == 0.0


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


def test_rank_pct_skips_full_rank_array_when_not_requested():
    pct, ranks = _rank_pct(np.array([0.0, 1.0], dtype=np.float32), track_ranks=False)
    np.testing.assert_allclose(pct, [0.0, 100.0])
    assert ranks is None


def test_run_mc_clamps_top_k_to_items_with_finite_scores():
    pcts = {
        "slope_p90_deg": np.array([0.9, 0.8, np.nan, np.nan, np.nan], dtype=np.float32),
    }
    got = run_mc(pcts, "survivability", n_runs=8, top_k=4, seed=3)
    assert np.isfinite(got.mean_pct_rank[:2]).all()
    assert np.isnan(got.mean_pct_rank[2:]).all()
    assert np.array_equal(got.p_top_k[2:], np.zeros(3, dtype=np.float32))


def test_dominant_item_ranks_first():
    pcts = {
        "slope_p90_deg": np.array([1.0, 0.4, 0.2, 0.0], dtype=np.float32),
        "roughness_m": np.array([1.0, 0.4, 0.2, 0.0], dtype=np.float32),
        "insolation_wm2": np.array([1.0, 0.4, 0.2, 0.0], dtype=np.float32),
    }
    result = run_mc(pcts, "survivability", n_runs=40, top_k=1, seed=11)
    assert result.mean_pct_rank[0] == 100.0
    assert result.p_top_k[0] == 1.0


def test_symmetric_items_tie():
    pcts = {
        "slope_p90_deg": np.array([1.0, 1.0, 0.0], dtype=np.float32),
        "roughness_m": np.array([1.0, 1.0, 0.0], dtype=np.float32),
    }
    result = run_mc(pcts, "survivability", n_runs=20, top_k=2, seed=5)
    assert result.mean_pct_rank[0] == result.mean_pct_rank[1]
    assert result.p_top_k[0] == result.p_top_k[1] == 1.0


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


def test_convergence():
    base = np.linspace(0.0, 1.0, 128, dtype=np.float32)
    noise = np.random.default_rng(1)
    pcts = {
        "slope_p90_deg": base,
        "roughness_m": np.clip(base + 0.02 * noise.normal(size=base.size), 0.0, 1.0).astype(np.float32),
        "insolation_wm2": np.clip(base + 0.02 * noise.normal(size=base.size), 0.0, 1.0).astype(np.float32),
        "dust_mean": np.clip(base + 0.02 * noise.normal(size=base.size), 0.0, 1.0).astype(np.float32),
    }
    a = run_mc_grid(pcts, "survivability", n_runs=5_000, seed=17)
    b = run_mc_grid(pcts, "survivability", n_runs=10_000, seed=29)
    max_difference = float(np.nanmax(np.abs(a - b)))
    assert max_difference <= value(load_settings(), "mc_tolerance")
