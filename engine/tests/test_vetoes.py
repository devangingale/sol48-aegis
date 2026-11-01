import numpy as np

from engine.config.settings import load_settings, value
from engine.screen.vetoes import RULES, apply_vetoes, reason_at


def test_vetoes_apply_four_regional_rules_without_shelter_space():
    assert [r.name for r in RULES] == ["latitude", "elevation", "slope_p90_463m", "roughness"]
    settings = load_settings()
    layers = {
        "latitude": np.array([[0.0, 50.1, 0.0, 0.0]]),
        "elevation_m": np.array([[0.0, 0.0, value(settings, "elev_max_m"), 0.0]]),
        "slope_p90_deg": np.array([[8.0, 1.0, 1.0, np.nan]]),
        "roughness_m": np.array([[value(settings, "roughness_max_m"), 0.0, 0.0, 0.0]]),
    }
    passed, fail_bits = apply_vetoes(layers, settings)
    assert passed.dtype == np.bool_
    assert passed.tolist() == [[True, False, False, False]]
    assert fail_bits.tolist()[0][1] & 1
    assert fail_bits.tolist()[0][2] & 2
    assert fail_bits.tolist()[0][3] & 4


def test_reason_at_names_each_failure_and_no_data():
    settings = load_settings()
    reason = reason_at(1 | 4, {"latitude": 55.0, "slope_p90_deg": np.nan}, settings)
    assert "latitude 55.0" in reason
    assert "slope_p90_463m no_data" in reason


def test_roughness_above_limit_fails_roughness_veto():
    settings = load_settings()
    limit = value(settings, "roughness_max_m")
    layers = {
        "latitude": np.array([[0.0, 0.0]]),
        "elevation_m": np.array([[0.0, 0.0]]),
        "slope_p90_deg": np.array([[0.0, 0.0]]),
        "roughness_m": np.array([[limit, limit + 0.1]]),
    }
    passed, fail_bits = apply_vetoes(layers, settings)
    assert passed.tolist() == [[True, False]]
    assert fail_bits[0, 0] == 0
    assert fail_bits[0, 1] == 1 << 3
