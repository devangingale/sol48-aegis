"""Terrain heights for the 3D view (CesiumJS) and for draping lines on it.

heightmap()  : a grid of heights for one map tile (Cesium builds the 3D surface from these)
elevations() : heights for a list of points (to place routes, markers and rings on the surface)

Heights are metres relative to the Mars areoid (as in both DEMs). Inside Jezero the 20 m CTX DEM is used
where it has data; everywhere else (and in its gaps) the 200 m whole-Mars DEM. Values are interpolated
bilinearly between pixels so zooming in gives a smooth surface, not blocks.
"""
import math

import numpy as np
from scipy.ndimage import map_coordinates

from backend.io_utils import setting
from backend.terrain import normalize_lon

CTX_MAX_SPACING_M = 400.0      # tiles coarser than this do not need the 20 m data
HIRISE_MAX_SPACING_M = 15.0    # tiles finer than this use the 1 m HiRISE DTM where it has data


def _ctx_sample(data, lons, lats):
    """Bilinear CTX heights at points (NaN outside the CTX map or in its gaps)."""
    g = data.grid
    x, y = g.lonlat_to_xy(np.asarray(lons, float), np.asarray(lats, float))
    t = g.transform
    col = (np.asarray(x) - t.c) / t.a - 0.5
    row = (np.asarray(y) - t.f) / t.e - 0.5
    inside = (row >= 0) & (row <= g.height - 1) & (col >= 0) & (col <= g.width - 1)
    out = np.full(np.shape(lons), np.nan)
    if inside.any():
        out[inside] = map_coordinates(data.z, [row[inside], col[inside]], order=1, mode="nearest", cval=np.nan)
    return out


def _hirise_sample(data, lons, lats):
    """Bilinear heights from the 1 m HiRISE DTM (read in a small window); NaN outside it."""
    import rasterio
    from rasterio.windows import Window
    from backend.terrain import DemGrid
    out = np.full(np.shape(lons), np.nan)
    if data.hirise_path is None or data.hirise_bounds_ll is None:
        return out
    with rasterio.open(data.hirise_path) as src:
        g = DemGrid.from_dataset(src)
        x, y = g.lonlat_to_xy(np.asarray(lons, float), np.asarray(lats, float))
        t = g.transform
        col = (np.asarray(x) - t.c) / t.a - 0.5
        row = (np.asarray(y) - t.f) / t.e - 0.5
        inside = (row >= 0) & (row <= src.height - 1) & (col >= 0) & (col <= src.width - 1)
        if not inside.any():
            return out
        r0, c0 = int(row[inside].min()), int(col[inside].min())
        r1, c1 = min(src.height, int(np.ceil(row[inside].max())) + 2), min(src.width, int(np.ceil(col[inside].max())) + 2)
        if (r1 - r0) * (c1 - c0) > 4_000_000:
            return out
        z = src.read(1, window=Window(c0, r0, c1 - c0, r1 - r0)).astype("float64")
        z[z < -1e30] = np.nan
        if src.nodata is not None:
            z[z == src.nodata] = np.nan
    out[inside] = map_coordinates(z, [row[inside] - r0, col[inside] - c0], order=1, mode="nearest", cval=np.nan)
    return out


def _fill(z):
    """Replace remaining gaps by the mean of the valid values (or 0 if there are none)."""
    if np.isnan(z).any():
        z = np.where(np.isnan(z), np.nanmean(z) if (~np.isnan(z)).any() else 0.0, z)
    return z


def heightmap(data, west, south, east, north, width=65, height=65):
    """Heights at a width x height grid of points covering the tile edges (row 0 = north edge)."""
    if not (-90 <= south < north <= 90):
        raise ValueError("heightmap needs south < north, both between -90 and 90")
    span = (east - west) % 360.0 or 360.0
    lons = west + np.arange(width) * span / (width - 1)
    lats = north - np.arange(height) * (north - south) / (height - 1)
    lon_g, lat_g = np.meshgrid(lons, lats)
    spacing_m = math.radians((north - south) / (height - 1)) * setting(data.settings, "visibility.mars_radius")
    z = np.full(lon_g.shape, np.nan)
    tier = "global_estimate"
    w, s, e, n = data.bounds_ll
    overlaps = not (normalize_lon(west) > e or normalize_lon(west) + span < w or north < s or south > n)
    if overlaps and spacing_m <= HIRISE_MAX_SPACING_M:
        z = _hirise_sample(data, np.vectorize(normalize_lon)(lon_g), lat_g)      # 1 m where available
        if (~np.isnan(z)).any():
            tier = "jezero_high_detail"
    if overlaps and spacing_m <= CTX_MAX_SPACING_M and np.isnan(z).any():
        cz = _ctx_sample(data, np.vectorize(normalize_lon)(lon_g), lat_g)
        z = np.where(np.isnan(z), cz, z)
        if (~np.isnan(z)).any():
            tier = "jezero_high_detail"
    if np.isnan(z).any() and data.global_dem is not None:
        gz = data.global_dem.sample_grid(west, south, east, north, width, height)
        z = np.where(np.isnan(z), gz, z)
    return _fill(z).astype("float32"), tier, round(spacing_m, 1)


def elevations(data, points):
    """Heights for [[lon, lat], ...] (NaN-free; None only if nothing at all is known)."""
    pts = np.asarray(points, float).reshape(-1, 2)
    lons, lats = pts[:, 0], pts[:, 1]
    z = _ctx_sample(data, np.vectorize(normalize_lon)(lons), lats)
    if np.isnan(z).any() and data.global_dem is not None:
        miss = np.isnan(z)
        z[miss] = data.global_dem.sample_points(lons[miss], lats[miss])
    return [None if np.isnan(v) else round(float(v), 1) for v in z]
