import numpy as np

from engine.ml.export import export_onnx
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
