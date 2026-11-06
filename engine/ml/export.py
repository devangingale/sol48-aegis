"""ONNX export and parity verification for the fitted RF label model."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import onnx
from onnx import helper, TensorProto
from skl2onnx import convert_sklearn
from skl2onnx.common.data_types import FloatTensorType


def _apply_odds_correction_to_onnx(model_proto: onnx.ModelProto, odds_ratio: float) -> onnx.ModelProto:
    """Append odds correction nodes so ONNX outputs P(s=1|x) directly."""
    if abs(odds_ratio - 1.0) < 1e-12:
        return model_proto

    graph = model_proto.graph
    for node in graph.node:
        for idx, out_name in enumerate(node.output):
            if out_name == "probabilities":
                node.output[idx] = "probabilities_raw"

    ratio = float(odds_ratio)
    ratio_minus_1 = float(ratio - 1.0)

    c_ratio = helper.make_node("Constant", [], ["c_ratio"],
                               value=helper.make_tensor("c_ratio_val", TensorProto.FLOAT, [], [ratio]))
    c_ratio_m1 = helper.make_node("Constant", [], ["c_ratio_m1"],
                                  value=helper.make_tensor("c_ratio_m1_val", TensorProto.FLOAT, [], [ratio_minus_1]))
    c_one = helper.make_node("Constant", [], ["c_one"],
                             value=helper.make_tensor("c_one_val", TensorProto.FLOAT, [], [1.0]))
    c_one_idx = helper.make_node("Constant", [], ["c_one_idx"],
                                 value=helper.make_tensor("c_one_idx_val", TensorProto.INT64, [1], [1]))

    gather_p = helper.make_node("Gather", ["probabilities_raw", "c_one_idx"], ["p_col"], axis=1)
    node_num = helper.make_node("Mul", ["p_col", "c_ratio"], ["num"])
    node_term = helper.make_node("Mul", ["p_col", "c_ratio_m1"], ["term"])
    node_den = helper.make_node("Add", ["c_one", "term"], ["den"])
    node_div = helper.make_node("Div", ["num", "den"], ["p_corr"])
    node_p0 = helper.make_node("Sub", ["c_one", "p_corr"], ["p0_corr"])
    node_concat = helper.make_node("Concat", ["p0_corr", "p_corr"], ["probabilities"], axis=1)

    graph.node.extend([c_ratio, c_ratio_m1, c_one, c_one_idx, gather_p, node_num, node_term, node_den, node_div, node_p0, node_concat])
    onnx.checker.check_model(model_proto)
    return model_proto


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

    odds_ratio = float(getattr(model, "odds_ratio", 1.0))
    converted = _apply_odds_correction_to_onnx(converted, odds_ratio)

    path.write_bytes(converted.SerializeToString())
    spec = dict(feature_spec)
    spec.update({"feature_names": list(model.feature_names), "c": model.c,
                 "odds_ratio": odds_ratio,
                 "probability_semantics": "ONNX outputs P(s=1|x). Rank by expert_likeness_rank=P(s=1|x), equivalent in order to P(s=1|x)/c; compute expert_likeness=clip(P(s=1|x)/c, 0, 1) for display.",
                 "ranking_field": "expert_likeness_rank",
                 "display_field": "expert_likeness",
                 "postprocessing": {"ranking": "raw P(s=1|x), equivalent ordering to P(s=1|x) / c",
                                    "display": "clip(P(s=1|x) / c, 0, 1)"}})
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
    actual_rank = np.asarray(actual).reshape(-1)
    actual_display = corrected_probability(np.asarray(actual).reshape(-1), model.c)
    expected_rank = model.predict_rank(check)
    expected_display = model.predict(check)
    error = np.maximum(np.abs(actual_rank - expected_rank),
                       np.abs(actual_display - expected_display))
    maximum = float(error.max(initial=0.0))
    result = {"sample_count": 1000, "max_abs_error": maximum,
              "mean_abs_error": float(error.mean()), "tolerance": 1e-5,
              "postprocessing_checked": True,
              "passed": bool(maximum <= 1e-5), "fallback_used": fallback_used,
              "model": type(model.estimator).__name__}
    if not result["passed"]:
        raise AssertionError(f"ONNX parity failed: max error {maximum:.8g} > 1e-5")
    return result
