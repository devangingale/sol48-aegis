"""The pure building blocks used by the API, on the synthetic map from conftest.py (+ one real smoke test)."""
import numpy as np
import pytest

from backend.context import crop
from backend.dust import dust_conditions
from backend.point import UserError, los_to_base, point_info, snap_point
from backend.routing import available_options, ctx_area, plan_on_area, speeds_and_budget
from backend.science import stops_for_route
from backend.terrain import NOGO
from tests.conftest import ll


# ------------------------------------------------------------------ terrain / point
def test_synthetic_map_has_wall_gap_and_hole(syn):
    assert (syn.cls[:, 150] == NOGO).sum() > 150          # the wall
    assert syn.cls[25, 150] != NOGO                        # the gap
    assert np.isnan(syn.z[102, 52])                        # the hole


def test_crop_keeps_coordinates(syn):
    a = crop(syn, [ll(syn, 50, 40), ll(syn, 60, 70)], 100)
    r0, c0 = a["offset"]
    lon, lat = ll(syn, 55, 55)
    r, c = a["grid"].lonlat_to_rowcol(lon, lat)
    assert (r + r0, c + c0) == (55, 55)
    assert a["z"][r, c] == pytest.approx(float(syn.z[55, 55]))


def test_point_info(syn):
    info = point_info(syn, *ll(syn, 50, 40))
    assert info["terrain_class_name"] == "easy" and info["walkable"]
    assert info["geologic_unit"]["symbol"] == "AA" and info["geologic_unit"]["priority"] == 2
    assert info["slope_deg"] == pytest.approx(2.0, abs=0.1)
    assert point_info(syn, *ll(syn, 102, 52))["elevation_m"] is None


def test_outside_map_is_a_friendly_error(syn):
    with pytest.raises(UserError, match="outside the map"):
        point_info(syn, 10.0, 10.0)


def test_snap_moves_off_nogo_and_nodata(syn):
    assert syn.cls[80, 150] == NOGO
    out = snap_point(syn, *ll(syn, 80, 150), 300)       # on the steep face of the wall
    assert 0 < out["moved_m"] <= 60 and "moved" in out["message"]
    out = snap_point(syn, *ll(syn, 102, 52), 300)        # in the hole
    assert out["moved_m"] > 0
    out = snap_point(syn, *ll(syn, 50, 40), 300)         # already fine
    assert out["moved_m"] == 0 and "message" not in out


def test_snap_fails_with_explanation_when_nothing_walkable(syn):
    with pytest.raises(UserError, match="no walkable ground within 10 m"):
        snap_point(syn, *ll(syn, 102, 52), 10)


def test_line_of_sight_blocked_by_wall(syn):
    assert los_to_base(syn, ll(syn, 80, 20), ll(syn, 80, 120))["visible"]
    assert not los_to_base(syn, ll(syn, 80, 20), ll(syn, 80, 250))["visible"]


# ------------------------------------------------------------------ routing
def _plan(syn, a, b, options=("fastest", "safest")):
    s = syn.settings
    speeds, nai, budget = speeds_and_budget(s)
    area = ctx_area(syn, a, b, list(options), s)
    return plan_on_area(area, list(options), s, speeds, nai, budget, "ctx_20m")


def test_route_goes_through_the_gap(syn):
    res = _plan(syn, ll(syn, 100, 100), ll(syn, 100, 200))
    for opt in ("fastest", "safest"):
        r = res[opt]
        assert r is not None and r["stats"]["nogo_cells_on_route"] == 0
        lats = [p[1] for p in r["coordinates"]]
        assert max(lats) >= ll(syn, 30, 150)[1]          # had to go north to the gap
        assert len(r["profile"]["km"]) == len(r["coordinates"])


def test_route_numbers_are_consistent(syn):
    r = _plan(syn, ll(syn, 50, 20), ll(syn, 50, 120))["fastest"]["stats"]
    assert 1.9 < r["distance_km"] < 2.2                    # 100 cells x 20 m
    assert r["elev_gain_m"] == pytest.approx(100 * 20 * np.tan(np.radians(2)), rel=0.05)
    assert r["time_out_h"] > r["time_back_h"]              # uphill out, downhill back
    assert r["fits_eva"] and r["turnaround_is_goal"]


def test_science_option_needs_priorities(syn):
    assert "science" in available_options(syn.priorities)
    assert available_options({}) == ["fastest", "safest"]
    assert available_options({"AA": (1, "")}) == ["fastest", "safest"]


def test_stops_for_route_lists_both_units(syn):
    s = syn.settings
    r = _plan(syn, ll(syn, 25, 100), ll(syn, 25, 200))["fastest"]
    res = stops_for_route(r["coordinates"], r["profile"], syn.grid, syn.units, syn.places, syn.priorities,
                          s, budget_h=6.4, limit_h=8)
    syms = [c["symbol"] for c in res["candidates"]]
    assert syms == ["AA", "BB"]
    assert res["stops"][0]["symbol"] in ("AA", "BB") and res["priorities_missing_for"] == []
    assert res["stops_vs_time"][0]["total_h"] == res["route_walk_h"]


# ------------------------------------------------------------------ conditions
def test_dust_conditions_picks_the_right_bin():
    cal = {"climatology_13_years": [], "calendar_MY35_normal": [], "calendar_MY34_storm": [],
           "global_storms": {"34": {"global_storm": True}, "35": {"global_storm": False}},
           "variable": {"name": "cdod610"}}
    for lo in range(0, 360, 30):
        for k, st in (("climatology_13_years", "GO"), ("calendar_MY35_normal", "GO"), ("calendar_MY34_storm", "NO-GO")):
            cal[k].append({"ls_from": lo, "status": st if lo == 180 else "GO", "p90": 0.1, "years_nogo": [],
                           "years_caution": []})
    d = dust_conditions(cal, 200)
    assert d["ls_bin"] == [180, 210] and d["storm_year_MY34"]["status"] == "NO-GO"
    assert dust_conditions(cal, 365)["ls_bin"] == [0, 30]
    assert d["global_storm_years"] == "1 of 2"


# ------------------------------------------------------------------ real data smoke test
@pytest.mark.slow
def test_real_landing_site_to_sol_1110_matches_earlier_result(real):
    """Earlier (route_planner_v2.py): 8.32 km, 2.4 h one way WITHOUT the Naismith climb penalty."""
    s = real.settings
    speeds, nai, budget = speeds_and_budget(s)
    a, b = (77.4509, 18.4447), (77.3232, 18.4910)
    area = ctx_area(real, a, b, ["fastest"], s)
    r = plan_on_area(area, ["fastest"], s, speeds, nai, budget, "ctx_20m")["fastest"]["stats"]
    walk_only_h = r["time_out_h"] - r["elev_gain_m"] / nai     # remove the Naismith part
    assert r["distance_km"] == pytest.approx(8.3, abs=0.15)
    assert walk_only_h == pytest.approx(2.4, abs=0.1)
    assert r["nogo_cells_on_route"] == 0
