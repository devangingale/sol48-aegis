"""Whole-Mars terrain, read on demand.

The global DEM (HRSC + MOLA blend, 200 m, 106,694 x 53,347 pixels, 11.4 GB) is far too big to load.
GlobalDem keeps only the file's header; every request reads a small window around the points it
needs (a 20 km route is ~250 x 250 pixels) and turns it into a metre grid (terrain.LocalGrid).

Things specific to a whole-planet lon/lat raster, handled here:
- Pixels are a fixed size in DEGREES, so they get narrower in metres away from the equator
  (LocalGrid.ground_dx corrects east-west distances by cos(latitude)).
- The map wraps at +/-180 deg longitude: a window across the seam is read in two pieces and joined.
- Near the poles pixels become slivers; requests beyond the latitude limit are refused by the caller.
"""
import math
import os

import numpy as np
import rasterio
from affine import Affine
from rasterio.windows import Window
from scipy.ndimage import map_coordinates

from backend.io_utils import RAW, setting
from backend.terrain import LocalGrid, class_thresholds, classify_slope, normalize_lon, slope_deg

DEM_LABEL = "global_200m"
MAX_WINDOW_PX = 4_000_000   # safety net: a request should never need more than this (2000 x 2000)


class GlobalDem:
    def __init__(self, path, radius_m):
        self.path = str(path)
        self.radius = float(radius_m)
        with rasterio.open(self.path) as src:
            if not src.crs.is_geographic:
                raise ValueError("global DEM must be a lon/lat (geographic) raster")
            self.width, self.height = src.width, src.height
            self.res = float(src.res[0])                      # degrees per pixel
            self.left, self.top = float(src.bounds.left), float(src.bounds.top)
            self.bottom = float(src.bounds.bottom)
            self.nodata = src.nodata
        self.wraps = self.width * self.res > 359.9            # covers all longitudes
        self.resolution_m = round(math.radians(self.res) * self.radius, 1)   # at the equator

    # ------------------------------------------------------------------ helpers
    def contains(self, lon, lat):
        if not (self.bottom <= lat <= self.top):
            return False
        return True if self.wraps else self.left <= normalize_lon(lon) <= self.left + self.width * self.res

    def _read(self, src, r0, nrows, c0, ncols, out_shape=None):
        """Read rows r0.. and columns c0.. (c0 may be negative or run past the right edge: wraps)."""
        def part(cs, n, shape):
            return src.read(1, window=Window(cs, r0, n, nrows), out_shape=shape)

        W = self.width
        last = None                                            # where the raster's last column lands in the output
        if not self.wraps or (c0 >= 0 and c0 + ncols <= W):
            if not self.wraps:
                c0 = max(0, c0); ncols = min(ncols, self.width - c0)
            a = part(c0, ncols, out_shape)
            if c0 + ncols == W:
                last = ncols - 1
        else:                                                  # crosses the +/-180 seam: two reads, joined
            c0 %= W
            n1 = W - c0
            last = n1 - 1
            if out_shape:
                # split the output width between the two pieces; a sliver too thin for one output pixel
                # is skipped, so the result is always exactly out_shape wide
                w2 = int(round(out_shape[1] * (ncols - n1) / ncols))
                pieces = [part(c0, n1, (out_shape[0], out_shape[1] - w2))]
                if w2 > 0:
                    pieces.append(part(0, ncols - n1, (out_shape[0], w2)))
                a = np.concatenate(pieces, axis=1)
            else:
                a = np.concatenate([part(c0, n1, None), part(0, ncols - n1, None)], axis=1)
        z = a.astype("float64")
        if self.nodata is not None:
            z[a == self.nodata] = np.nan
        # The real HRSC+MOLA file's last column (+180 deg) is mostly NoData. Left as is it is a no-data wall
        # across every route over the date line, so its gaps are filled from the neighbouring column (200 m).
        if last is not None and out_shape is None and z.shape[1] > 1:
            nb = z[:, last - 1] if last > 0 else z[:, last + 1]
            z[:, last] = np.where(np.isnan(z[:, last]), nb, z[:, last])
        return z

    # ------------------------------------------------------------------ routing window
    def window(self, lonlats, margin_m, settings):
        """Terrain 'area' (same dict as context.crop) around lon/lat points, read from disk."""
        lon0 = normalize_lon(lonlats[0][0])
        lons = np.array([lon0 + (normalize_lon(p[0]) - lon0 + 180.0) % 360.0 - 180.0 for p in lonlats])
        lats = np.array([p[1] for p in lonlats], float)
        lat_ts = float(lats.mean())
        dlat = math.degrees(margin_m / self.radius)
        dlon = dlat / max(0.05, math.cos(math.radians(min(89.0, np.abs(lats).max() + dlat))))
        r0 = max(0, int(math.floor((self.top - (lats.max() + dlat)) / self.res)))
        r1 = min(self.height, int(math.ceil((self.top - (lats.min() - dlat)) / self.res)) + 1)
        c0 = int(math.floor((lons.min() - dlon - self.left) / self.res))
        c1 = int(math.ceil((lons.max() + dlon - self.left) / self.res)) + 1
        if (r1 - r0) * (c1 - c0) > MAX_WINDOW_PX:
            raise ValueError(f"terrain window too large ({r1 - r0} x {c1 - c0} pixels)")
        with rasterio.open(self.path) as src:
            z = self._read(src, r0, r1 - r0, c0, c1 - c0)
        k = self.radius * math.cos(math.radians(lat_ts))
        step = math.radians(self.res)
        t = Affine(k * step, 0, k * math.radians(self.left + c0 * self.res - lon0),
                   0, -self.radius * step, self.radius * math.radians(self.top - r0 * self.res))
        grid = LocalGrid(lon0, lat_ts, self.radius, t, z.shape[1], z.shape[0])
        dx, dy = grid.ground_dx(), abs(t.e)
        slope = slope_deg(z, dx, dy)
        cls = classify_slope(slope, *class_thresholds(settings))
        return {"z": z, "cls": cls, "slope": slope, "dx": dx, "dy": dy, "grid": grid,
                "offset": (r0, c0), "dem": DEM_LABEL}

    # ------------------------------------------------------------------ heights for the 3D view
    def sample_points(self, lons, lats):
        """Bilinear heights at points (any longitude convention). Points far apart are read one by one."""
        lons, lats = np.asarray(lons, float), np.asarray(lats, float)
        if lons.size == 0:
            return np.array([])
        lon0 = normalize_lon(lons.flat[0])
        lu = lon0 + (np.vectorize(normalize_lon)(lons) - lon0 + 180.0) % 360.0 - 180.0
        col = (lu - self.left) / self.res - 0.5
        row = (self.top - lats) / self.res - 0.5
        c0, c1 = int(math.floor(col.min())) - 1, int(math.ceil(col.max())) + 2
        r0, r1 = max(0, int(math.floor(row.min())) - 1), min(self.height, int(math.ceil(row.max())) + 2)
        if (r1 - r0) * (c1 - c0) > MAX_WINDOW_PX:              # very spread out: read each point on its own
            return np.array([self.sample_points([a], [b])[0] for a, b in zip(lons, lats)])
        with rasterio.open(self.path) as src:
            z = self._read(src, r0, r1 - r0, c0, c1 - c0)
        return map_coordinates(z, [row - r0, col - c0], order=1, mode="nearest", cval=np.nan)

    def sample_grid(self, west, south, east, north, width, height):
        """Heights at a grid of points covering a box edge to edge (row 0 = north)."""
        span = (east - west) % 360.0 or 360.0
        if span / self.res > 4 * width or (north - south) / self.res > 4 * height:
            # zoomed out: one pixel per point from a shrunk read is plenty (and fast)
            return self.view(west, max(-90.0, south), east, min(90.0, north), width, height)
        lons = west + np.arange(width) * span / (width - 1)
        lats = north - np.arange(height) * (north - south) / (height - 1)
        lon_g, lat_g = np.meshgrid(lons, lats)
        return self.sample_points(lon_g.ravel(), lat_g.ravel()).reshape(height, width)

    # ------------------------------------------------------------------ map overlay view
    def view(self, west, south, east, north, out_w, out_h):
        """Elevation for a map view, shrunk to out_h x out_w pixels. Parts of the box outside the raster's
        latitudes stay NaN (the real file covers every latitude; this matters for partial rasters)."""
        west = normalize_lon(west)
        span = (east - west) % 360.0 or 360.0
        out = np.full((out_h, out_w), np.nan)
        n2, s2 = min(north, self.top), max(south, self.bottom)
        if n2 <= s2:
            return out
        i0 = int(round((north - n2) / (north - south) * out_h))
        i1 = int(round((north - s2) / (north - south) * out_h))
        if i1 <= i0:
            return out
        r0 = max(0, int((self.top - n2) / self.res))
        r1 = min(self.height, max(r0 + 1, int(math.ceil((self.top - s2) / self.res))))
        c0 = int(math.floor((west - self.left) / self.res)); ncols = max(1, int(round(span / self.res)))
        with rasterio.open(self.path) as src:
            out[i0:i1] = self._read(src, r0, r1 - r0, c0, ncols, out_shape=(i1 - i0, out_w))
        return out


def open_global(settings):
    """GlobalDem if the file is present (or MARSWALK_GLOBAL_DEM points to one), else None."""
    path = os.environ.get("MARSWALK_GLOBAL_DEM") or RAW["global_dem"]
    if not str(path).startswith("/vsi") and not os.path.exists(path):
        return None
    return GlobalDem(path, setting(settings, "visibility.mars_radius"))
