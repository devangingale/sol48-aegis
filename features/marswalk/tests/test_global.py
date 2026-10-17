"""Whole-Mars tier on a synthetic 'planet' raster (0.01 deg pixels, all longitudes, latitudes 8..12 N):
a 2 deg slope rising north, a 3000 m cliff, a no-data patch, and the +/-180 deg seam."""
import dataclasses
import math

import numpy as np
import pytest
import rasterio
from affine import Affine
from fastapi.testclient import TestClient

from backend.api import create_app
from backend.dust import dust_conditions_at
from backend.routing import plan_on_area, speeds_and_budget
from backend.sources import GlobalDem
from backend.terrain import normalize_lon
from backend import tiers

R = 3396190.0
RES = 0.01
M_PER_DEG = math.radians(1) * R


@pytest.fixture(scope="module")
def planet_file(tmp_path_factory):
    w, h = 36000, 400
    lat = 12 - (np.arange(h) + 0.5) * RES
    z = np.tile(((lat - 8) * M_PER_DEG * math.tan(math.radians(2)))[:, None], (1, w))
    lon = -180 + (np.arange(w) + 0.5) * RES
    cliff_cols = (lon > 100.50) & (lon < 100.53)
    z[np.ix_((lat > 9.5) & (lat < 10.5), cliff_cols)] += 3000
    zi = np.round(z).astype("int16")
    zi[np.ix_((lat > 10.0) & (lat < 10.05), (lon > 140.0) & (lon < 140.05))] = -32768
    zi[:, -1] = -32768                 # like the real file: last column (+180 deg) mostly NoData ...
    zi[::50, -1] = zi[::50, -2]        # ... with a few filled rows
    path = tmp_path_factory.mktemp("planet") / "planet.tif"
    crs = rasterio.crs.CRS.from_proj4(f"+proj=longlat +R={R} +no_defs")
    with rasterio.open(path, "w", driver="GTiff", width=w, height=h, count=1, dtype="int16", nodata=-32768,
                       crs=crs, transform=Affine(RES, 0, -180, 0, -RES, 12)) as dst:
        dst.write(zi, 1)
    return path


@pytest.fixture(scope="module")
def planet(syn, planet_file):
    table = {"years": np.array([34, 35]), "lat": np.array([13.5, 10.5, 7.5]), "lon": np.arange(-180.0, 180.0, 3.0),
             "ls_from": np.arange(0, 360, 30), "variable": np.array("cdod610"),
             "p90_all": np.full((12, 3, 120), 0.1, "float32"), "median_all": np.full((12, 3, 120), 0.05, "float32"),
             "p90_year": np.full((2, 12, 3, 120), 0.1, "float32")}
    table["p90_year"][0, 6] = 1.0     # MY34, Ls 180-210: storm everywhere
    table["p90_all"][6] = 0.7
    return dataclasses.replace(syn, global_dem=GlobalDem(planet_file, R), dust_table=table, _cache={})


@pytest.fixture(scope="module")
def client(planet):
    with TestClient(create_app(planet)) as c:
        yield c


# ------------------------------------------------------------------ reader
def test_normalize_lon():
    assert normalize_lon(283.0) == pytest.approx(-77.0) and normalize_lon(-180) == -180 and normalize_lon(180) == -180


def test_window_has_right_slope_and_metre_pixel_size(planet):
    a = planet.global_dem.window([(120.0, 10.0)], 5000, planet.settings)
    r, c = a["grid"].lonlat_to_rowcol(120.0, 10.0)
    assert a["slope"][r, c] == pytest.approx(2.0, abs=0.05)
    assert a["dy"] == pytest.approx(RES * M_PER_DEG, rel=1e-6)
    assert a["dx"][r] == pytest.approx(RES * M_PER_DEG * math.cos(math.radians(10.0)), rel=1e-3)   # narrower E-W
    lon, lat = a["grid"].rowcol_to_lonlat(r, c)
    assert abs(lon - 120.0) < RES and abs(lat - 10.0) < RES


def test_window_across_the_date_line_is_seamless(planet):
    a = planet.global_dem.window([(179.98, 10.0), (-179.98, 10.0)], 3000, planet.settings)
    assert not np.isnan(a["z"]).any() and a["z"].shape[1] < 30
    lon_w, _ = a["grid"].rowcol_to_lonlat(0, 0)
    lon_e, _ = a["grid"].rowcol_to_lonlat(0, a["z"].shape[1] - 1)
    assert lon_w < 180 < lon_e                       # continuous longitudes, no jump to -180


