import geopandas as gpd
from shapely.geometry import LineString, box

from backend.science import select_stops, timeline, unit_candidates


def _units():
    return gpd.GeoDataFrame({"symbol": ["A", "B", "C", "D"], "name": ["a", "b", "c", "d"]},
                            geometry=[box(0, -50, 1000, 50), box(1000, -50, 3000, 50),
                                      box(1500, 100, 1600, 200),   # 100 m off the route
                                      box(3000, -50, 3050, 50)])   # route only clips 50 m


def test_candidates_crossed_nearby_and_clipped():
    route = LineString([(0, 0), (3050, 0)])
    c = {x["symbol"]: x for x in unit_candidates(route, _units(), near_m=250, min_crossing_m=100)}
    assert c["A"]["crossed_m"] == 1000 and c["A"]["detour_m"] == 0 and c["A"]["along_km"] == 0.5
    assert c["C"]["crossed_m"] == 0 and c["C"]["detour_m"] == 100
    assert "D" not in c


def test_selection_needs_priorities_and_respects_gap():
    cands = [{"symbol": "A", "along_km": 0.5, "detour_m": 0}, {"symbol": "B", "along_km": 0.8, "detour_m": 0},
             {"symbol": "C", "along_km": 2.0, "detour_m": 100}]
    assert select_stops(cands, {}, 5, 0.5) == []
    got = select_stops(cands, {"A": (3, ""), "B": (5, ""), "C": (1, "")}, 5, 0.5)
    assert [g["symbol"] for g in got] == ["B", "C"]  # A is too close to higher-priority B


def test_timeline_adds_stop_and_detour_time():
    prof = {"km": [0, 1, 2], "t_out_h": [0, 0.5, 1.0], "t_home_h": [0, 0.4, 0.8]}
    stops = [{"symbol": "A", "along_km": 1.0, "detour_m": 600}]
    tl = timeline(prof, stops, stop_h=1 / 3, detour_kmh=2.4, budget_h=3, limit_h=8)
    assert tl["events"][0]["arrive_h"] == 0.5
    assert abs(tl["total_h"] - (1.0 + 1 / 3 + 0.5 + 0.8)) < 0.01 and tl["fits_budget"]
