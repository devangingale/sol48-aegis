"""HTTP endpoints, on the synthetic map (fast) and one smoke test on the real DEM (slow)."""
import copy
import dataclasses
import time

import pytest
from fastapi.testclient import TestClient

from backend.api import create_app
from tests.conftest import ll


@pytest.fixture(scope="module")
def client(syn):
    with TestClient(create_app(syn)) as c:
        yield c


def _body(syn, a, b, **kw):
    return {"start": dict(zip(("lon", "lat"), ll(syn, *a))), "goal": dict(zip(("lon", "lat"), ll(syn, *b))), **kw}


# ------------------------------------------------------------------ /api/info
def test_info(client):
    r = client.get("/api/info")
    assert r.status_code == 200
    d = r.json()
    w, s, e, n = d["map"]["bounds_lonlat"]
    assert w < e and s < n and d["map"]["resolution_m"] == 20
    assert all(x["source"] for x in d["settings"])                  # every setting says where it came from
    assert set(d["route_options"]) == {"fastest", "safest", "science"}
    assert r.headers.get("access-control-allow-origin") in (None, "*")


def test_cors_header_for_browser_requests(client):
    r = client.get("/api/info", headers={"Origin": "http://localhost:5173"})
    assert r.headers["access-control-allow-origin"] == "*"


# ------------------------------------------------------------------ /api/point
def test_point_inside(client, syn):
    lon, lat = ll(syn, 50, 40)
    d = client.get("/api/point", params={"lon": lon, "lat": lat}).json()
    assert d["terrain_class_name"] == "easy" and d["geologic_unit"]["symbol"] == "AA"
    assert "nearest_walkable" not in d


def test_point_on_wall_suggests_walkable_ground(client, syn):
    lon, lat = ll(syn, 80, 150)
    d = client.get("/api/point", params={"lon": lon, "lat": lat}).json()
    assert not d["walkable"] and d["nearest_walkable"]["moved_m"] > 0


def test_point_with_base_line_of_sight(client, syn):
    lon, lat = ll(syn, 80, 250)
    blon, blat = ll(syn, 80, 20)
    d = client.get("/api/point", params={"lon": lon, "lat": lat, "base_lon": blon, "base_lat": blat}).json()
    assert d["line_of_sight"]["visible"] is False


def test_point_outside_map_is_400_with_message(client):
    r = client.get("/api/point", params={"lon": 10, "lat": 10})
    assert r.status_code == 400 and "outside the Jezero map" in r.json()["error"]


def test_point_missing_parameter_is_400(client):
    r = client.get("/api/point", params={"lon": 77.4})
    assert r.status_code == 400 and "lat" in r.json()["error"]


# ------------------------------------------------------------------ /api/route
def test_route_basic(client, syn):
    r = client.post("/api/route", json=_body(syn, (100, 100), (100, 200)))
    assert r.status_code == 200
    d = r.json()
    for opt in ("fastest", "safest", "science"):
        o = d["options"][opt]
        assert o["found"] and o["dem"] == "ctx_20m"
        assert o["route"]["geometry"]["type"] == "LineString"
        assert o["stats"]["nogo_cells_on_route"] == 0
        assert len(o["profile"]["elev_m"]) == len(o["route"]["geometry"]["coordinates"])
        assert {f["properties"]["unit_symbol"] for f in o["science"]["candidates"]["features"]} == {"AA", "BB"}
    assert d["budget_h"] == pytest.approx(8 * 0.8)


def test_route_start_on_wall_is_snapped_with_warning(client, syn):
    d = client.post("/api/route", json=_body(syn, (80, 150), (80, 100))).json()
    assert d["start"]["moved_m"] > 0
    assert any("start moved" in w for w in d["warnings"])


def test_route_into_walled_pocket_explains(client, syn):
    d = client.post("/api/route", json=_body(syn, (100, 200), (160, 240))).json()
    o = d["options"]["fastest"]
    assert o["found"] is False and "goal is enclosed" in o["explanation"]


def test_route_short_eva_limit_warns_and_gives_turnaround(client, syn):
    d = client.post("/api/route", json=_body(syn, (100, 100), (100, 200), eva_limit_h=0.5)).json()
    st = d["options"]["fastest"]["stats"]
    assert not st["fits_eva"] and not st["turnaround_is_goal"]
    assert any("does not fit" in w for w in d["warnings"])


def test_route_same_place_is_400(client, syn):
    r = client.post("/api/route", json=_body(syn, (100, 100), (100, 101)))
    assert r.status_code == 400 and "same place" in r.json()["error"]


def test_route_too_far_is_400(syn):
    s = copy.deepcopy(syn.settings)
    s["api"]["max_straight_km"]["value"] = 1
    with TestClient(create_app(dataclasses.replace(syn, settings=s, _cache={}))) as c:
        r = c.post("/api/route", json=_body(syn, (100, 20), (100, 120)))
    assert r.status_code == 400 and "limit is 1 km" in r.json()["error"]


def test_route_bad_body_is_400(client):
    r = client.post("/api/route", json={"start": {"lon": 77.4}})
    assert r.status_code == 400 and "invalid request" in r.json()["error"]


def test_route_cache(client, syn):
    body = _body(syn, (60, 30), (60, 120))
    first = client.post("/api/route", json=body).json()
    second = client.post("/api/route", json=body).json()
    assert first["cached"] is False and second["cached"] is True
    assert first["options"]["fastest"]["stats"] == second["options"]["fastest"]["stats"]


