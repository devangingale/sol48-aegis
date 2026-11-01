"""ONNX export and parity verification for the fitted RF label model."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from skl2onnx import convert_sklearn
from skl2onnx.common.data_types import FloatTensorType


def export_onnx(model, feature_spec: dict, path: Path, sample: np.ndarray) -> dict:
    """Export RF P(s=1|x), attach feature/c metadata, and verify 1,000 rows."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    initial_type = [("features", FloatTensorType([None, len(model.feature_names)]))]
    fallback_used = False
    try:
        converted = convert_sklearn(model.estimator, initial_types=initial_type,
                                    options={id(model.estimator): {"zipmap": False}}, target_opset=17)
    except Exception:
        from .pu import fallback_to_convertible_tree
        model = fallback_to_convertible_tree(model)
        fallback_used = True
        converted = convert_sklearn(model.estimator, initial_types=initial_type,
                                    options={id(model.estimator): {"zipmap": False}}, target_opset=17)
    path.write_bytes(converted.SerializeToString())
    spec = dict(feature_spec)
    spec.update({"feature_names": list(model.feature_names), "c": model.c,
                 "probability_semantics": "ONNX outputs P(s=1|x); divide by c and clip to [0,1] for P(y=1|x)."})
    path.with_name("feature_spec.json").write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")

    import onnxruntime as ort
    session = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
    check = np.asarray(sample[:1000], dtype=np.float32)
    if check.shape[0] != 1000:
        raise ValueError("ONNX parity check requires 1,000 sample cells")
    outputs = session.run(None, {session.get_inputs()[0].name: check})
    probability_outputs = [np.asarray(output) for output in outputs
                           if np.asarray(output).ndim == 2 and np.asarray(output).shape[1] == 2]
    if not probability_outputs:
        raise RuntimeError("ONNX model did not expose a two-class probability output")
    actual = probability_outputs[0][:, 1]
    from .pu import corrected_probability
    actual_corrected = corrected_probability(np.asarray(actual).reshape(-1), model.c)
    expected = model.predict(check)
    error = np.abs(actual_corrected - expected)
    maximum = float(error.max(initial=0.0))
    result = {"sample_count": 1000, "max_abs_error": maximum,
              "mean_abs_error": float(error.mean()), "tolerance": 1e-5,
              "passed": bool(maximum <= 1e-5), "fallback_used": fallback_used,
              "model": type(model.estimator).__name__}
    if not result["passed"]:
        raise AssertionError(f"ONNX parity failed: max error {maximum:.8g} > 1e-5")
    return result
