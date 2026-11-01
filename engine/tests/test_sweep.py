import json

import pytest

from engine.config.settings import paths
from engine.score.sweep import sweep


def test_insensitive_when_topk_unchanged():
    report = sweep("roughness_max_m", [15, 25, 50], lambda _p, _v: ["a", "b", "c"], top_k=2)
    assert report.insensitive
    assert report.jaccard_vs_base == [1.0, 1.0, 1.0]


def test_baseline_order_is_clipped_to_top_k():
    report = sweep("min_separation_km", [75, 100, 150], lambda _p, _v: ["a", "b", "c"],
                   top_k=2, base_top_k=["a", "b", "c", "d"])
    assert report.insensitive
    assert report.jaccard_vs_base == [1.0, 1.0, 1.0]


def test_real_sweep_base_values_have_jaccard_one():
    path = paths().out / "sweep.json"
    if not path.exists():
        pytest.skip("real integration sweep artifact is not present")
    report = json.loads(path.read_text(encoding="utf-8"))
    base_indices = {
        "slope_p90_max_deg": 2, "roughness_max_m": 2, "min_separation_km": 1,
        "ti_optimum_tiu": 1, "crism_mad_k": 1, "ice_depth": 0, "pad_slope_max_deg": 0,
    }
    for param, index in base_indices.items():
        row = next(item for item in report["sweeps"] if item["param"] == param)
        assert row["jaccard_vs_base"][index] == 1.0