def test_route_across_the_date_line(planet):
    s = planet.settings
    speeds, nai, budget = speeds_and_budget(s)
    a, b = (179.98, 10.0), (-179.98, 10.0)
    area = tiers.with_ends(tiers.area(planet, tiers.GLOBAL, [a, b], 3000), a, b)
    r = plan_on_area(area, ["fastest"], s, speeds, nai, budget, area["dem"])["fastest"]
    lons = [p[0] for p in r["coordinates"]]
    assert all(x2 > x1 for x1, x2 in zip(lons, lons[1:])) and lons[-1] > 180     # keeps going east past 180
    assert r["stats"]["distance_km"] == pytest.approx(0.04 * M_PER_DEG * math.cos(math.radians(10)) / 1000, rel=0.15)


# ------------------------------------------------------------------ tier choice
def test_tier_choice(planet, syn):
    w, s_, e, n = syn.bounds_ll
    inside = ((w + e) / 2, (s_ + n) / 2)
    assert tiers.pick(planet, [inside]) == tiers.JEZERO
    assert tiers.pick(planet, [(120.0, 10.0)]) == tiers.GLOBAL
    with pytest.raises(Exception, match="outside the whole-Mars DEM"):       # mixed request -> global tier, but
        tiers.pick(planet, [inside, (120.0, 10.0)])                         # this test planet only spans 8..12 N
    with pytest.raises(Exception, match=r"\+/-50 deg"):
        tiers.pick(planet, [(120.0, 60.0)])
    with pytest.raises(Exception, match="not installed"):
        tiers.pick(syn, [(120.0, 10.0)])                                    # no global DEM in `syn`


# ------------------------------------------------------------------ API
def test_point_global(client):
    d = client.get("/api/point", params={"lon": 120.0, "lat": 10.0}).json()
    assert d["data_tier"]["id"] == "global_estimate" and d["data_tier"]["confidence"] == "estimate_only"
    assert d["terrain_class"] is None and d["slope_deg"] == pytest.approx(2.0, abs=0.1)
    assert d["geologic_unit"] is None and d["dem"] == "global_200m"


def test_point_accepts_0_360_longitude(client):
    a = client.get("/api/point", params={"lon": 240.0, "lat": 10.0}).json()
    b = client.get("/api/point", params={"lon": -120.0, "lat": 10.0}).json()
    assert a["elevation_m"] == b["elevation_m"] and a["lon"] == pytest.approx(-120.0)


def test_point_jezero_reports_its_tier(client, syn):
    w, s_, e, n = syn.bounds_ll
    d = client.get("/api/point", params={"lon": (w + e) / 2, "lat": (s_ + n) / 2}).json()
    assert d["data_tier"]["id"] == "jezero_high_detail" and d["terrain_class"] is not None


def test_route_global_is_estimate_only(client):
    body = {"start": {"lon": 120.0, "lat": 10.0}, "goal": {"lon": 120.1, "lat": 10.05}}
    r = client.post("/api/route", json=body)
    assert r.status_code == 200
    d = r.json()
    assert d["data_tier"]["id"] == "global_estimate" and d["data_tier"]["walking_classes"] is False
    assert list(d["options"]) == ["fastest"]                               # no SAFEST / SCIENCE on 200 m data
    o = d["options"]["fastest"]
    assert o["found"] and o["dem"] == "global_200m" and o["science"] is None
    assert o["stats"]["class_percent_by_distance"] is None and "class" not in o["profile"]
    assert sum(o["stats"]["slope_percent_by_distance"].values()) == pytest.approx(100, abs=0.2)
    assert o["line_of_sight"]["dem"] == "global_200m"
    assert any(w.startswith("ESTIMATE ONLY") for w in d["warnings"])
    assert d["conditions"]["dust"]["grid_cell"]["lat"] == 10.5              # dust from the click, not Jezero
    assert 5 < d["straight_line_km"] < 7


