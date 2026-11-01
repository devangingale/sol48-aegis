"""Great-circle geometry and fast global-grid candidate extraction."""
from __future__ import annotations

import numpy as np
from scipy.ndimage import maximum_filter

from data.prep.grid import GRID

R_MARS_KM = 3389.5


def haversine_km(lat1, lon1, lat2, lon2) -> float | np.ndarray:
    """Great-circle distance in km on Mars (R=3389.5 km), with longitude wrapping."""
    phi1 = np.radians(lat1)
    phi2 = np.radians(lat2)
    dphi = np.radians(np.asarray(lat2) - np.asarray(lat1))
    dlambda = np.radians((np.asarray(lon2) - np.asarray(lon1) + 180.0) % 360.0 - 180.0)
    a = np.sin(dphi / 2.0) ** 2 + np.cos(phi1) * np.cos(phi2) * np.sin(dlambda / 2.0) ** 2
    distance = R_MARS_KM * 2.0 * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))
    return float(distance) if np.ndim(distance) == 0 else distance


def extract_candidates(
    score: np.ndarray,
    passed: np.ndarray,
    min_sep_km: float,
    cap: int,
) -> list[tuple[int, int]]:
    """Greedily select separated score peaks from the screening grid.

    Eight-neighbour local maxima are computed in a vectorized pass (longitude
    wraps at 0/360 degrees). Only those peaks are sorted and visited by Python.
    """
    score = np.asarray(score)
    passed = np.asarray(passed, dtype=bool)
    if score.ndim != 2 or passed.shape != score.shape:
        raise ValueError("score and passed must be same-shape 2D arrays")
    if cap <= 0:
        return []

    valid = passed & np.isfinite(score)
    if not np.any(valid):
        return []

    # Neighbourhood includes adjacent rows but wraps only the longitude axis.
    masked_score = np.where(valid, score, -np.inf)
    neighborhood_max = maximum_filter(masked_score, size=3, mode=("nearest", "wrap"))
    peak_rows, peak_cols = np.where(valid & (masked_score == neighborhood_max))
    if peak_rows.size == 0:
        return []

    peak_scores = score[peak_rows, peak_cols]
    order = np.argsort(-peak_scores, kind="stable")
    peak_rows = peak_rows[order]
    peak_cols = peak_cols[order]
    peak_lats = GRID.lat_top - (peak_rows + 0.5) * GRID.res
    peak_lons = (GRID.lon_left + (peak_cols + 0.5) * GRID.res) % 360.0

    kept: list[tuple[int, int]] = []
    kept_lats: list[float] = []
    kept_lons: list[float] = []
    for index in range(len(order)):
        lat = float(peak_lats[index])
        lon = float(peak_lons[index])
        if kept:
            distances = haversine_km(kept_lats, kept_lons, lat, lon)
            if np.any(distances < min_sep_km):
                continue
        kept.append((int(peak_rows[index]), int(peak_cols[index])))
        kept_lats.append(lat)
        kept_lons.append(lon)
        if len(kept) >= cap:
            break
    return kept
