"""Cost-distance reachability for shortlisted sites."""
from __future__ import annotations

import numpy as np
from skimage.graph import MCP_Geometric

from data.prep.grid import GRID
from engine.sites.candidates import R_MARS_KM, haversine_km


def reachable_share(passable: np.ndarray, r: int, c: int, radius_km: float) -> float:
    """Return the reachable fraction of the true-distance disk around a site.

    Connectivity is eight-neighbour MCP on a compact window. The window's
    columns are unwrapped around the centre and sampled from the wrapped grid.
    """
    passable = np.asarray(passable, dtype=bool)
    if passable.ndim != 2:
        raise ValueError("passable must be a 2D array")
    rows, cols = passable.shape
    if not (0 <= r < rows and 0 <= c < cols):
        raise IndexError((r, c))
    if radius_km < 0:
        raise ValueError("radius_km must be non-negative")
    if not passable[r, c]:
        return 0.0

    center_lat = GRID.lat_top - (r + 0.5) * GRID.res
    center_lon = GRID.lon_left + (c + 0.5) * GRID.res
    delta_lat_deg = np.degrees(radius_km / R_MARS_KM)
    delta_r = int(np.ceil(delta_lat_deg / GRID.res)) + 1

    r_min = max(0, r - delta_r)
    r_max = min(rows, r + delta_r + 1)

    # Use the most poleward latitude touched by the disk for a conservative
    # longitude bound. Clamp cos away from zero for polar safety.
    max_abs_lat = min(abs(center_lat) + delta_lat_deg, 89.0)
    cos_lat = max(float(np.cos(np.radians(max_abs_lat))), 1e-6)
    delta_lon_deg = delta_lat_deg / cos_lat
    delta_c = min(cols // 2, int(np.ceil(delta_lon_deg / GRID.res)) + 1)

    col_offsets = np.arange(-delta_c, delta_c + 1)
    wrapped_cols = (c + col_offsets) % cols
    local_passable = passable[r_min:r_max, :][:, wrapped_cols]
    local_r = r - r_min
    local_c = delta_c

    win_rows = np.arange(r_min, r_max)
    win_lats = GRID.lat_top - (win_rows + 0.5) * GRID.res
    win_lons = center_lon + col_offsets * GRID.res
    cell_distances = haversine_km(
        center_lat,
        center_lon,
        win_lats[:, None],
        win_lons[None, :],
    )
    disk = cell_distances <= radius_km
    disk_count = int(np.count_nonzero(disk))
    if disk_count == 0:
        return 0.0

    # The caller supplies passable = slope_p90_deg <= rover_slope_max_deg (#16).
    costs = np.where(local_passable & disk, 1.0, np.inf)
    cumulative, _ = MCP_Geometric(costs).find_costs(starts=[(local_r, local_c)])
    reachable = np.count_nonzero(np.isfinite(cumulative) & disk)
    return float(reachable / disk_count)