def test_route_global_dusty_season_uses_local_cell(client):
    body = {"start": {"lon": 120.0, "lat": 10.0}, "goal": {"lon": 120.1, "lat": 10.05},
            "season": {"mars_year": 39, "ls": 195}}
    d = client.post("/api/route", json=body).json()
    assert d["conditions"]["dust"]["status_13_years"] == "NO-GO"
    assert d["conditions"]["dust"]["storm_year_MY34"]["status"] == "NO-GO"


def test_route_blocked_by_cliff_is_explained(client):
    d = client.post("/api/route", json={"start": {"lon": 100.40, "lat": 10.0},
                                        "goal": {"lon": 100.62, "lat": 10.0}}).json()
    assert d["options"]["fastest"]["found"] is False and d["options"]["fastest"]["explanation"]


def test_route_near_pole_is_refused(client):
    r = client.post("/api/route", json={"start": {"lon": 120.0, "lat": 60.0}, "goal": {"lon": 120.1, "lat": 60.0}})
    assert r.status_code == 400 and "+/-50 deg" in r.json()["error"]


def test_start_deep_in_nodata_is_refused_with_reason(client):
    r = client.post("/api/route", json={"start": {"lon": 140.02, "lat": 10.02},
                                        "goal": {"lon": 140.10, "lat": 10.02}})
    assert r.status_code == 400 and "no elevation data" in r.json()["error"]


def test_start_on_nodata_is_moved_when_ground_is_within_reach(planet):
    import copy
    s = copy.deepcopy(planet.settings)
    s["api"]["snap_radius_m"]["value"] = 2000          # test planet: 590 m pixels, and pixels beside a gap have no slope
    with TestClient(create_app(dataclasses.replace(planet, settings=s, _cache={}))) as c:
        d = c.post("/api/route", json={"start": {"lon": 140.004, "lat": 10.02},
                                       "goal": {"lon": 139.90, "lat": 10.02}}).json()
    assert d["start"]["moved_m"] > 0 and any("start moved" in w for w in d["warnings"])


def test_explore_global(client):
    d = client.post("/api/explore", json={"start": {"lon": 120.0, "lat": 10.0}, "eva_limit_h": 8}).json()
    assert d["data_tier"]["id"] == "global_estimate" and d["suggested_stops"] == []
    assert len(d["rings"]["features"]) >= 2 and d["reachable_area_km2"] > 50
    assert d["warnings"][0].startswith("ESTIMATE ONLY")


def test_info_lists_both_tiers(client):
    d = client.get("/api/info").json()
    assert [t["id"] for t in d["tiers"]] == ["jezero_high_detail", "global_estimate"]
    assert d["clickable_bounds_lonlat"] == [-180.0, -50, 180.0, 50]


# ------------------------------------------------------------------ dust lookup
def test_dust_lookup_wraps_longitude(planet):
    t = planet.dust_table
    a = dust_conditions_at(t, None, 179.9, 10, 90, 0.3, 0.6)["grid_cell"]["lon"]
    b = dust_conditions_at(t, None, -179.9, 10, 90, 0.3, 0.6)["grid_cell"]["lon"]
    assert a in (177.0, -180.0) and b == -180.0


# ------------------------------------------------------------------ per-view overlays
def _img(r):
    import io
    from PIL import Image
    return Image.open(io.BytesIO(r.content))


def test_overlay_jezero_shows_walking_classes(client, syn):
    w, s_, e, n = syn.bounds_ll
    r = client.get("/api/overlay.png", params={"west": w + 0.01, "south": s_ + 0.01, "east": e - 0.01,
                                               "north": n - 0.01, "width": 256})
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert r.headers["x-layer"] == "walking_classes" and r.headers["x-data-tier"] == "jezero_high_detail"
    assert _img(r).size[0] == 256


def test_overlay_global_zoomed_in_shows_slope_without_classes(client):
    r = client.get("/api/overlay.png", params={"west": 119.75, "south": 9.75, "east": 120.25, "north": 10.25, "layer": "slope_deg",
                                               "width": 256})
    assert r.headers["x-layer"] == "slope_deg" and r.headers["x-data-tier"] == "global_estimate"
    assert _img(r).size == (256, 256)
    assert float(r.headers["x-resolution-m"]) >= 500      # reports the DATA resolution, not the screen pixels


def test_overlay_zoomed_out_shows_elevation(client):
    r = client.get("/api/overlay.png", params={"west": 100, "south": 8, "east": 140, "north": 12, "width": 512})
    assert r.headers["x-layer"] == "elevation" and _img(r).size == (512, 51)


