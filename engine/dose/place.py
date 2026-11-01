"""Pressure-scaled Gale dose estimate."""
import numpy as np


def dose_at(z_m, d0, kappa, p0, z0, H, p_valid):
    """Return dose (µGy/day) and whether pressure lies outside the calibrated envelope."""
    z = np.asarray(z_m, dtype=float)
    p = p0 * np.exp(-(z - z0) / H)
    dose = d0 + kappa * (p - p0)
    outside = (p < p_valid[0]) | (p > p_valid[1])
    if np.ndim(z_m) == 0:
        return float(dose), bool(outside)
    return dose, outside
