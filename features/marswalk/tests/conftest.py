"""Shared test fixtures: a small synthetic Mars (fast) and the real data (slow, loaded once)."""
import geopandas as gpd
import numpy as np
import pytest
from affine import Affine
from shapely.geometry import box

from backend.context import AppData, build_terrain, load_appdata
from backend.io_utils import load_settings

JEZERO_WKT = ('PROJCS["Jezero",GEOGCS["Mars2000",DATUM["Mars_2000",SPHEROID["Mars",3396190,0]],'
              'PRIMEM["Ref",0],UNIT["degree",0.0174532925199433]],PROJECTION["Equirectangular"],'
              'PARAMETER["standard_parallel_1",18.4663],PARAMETER["central_meridian",0],'
              'PARAMETER["false_easting",0],PARAMETER["false_northing",0],UNIT["metre",1]]')
X0, Y0, PIX = 4_350_000.0, 1_095_000.0, 20.0   # top-left corner near Jezero, 20 m cells
H, W = 200, 300


def synthetic_z():
    """Gentle 2 deg slope up to the east, a 60 m no-go wall at column 150 with a gap at rows 20-29,
    and a 5x5 hole of no data."""
    cols = np.arange(W) * PIX
    z = np.tile(cols * np.tan(np.radians(2)), (H, 1)) - 2500.0
    z[:, 150:153] += 60.0          # steep wall (no-go on both faces)
    z[20:30, 148:155] = z[20:30, 147:148]  # gap through the wall (smooth ground)
    z[100:105, 50:55] = np.nan     # no-data hole
    z[150:171, 230:251] += 60.0    # walled pocket: a raised square block ...
    z[154:167, 234:247] -= 60.0    # ... with its middle lowered again -> flat floor ringed by cliffs
    return z


@pytest.fixture(scope="session")
def settings():
    return load_settings()


@pytest.fixture(scope="session")
def syn(settings):
    t = Affine(PIX, 0, X0, 0, -PIX, Y0)
    z, slope, cls, grid, dx_rows, dy = build_terrain(synthetic_z(), t, JEZERO_WKT, settings)
    units = gpd.GeoDataFrame({"symbol": ["AA", "BB"], "name": ["West unit", "East unit"]},
                             geometry=[box(X0, Y0 - H * PIX, X0 + 150 * PIX, Y0),
                                       box(X0 + 150 * PIX, Y0 - H * PIX, X0 + W * PIX, Y0)],
                             crs=JEZERO_WKT)
    places = gpd.GeoDataFrame({"TYPE": ["small crater"]}, geometry=[box(X0 + 1000, Y0 - 1000, X0 + 1001, Y0 - 999)],
                              crs=JEZERO_WKT)
    return AppData(settings=settings, z=z, slope=slope, cls=cls, grid=grid, dx_rows=dx_rows, dy=dy,
                   units=units, places=places, priorities={"AA": (2, "west reason"), "BB": (5, "east reason")},
                   dust=None, hirise_bounds_ll=None)


def ll(data, r, c):
    """lon/lat of a cell centre."""
    lon, lat = data.grid.rowcol_to_lonlat(r, c)
    return float(lon), float(lat)


@pytest.fixture(scope="session")
def real():
    """The real CTX data (about 10 s to load). Skipped if the raw DEM is not present."""
    from backend.io_utils import RAW
    if not RAW["ctx_dem"].exists():
        pytest.skip("raw CTX DEM not available")
    return load_appdata()