def test_overlay_across_the_date_line(client):
    r = client.get("/api/overlay.png", params={"west": 170, "south": 8, "east": -170, "north": 12, "width": 200})
    assert r.status_code == 200 and _img(r).size == (200, 40)
    assert np.asarray(_img(r))[..., 3].min() > 0           # no transparent gap at the seam


def test_overlay_bad_box_is_400(client):
    r = client.get("/api/overlay.png", params={"west": 100, "south": 12, "east": 110, "north": 8})
    assert r.status_code == 400 and "south < north" in r.json()["error"]


# ------------------------------------------------------------------ the contract covers the global tier too
def test_global_responses_are_documented(client):
    from tests.test_api_doc import _documented, _keys
    got = {
        "point": client.get("/api/point", params={"lon": 120.0, "lat": 10.0}).json(),
        "route": client.post("/api/route", json={"start": {"lon": 120.0, "lat": 10.0},
                                                 "goal": {"lon": 120.1, "lat": 10.05}}).json(),
        "explore": client.post("/api/explore", json={"start": {"lon": 120.0, "lat": 10.0}}).json(),
        "info": client.get("/api/info").json(),
    }
    for name, resp in got.items():
        missing = sorted(k for k in _keys(resp) if not _documented(k))
        assert not missing, f"/api/{name} (global tier): add to docs/API.md: {missing}"


# ------------------------------------------------------------------ 3D view: heights
def test_heightmap_tile_matches_the_known_slope(client):
    r = client.get("/api/heightmap", params={"west": 119.9, "south": 9.9, "east": 120.1, "north": 10.1,
                                             "width": 33, "height": 33})
    assert r.status_code == 200 and r.headers["x-data-tier"] == "global_estimate"
    z = np.frombuffer(r.content, "<f4").reshape(33, 33)
    rise = (0.2 * M_PER_DEG) * math.tan(math.radians(2))          # north edge is higher (2 deg slope north)
    assert z[0].mean() - z[-1].mean() == pytest.approx(rise, rel=0.05)
    assert not np.isnan(z).any()


def test_heightmap_jezero_uses_ctx(client, syn):
    w, s_, e, n = syn.bounds_ll
    r = client.get("/api/heightmap", params={"west": w + 0.01, "south": s_ + 0.01, "east": w + 0.03,
                                             "north": s_ + 0.03, "width": 17, "height": 17})
    assert r.headers["x-data-tier"] == "jezero_high_detail" and len(r.content) == 17 * 17 * 4


def test_heightmap_bad_box_is_400(client):
    r = client.get("/api/heightmap", params={"west": 1, "south": 5, "east": 2, "north": 4})
    assert r.status_code == 400


def test_elevations_both_tiers_and_wrap(client, syn):
    w, s_, e, n = syn.bounds_ll
    pts = [[(w + e) / 2, (s_ + n) / 2], [120.0, 10.0], [240.0, 10.0], [-120.0, 10.0]]
    h = client.post("/api/elevations", json={"points": pts}).json()["heights_m"]
    assert all(v is not None for v in h) and h[2] == pytest.approx(h[3], abs=0.5)
    assert h[1] == pytest.approx((10.0 - 8) * M_PER_DEG * math.tan(math.radians(2)), abs=10)
    bad = client.post("/api/elevations", json={"points": [[1, 95]]})
    assert bad.status_code == 400


def test_heightmap_and_overlay_for_every_level0_and_level1_tile(client):
    """The 3D globe's first tiles: both halves of the planet, then the 8 tiles of level 1 (edges at +/-180)."""
    boxes = [(-180, -90, 0, 90), (0, -90, 180, 90)]
    boxes += [(-180 + 90 * i, -90 + 90 * j, -90 + 90 * i, 0 + 90 * j) for i in range(4) for j in range(2)]
    for w, s, e, n in boxes:
        r = client.get("/api/heightmap", params={"west": w, "south": s, "east": e, "north": n, "width": 65, "height": 65})
        assert r.status_code == 200 and len(r.content) == 65 * 65 * 4, (w, s, e, n, r.text[:100])
        o = client.get("/api/overlay.png", params={"west": w, "south": s, "east": e, "north": n, "width": 256})
        assert o.status_code == 200, (w, s, e, n, o.text[:100])
