"""Regional safety vetoes for the global screening grid."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from engine.config.settings import require, value


@dataclass(frozen=True)
class Rule:
    name: str
    layer: str
    op: str
    setting_key: str


# Bit positions are stable output and intentionally exclude habitat-pad checks.
RULES = (
    Rule("latitude", "latitude", "<=", "lat_max_deg"),
    Rule("elevation", "elevation_m", "<", "elev_max_m"),
    Rule("slope_p90_463m", "slope_p90_deg", "<=", "slope_p90_max_deg"),
    Rule("roughness", "roughness_m", "<=", "roughness_max_m"),
)


def _setting(settings: dict, key: str) -> float:
    item = settings[key]
    return float(item.value if hasattr(item, "value") else item)


def apply_vetoes(layers: dict[str, np.ndarray], s: dict) -> tuple[np.ndarray, np.ndarray]:
    """Return (pass mask, uint16 failure bits) for latitude/elevation/slope/roughness."""
    require(s, *(rule.setting_key for rule in RULES))
    required = ("elevation_m", "slope_p90_deg", "roughness_m")
    missing = [name for name in required if name not in layers]
    if missing:
        raise ValueError("Missing veto layers: " + ", ".join(missing))

    elev = np.asarray(layers["elevation_m"])
    slope = np.asarray(layers["slope_p90_deg"])
    rough = np.asarray(layers["roughness_m"])
    if elev.ndim != 2 or slope.shape != elev.shape or rough.shape != elev.shape:
        raise ValueError("Veto layers must have the same two-dimensional shape")

    latitude = layers.get("latitude")
    if latitude is None:
        from data.prep.grid import GRID

        row_lats = GRID.lat_top - (np.arange(elev.shape[0], dtype=np.float32) + 0.5) * GRID.res
        latitude = np.broadcast_to(row_lats[:, None], elev.shape)
    else:
        latitude = np.asarray(latitude)
        if latitude.shape != elev.shape:
            raise ValueError("latitude layer must match the veto layer shape")

    checks = (
        np.isfinite(latitude) & (np.abs(latitude) <= _setting(s, "lat_max_deg")),
        np.isfinite(elev) & (elev < _setting(s, "elev_max_m")),
        np.isfinite(slope) & (slope <= _setting(s, "slope_p90_max_deg")),
        np.isfinite(rough) & (rough <= _setting(s, "roughness_max_m")),
    )
    fail_bits = np.zeros(elev.shape, dtype=np.uint16)
    for bit, passed_rule in enumerate(checks):
        fail_bits |= (~passed_rule).astype(np.uint16) << bit
    return fail_bits == 0, fail_bits


def reason_at(fail_bits_value: int, values: dict[str, float], s: dict) -> str:
    """Format every regional veto failure for one cell."""
    if fail_bits_value == 0:
        return ""
    require(s, *(rule.setting_key for rule in RULES))
    reasons: list[str] = []
    for bit, rule in enumerate(RULES):
        if not fail_bits_value & (1 << bit):
            continue
        raw = values.get(rule.layer)
        if raw is None or not np.isfinite(raw):
            reasons.append(f"{rule.name} no_data")
            continue
        val = float(raw)
        threshold = _setting(s, rule.setting_key)
        if rule.name == "latitude":
            reasons.append(f"latitude {abs(val):.1f}° > {threshold:.0f}°")
        elif rule.name == "elevation":
            reasons.append(f"elevation {val:.0f} m >= {threshold:.0f} m")
        elif rule.name == "slope_p90_463m":
            reasons.append(f"slope_p90_463m {val:.1f}° > {threshold:.0f}°")
        else:
            reasons.append(f"roughness {val:.1f} m > {threshold:.0f} m")
    return "; ".join(reasons)
