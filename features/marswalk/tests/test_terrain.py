"""Terrain functions on small synthetic DEMs where we know the right answer."""
import math

import numpy as np
from affine import Affine

from backend.terrain import (EASY, HARD, MEDIUM, NOGO, CLASS_NODATA, DemGrid,
                             classify_slope, roughness_m, slope_deg)

JEZERO_WKT = ('PROJCS["Jezero",GEOGCS["Mars2000",DATUM["Mars_2000",SPHEROID["Mars",3396190,0]],'
              'PRIMEM["Ref",0],UNIT["degree",0.0174532925199433]],PROJECTION["Equirectangular"],'
              'PARAMETER["standard_parallel_1",18.4663],PARAMETER["central_meridian",0],'
              'PARAMETER["false_easting",0],PARAMETER["false_northing",0],UNIT["metre",1]]')


def _plane(deg, n=20, pix=20.0):
    """Surface rising eastwards at `deg` degrees."""
    x = np.arange(n) * pix
    return np.tile(x * math.tan(math.radians(deg)), (n, 1))


def test_slope_of_known_plane():
    for deg in (0, 3, 10, 25):
        s = slope_deg(_plane(deg), 20.0, 20.0)
        assert np.allclose(s, deg, atol=1e-6)


def test_slope_uses_ground_dx_per_row():
    z = _plane(10)                      # built with 20 m spacing
    dx = np.full(z.shape[0], 10.0)      # but pixels are really only 10 m wide
    s = slope_deg(z, dx, 20.0)
    assert np.allclose(s, math.degrees(math.atan(2 * math.tan(math.radians(10)))))


def test_roughness_zero_on_tilted_plane_and_positive_on_bump():
    z = _plane(12) + 0.3 * _plane(7).T  # tilted in two directions, still a plane
    r = roughness_m(z)
    assert np.nanmax(r) < 1e-6  # micrometres = float rounding
    z[10, 10] += 3.0
    r = roughness_m(z)
    assert r[10, 10] > 0.5


def test_nan_spreads_only_locally():
    z = _plane(5)
    z[10, 10] = np.nan
    s, r = slope_deg(z, 20.0, 20.0), roughness_m(z)
    assert np.isnan(r[9:12, 9:12]).all() and not np.isnan(r[5, 5])
    assert np.isnan(s[10, 10]) and not np.isnan(s[5, 5])


def test_classes_at_boundaries():
    s = np.array([[0, 4.99, 5, 14.99], [15, 19.99, 20, np.nan]])
    c = classify_slope(s, 5, 15, 20)
    assert c.tolist() == [[EASY, EASY, MEDIUM, MEDIUM], [HARD, HARD, NOGO, CLASS_NODATA]]


def test_lonlat_pixel_round_trip():
    # 20 m grid whose top-left corner is near Jezero
    g = DemGrid(JEZERO_WKT, Affine(20, 0, 4_329_000, 0, -20, 1_143_420), 4456, 5067)
    lon, lat = 77.4509, 18.4447
    r, c = g.lonlat_to_rowcol(lon, lat)
    assert g.inside(r, c)
    lon2, lat2 = g.rowcol_to_lonlat(r, c)
    # pixel centre is within half a pixel (~10 m ~ 0.0002 deg) of the input point
    assert abs(lon2 - lon) < 2e-4 and abs(lat2 - lat) < 2e-4


def test_ground_dx_true_at_standard_parallel():
    g = DemGrid(JEZERO_WKT, Affine(20, 0, 4_329_000, 0, -20, 1_143_420), 4456, 5067)
    dx = g.ground_dx()
    lat = g.row_latitudes()
    i = np.argmin(abs(lat - 18.4663))
    assert abs(dx[i] - 20.0) < 0.01
    assert dx[0] < dx[-1]  # north (top rows) is narrower than south
