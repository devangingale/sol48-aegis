"""Data loaded ONCE and shared by the batch pipeline and the API server.

AppData holds what is small and worth keeping in memory: the Jezero CTX DEM (90 MB) with its slope and
walking classes, the geologic map, the team's science priorities and the precomputed dust tables.
Big rasters are NEVER loaded: the 1.8 GB HiRISE DTM and the 11.4 GB whole-Mars DEM are read in small
windows per request (routing.hirise_corridor, sources.GlobalDem).

Tests can build an AppData by hand from small synthetic arrays (see tests/test_core.py).
"""
import json
import math
from dataclasses import dataclass, field

import numpy as np
import rasterio
from affine import Affine

from backend import science
from backend.io_utils import OUTPUTS, RAW, load_settings
from backend.terrain import DemGrid, class_thresholds, classify_slope, read_dem, slope_deg


@dataclass
class AppData:
    settings: dict
    z: np.ndarray            # CTX elevation (m), float32, NaN = no data
    slope: np.ndarray        # slope (deg), float32
    cls: np.ndarray          # walking class 0-3, 255 = no data
    grid: DemGrid            # lon/lat <-> pixel for the full CTX DEM
    dx_rows: np.ndarray      # true east-west pixel size per row (m)
    dy: float                # north-south pixel size (m)
    units: object = None     # GeoDataFrame of SIM 3464 units in the CTX CRS (symbol, name, geometry)
    places: object = None    # GeoDataFrame of LocationFeatures in the CTX CRS (TYPE, geometry)
    priorities: dict = field(default_factory=dict)   # {symbol: (priority, reason)} from the team CSV
    dust: dict = None        # outputs/dust_calendar.json (precomputed by dust.run)
    hirise_path: object = None
    global_dem: object = None       # sources.GlobalDem (whole Mars, read in windows) or None if not downloaded
    dust_table: dict = None         # per-grid-cell dust statistics for the whole planet (dust.build_global_table)
    hirise_bounds_ll: list = None   # [west, south, east, north] of the 1 m DTM, or None if absent
    _cache: dict = field(default_factory=dict)

    # ---- convenience ------------------------------------------------------------
    @property
    def bounds_ll(self):
        """[west, south, east, north] of the CTX DEM in lon/lat."""
        g = self.grid
        lon0, lat0 = g.rowcol_to_lonlat(g.height - 1, 0)
        lon1, lat1 = g.rowcol_to_lonlat(0, g.width - 1)
        return [float(lon0), float(lat0), float(lon1), float(lat1)]

    def inside_hirise(self, lon, lat):
        b = self.hirise_bounds_ll
        return bool(b and b[0] <= lon <= b[2] and b[1] <= lat <= b[3])

    def units_in(self, crs_wkt):
        """Geologic units reprojected to another CRS (cached; used for HiRISE grids)."""
        if self.units is None:
            return None
        key = ("units", crs_wkt)
        if key not in self._cache:
            self._cache[key] = self.units.to_crs(crs_wkt)
        return self._cache[key]


def build_terrain(z, transform, crs_wkt, settings):
    """Slope + classes for an elevation array (float, NaN = no data). Shared by real and synthetic data."""
    grid = DemGrid(crs_wkt, transform, z.shape[1], z.shape[0])
    dx_rows = grid.ground_dx()
    dy = abs(transform.e)
    slope = slope_deg(z.astype("float64"), dx_rows, dy)
    cls = classify_slope(slope, *class_thresholds(settings))
    return z.astype("float32"), slope.astype("float32"), cls, grid, dx_rows, dy


def load_appdata(settings=None, with_geology=True):
    """Read everything once (~10 s). The API server calls this at startup."""
    settings = settings or load_settings()
    z, g = read_dem(RAW["ctx_dem"])
    z, slope, cls, grid, dx_rows, dy = build_terrain(z, g.transform, g.crs.to_wkt(), settings)
    units = places = None
    if with_geology:
        units = science.read_units(grid.crs.to_wkt())
        places = science.read_location_features(grid.crs.to_wkt())
    dust_file = OUTPUTS / "dust_calendar.json"
    dust = json.loads(dust_file.read_text(encoding="utf-8")) if dust_file.exists() else None
    hb = None
    if RAW["hirise_dtm"].exists():
        with rasterio.open(RAW["hirise_dtm"]) as src:
            hg = DemGrid.from_dataset(src)
            lon0, lat0 = hg.xy_to_lonlat(src.bounds.left, src.bounds.bottom)
            lon1, lat1 = hg.xy_to_lonlat(src.bounds.right, src.bounds.top)
            hb = [float(lon0), float(lat0), float(lon1), float(lat1)]
    from backend import dust as dust_mod, sources
    return AppData(settings=settings, z=z, slope=slope, cls=cls, grid=grid, dx_rows=dx_rows, dy=dy,
                   units=units, places=places, priorities=science.load_priorities(), dust=dust,
                   hirise_path=RAW["hirise_dtm"], hirise_bounds_ll=hb,
                   global_dem=sources.open_global(settings), dust_table=dust_mod.load_global_table())


def crop(data, lonlats, margin_m):
    """Sub-grid of the in-memory CTX arrays around some lon/lat points (+ margin).

    Returns an 'area' dict used by routing: z, cls, slope, dx, dy, grid (DemGrid of the crop) and
    offset (row, col of the crop's top-left in the full DEM). Arrays are copies (safe to modify).
    """
    g = data.grid
    t = g.transform
    lons, lats = zip(*lonlats)
    x, y = g.lonlat_to_xy(np.array(lons, float), np.array(lats, float))
    cols = (np.asarray(x) - t.c) / t.a
    rows = (np.asarray(y) - t.f) / t.e
    m = margin_m / abs(t.a)
    r0 = max(0, int(math.floor(rows.min() - m))); r1 = min(g.height, int(math.ceil(rows.max() + m)) + 1)
    c0 = max(0, int(math.floor(cols.min() - m))); c1 = min(g.width, int(math.ceil(cols.max() + m)) + 1)
    sub_t = t @ Affine.translation(c0, r0)
    sub = DemGrid(g.crs.to_wkt(), sub_t, c1 - c0, r1 - r0)
    return {"z": data.z[r0:r1, c0:c1].astype("float64"), "cls": data.cls[r0:r1, c0:c1].copy(),
            "slope": data.slope[r0:r1, c0:c1].astype("float64"), "dx": data.dx_rows[r0:r1].copy(),
            "dy": data.dy, "grid": sub, "offset": (r0, c0)}