# ------------------------------------------------------------------ real data
@pytest.mark.slow
def test_real_route_smoke(real):
    """Landing site -> Perseverance sol-1110 stop: ~8.3 km, ~2.4 h walking (no climb penalty), < 3 s."""
    with TestClient(create_app(real)) as c:
        t = time.time()
        r = c.post("/api/route", json={"start": {"lon": 77.4509, "lat": 18.4447},
                                       "goal": {"lon": 77.3232, "lat": 18.4910}})
        secs = time.time() - t
    assert r.status_code == 200
    st = r.json()["options"]["fastest"]["stats"]
    assert st["distance_km"] == pytest.approx(8.3, abs=0.15)
    assert st["time_out_h"] - st["elev_gain_m"] / 600 == pytest.approx(2.4, abs=0.1)
    assert secs < 3, f"route took {secs:.1f} s"


# ------------------------------------------------------------------ phase C: conditions, line of sight, HiRISE
def _calendar():
    cal = {"climatology_13_years": [], "calendar_MY35_normal": [], "calendar_MY34_storm": [],
           "global_storms": {"34": {"global_storm": True}, "35": {"global_storm": False}},
           "variable": {"name": "cdod610"}}
    for lo in range(0, 360, 30):
        bad = lo == 180
        cal["climatology_13_years"].append({"ls_from": lo, "status": "NO-GO" if bad else "GO", "p90": 0.1,
                                            "years_nogo": [34] if bad else [], "years_caution": []})
        cal["calendar_MY35_normal"].append({"ls_from": lo, "status": "GO", "p90": 0.1})
        cal["calendar_MY34_storm"].append({"ls_from": lo, "status": "NO-GO" if bad else "GO", "p90": 0.1})
    return cal


@pytest.fixture(scope="module")
def client_dust(syn):
    with TestClient(create_app(dataclasses.replace(syn, dust=_calendar(), _cache={}))) as c:
        yield c


def test_route_conditions_default_season(client_dust, syn):
    d = client_dust.post("/api/route", json=_body(syn, (60, 30), (60, 120))).json()
    c = d["conditions"]
    assert c["season"]["from"] == "default settings" and c["dust"]["status_13_years"] == "GO"
    assert 0 < c["sun"]["window_earth_h"] < c["sun"]["daylight_earth_h"] < 24.7
    assert d["options"]["fastest"]["fits_daylight"] is True


def test_route_conditions_storm_season_warns(client_dust, syn):
    body = _body(syn, (60, 30), (60, 121), season={"mars_year": 39, "ls": 200})
    d = client_dust.post("/api/route", json=body).json()
    assert d["conditions"]["dust"]["ls_bin"] == [180, 210]
    assert d["conditions"]["dust"]["storm_year_MY34"]["status"] == "NO-GO"
    assert any(w.startswith("Dust:") for w in d["warnings"])


def test_route_line_of_sight_gaps_behind_the_wall(client, syn):
    d = client.post("/api/route", json=_body(syn, (100, 100), (100, 200))).json()
    los = d["options"]["fastest"]["line_of_sight"]
    assert los["dem"] == "ctx_20m" and 0 < los["los_percent_of_route_distance"] < 100
    assert los["blind_stretches"] and len(los["per_point_los"]) == len(d["options"]["fastest"]["profile"]["km"])
    assert d["line_of_sight_base"]["is_start"] is True


def test_route_line_of_sight_from_other_base(client, syn):
    lon, lat = ll(syn, 100, 280)   # base east of the wall: the east end is now in contact
    body = _body(syn, (100, 100), (100, 200), base={"lon": lon, "lat": lat})
    d = client.post("/api/route", json=body).json()
    assert d["line_of_sight_base"]["is_start"] is False
    assert d["options"]["fastest"]["line_of_sight"]["per_point_los"][-1] == 1


def test_refine_without_hirise_falls_back_with_note(client, syn):
    d = client.post("/api/route", json=_body(syn, (60, 30), (60, 122), refine_hirise=True)).json()
    assert d["options"]["fastest"]["dem"] == "ctx_20m"
    assert d["hirise"]["ran"] is False and any("outside the 1 m DTM" in n for n in d["notes"])


@pytest.mark.slow
def test_real_refined_demo_route_matches_batch(real):
    """Refined SAFEST route to the team's goal = the batch result (7.848 km, 15.0 deg)."""
    s = real.settings
    goal = {"lon": s["route"]["goal_lon"]["value"], "lat": s["route"]["goal_lat"]["value"]}
    with TestClient(create_app(real)) as c:
        d = c.post("/api/route", json={"start": {"lon": 77.4509, "lat": 18.4447}, "goal": goal,
                                       "refine_hirise": True}).json()
    o = d["options"]["safest"]
    assert d["hirise"]["ran"] and o["dem"] == "hirise_1m_corridor"
    assert o["stats"]["distance_km"] == pytest.approx(7.848, abs=0.001)   # exactly the batch route
    assert o["stats"]["max_slope_deg"] <= 15.0
    assert o["line_of_sight"]["los_percent_of_route_distance"] == pytest.approx(4.2, abs=0.3)


def test_route_offers_alternatives_with_comparison(client, syn):
    d = client.post("/api/route", json=_body(syn, (60, 20), (60, 121))).json()
    alts, summ = d["alternatives"], d["alternatives_summary"]
    assert list(alts) == ["A", "B", "C"] and alts["A"]["label"] == "Route A (quickest)"
    assert summ["quickest"] == "A" and len(summ["table"]) == 3
    for v in alts.values():
        assert v["found"] and v["line_of_sight"] and v["route"]["geometry"]["type"] == "LineString"
    none = client.post("/api/route", json=_body(syn, (60, 20), (60, 122), alternatives=0)).json()
    assert none["alternatives"] == {} and none["alternatives_summary"] is None
