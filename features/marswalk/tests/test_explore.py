"""Reachability (/api/explore) on the synthetic map, plus a real-data smoke test."""
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.api import create_app
from backend.context import crop
from backend.explore import explore, round_trip_times
from backend.routing import ctx_area, plan_on_area, speeds_and_budget
from tests.conftest import ll


def _area(syn, start_rc, radius_m):
    a = crop(syn, [ll(syn, *start_rc)], radius_m)
    a["start"] = tuple(int(v) for v in a["grid"].lonlat_to_rowcol(*ll(syn, *start_rc)))
    return a


def test_uphill_out_is_slower_than_back(syn):
    speeds, nai, _ = speeds_and_budget(syn.settings)
    a = _area(syn, (60, 30), 3000)
    out, back, tot = round_trip_times(a, speeds, nai, 100)
    r, c = a["start"]
    assert out[r, c + 40] > back[r, c + 40]          # east is uphill (2 deg slope)
    assert tot[r, c] == 0


def test_explore_round_trip_never_longer_than_a_route(syn):
    s = syn.settings
    speeds, nai, budget = speeds_and_budget(s)
    a = _area(syn, (60, 30), 6000)
    out, back, tot = round_trip_times(a, speeds, nai, 100)
    goal = (60, 110)
    route = plan_on_area(ctx_area(syn, ll(syn, 60, 30), ll(syn, *goal), ["fastest"], s), ["fastest"],
                         s, speeds, nai, budget, "ctx_20m")["fastest"]["stats"]
    gr, gc = a["grid"].lonlat_to_rowcol(*ll(syn, *goal))
    assert tot[gr, gc] <= route["time_round_trip_h"] + 0.01
    assert tot[gr, gc] == pytest.approx(route["time_round_trip_h"], rel=0.05)


def test_rings_are_nested_and_respect_the_wall(syn):
    res = explore(syn, ll(syn, 100, 120), eva_limit_h=2.0)          # budget 1.6 h
    feats = res["rings"]["features"]
    areas = [f["properties"]["area_km2"] for f in feats]
    assert areas == sorted(areas) and feats[-1]["properties"]["is_budget"]
    assert feats[-1]["properties"]["max_round_trip_h"] == pytest.approx(1.6)
    assert res["reachable_area_km2"] > 0 and res["farthest_reach_km"] > 0


def test_cannot_reach_behind_wall_without_gap(syn):
    res = explore(syn, ll(syn, 180, 140), eva_limit_h=0.6)          # south, far from the gap, short EVA
    lons = [p[0] for f in res["rings"]["features"] for ring in f["geometry"]["coordinates"]
            for p in (ring[0] if f["geometry"]["type"] == "MultiPolygon" else ring)]
    wall_lon = ll(syn, 180, 150)[0]
    assert max(lons) < wall_lon + 0.001


def test_suggested_stops_ranked_by_priority(syn):
    res = explore(syn, ll(syn, 25, 140), eva_limit_h=3.0)           # next to the gap: both units reachable
    syms = [s["unit_symbol"] for s in res["suggested_stops"]]
    assert syms[0] == "BB" and set(syms) == {"AA", "BB"}             # BB has priority 5, AA 2
    st = res["suggested_stops"][0]
    assert st["round_trip_with_stop_h"] <= res["budget_h"] and st["rank"] == 1
    assert st["time_out_h"] + st["time_back_h"] == pytest.approx(st["round_trip_h"], abs=0.02)


def test_explore_endpoint_and_cache(syn):
    with TestClient(create_app(syn)) as c:
        body = {"start": dict(zip(("lon", "lat"), ll(syn, 80, 150))), "eva_limit_h": 2}   # on the wall -> snapped
        r1 = c.post("/api/explore", json=body)
        r2 = c.post("/api/explore", json=body)
        bad = c.post("/api/explore", json={"start": {"lon": 10, "lat": 10}})
    d = r1.json()
    assert r1.status_code == 200 and d["rings"]["type"] == "FeatureCollection"
    assert d["start"]["moved_m"] > 0 and any("start moved" in w for w in d["warnings"])
    assert r2.json()["cached"] is True
    assert bad.status_code == 400 and "outside the Jezero map" in bad.json()["error"]


@pytest.mark.slow
def test_real_explore_from_landing_site(real):
    t = time.time()
    res = explore(real, (77.4509, 18.4447))
    secs = time.time() - t
    assert res["budget_h"] == pytest.approx(6.4)
    assert 0 < res["farthest_reach_km"] < 11.6          # can never beat half the budget at top speed
    assert len(res["suggested_stops"]) == 5
    assert secs < 10, f"explore took {secs:.1f} s"
