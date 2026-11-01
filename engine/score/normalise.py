"""Percentile normalisation for survivability and science inputs."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np
from scipy.stats import rankdata


@dataclass(frozen=True)
class VarSpec:
    layer: str
    group: str
    higher_is_better: bool
    axis: Literal["survivability", "science"]


VARIABLES: dict[str, VarSpec] = {
    "slope_p90_deg": VarSpec("slope_p90_deg", "terrain", False, "survivability"),
    "roughness_m": VarSpec("roughness_m", "terrain", False, "survivability"),
    "elevation_m": VarSpec("elevation_m", "terrain", False, "survivability"),
    "ti_dev": VarSpec("ti_dev", "terrain", False, "survivability"),
    "dust_mean": VarSpec("dust_mean", "climate", False, "survivability"),
    "storm_frac": VarSpec("storm_frac", "climate", False, "survivability"),
    "insolation_wm2": VarSpec("insolation_wm2", "solar", True, "survivability"),
    "dose_ugy_day": VarSpec("dose_ugy_day", "protection", False, "survivability"),
    "crustal_b_nt": VarSpec("crustal_b_nt", "protection", True, "survivability"),
    "ice_dist_km": VarSpec("ice_dist_km", "water_shelter", False, "survivability"),
    "cave_count_zone": VarSpec("cave_count_zone", "water_shelter", True, "survivability"),
    "unit_diversity_zone": VarSpec("unit_diversity_zone", "science", True, "science"),
    "crism_types": VarSpec("crism_types", "science", True, "science"),
}


def percentile(values: np.ndarray, valid: np.ndarray, higher_is_better: bool) -> np.ndarray:
    """Rank valid finite entries into [0, 1], assigning average ranks to ties."""
    values = np.asarray(values)
    valid = np.asarray(valid, dtype=bool)
    if values.shape != valid.shape:
        raise ValueError("values and valid must have the same shape")
    out = np.full(values.shape, np.nan, dtype=np.float32)
    mask = valid & np.isfinite(values)
    n = int(np.count_nonzero(mask))
    if n == 0:
        return out
    if n == 1:
        out[mask] = 0.5
        return out
    ranks = rankdata(values[mask], method="average")
    pct = (ranks - 1) / (n - 1) if higher_is_better else (n - ranks) / (n - 1)
    out[mask] = pct.astype(np.float32)
    return out
