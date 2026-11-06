import numpy as np

from engine.ml.export import export_onnx
from engine.ml.__main__ import _ez_neighbor_indices, parity_sample
from engine.ml.pu import fit_pu


def test_random_forest_onnx_export_matches_sklearn_on_1000_rows(tmp_path):
    rng = np.random.default_rng(4)
    positives = rng.normal(1.5, 0.5, (40, 2)).astype(np.float32)
    unlabelled = rng.normal(0.0, 1.0, (500, 2)).astype(np.float32)
    model = fit_pu(positives, unlabelled, ("a", "b"), n_estimators=20, random_state=3)
    sample = rng.normal(size=(1000, 2)).astype(np.float32)

    parity = export_onnx(model, {"features": {}}, tmp_path / "model.onnx", sample)

    assert parity["passed"]
    assert parity["sample_count"] == 1000
    assert parity["max_abs_error"] <= 1e-5
    assert (tmp_path / "feature_spec.json").exists()
    import json
    spec = json.loads((tmp_path / "feature_spec.json").read_text())
    assert spec["ranking_field"] == "expert_likeness_rank"
    assert spec["display_field"] == "expert_likeness"
    assert "/c" in spec["probability_semantics"] or "/ c" in spec["postprocessing"]["display"]
    assert spec["postprocessing"]["ranking"].startswith("raw P(s=1|x)")
    assert parity["postprocessing_checked"]


def test_parity_sample_includes_positives_and_varied_grid_rows():
    values = np.arange(5000, dtype=np.float32).reshape(2500, 2)
    positive_rows = np.array([0, 2499])
    rows = parity_sample(values, positive_rows, sample_count=1000, seed=7)
    assert len(rows) == 1000
    assert set(positive_rows).issubset(set(rows))
    assert rows.min() == 0 and rows.max() == 2499


def test_ez_neighbor_buffer_contains_circular_r3_cells_and_wraps_longitude():
    cells = set(_ez_neighbor_indices([(5, 0)], (12, 12), radius=3))
    assert 5 * 12 + 11 in cells
    assert 5 * 12 + 3 in cells
    assert 2 * 12 + 0 in cells
    assert 1 * 12 + 0 not in cells
