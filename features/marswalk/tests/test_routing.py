"""A* and route statistics on small synthetic grids."""
import numpy as np

from backend.routing import a_star, route_stats
from backend.terrain import EASY, MEDIUM, NOGO

SPEEDS = {0: 3.6, 1: 2.4, 2: 1.4}


def _flat(h=20, w=30):
    return np.zeros((h, w)), np.zeros((h, w), dtype="uint8"), np.full(h, 10.0)


def test_straight_line_on_flat_ground():
    z, cls, dx = _flat()
    path = a_star(z, cls, dx, 10.0, (10, 0), (10, 29), SPEEDS, 600)
    assert len(path) == 30 and all(r == 10 for r, _ in path)


def test_nogo_wall_forces_detour_through_gap():
    z, cls, dx = _flat()
    cls[:, 15] = NOGO
    cls[2, 15] = EASY  # one gap near the top
    path = a_star(z, cls, dx, 10.0, (10, 0), (10, 29), SPEEDS, 600)
    assert (2, 15) in path
    assert all(cls[p] != NOGO for p in path)


def test_unreachable_goal_returns_none():
    z, cls, dx = _flat()
    cls[:, 15] = NOGO
    assert a_star(z, cls, dx, 10.0, (10, 0), (10, 29), SPEEDS, 600) is None


def test_corridor_mask_is_respected():
    z, cls, dx = _flat()
    allowed = np.zeros_like(cls, dtype=bool); allowed[10, :] = True
    path = a_star(z, cls, dx, 10.0, (10, 0), (10, 29), SPEEDS, 600, allowed=allowed)
    assert all(r == 10 for r, _ in path)


def test_safest_factor_avoids_medium_band():
    z, cls, dx = _flat()
    cls[1:, 3:27] = MEDIUM  # wide medium block; only row 0 is easy all the way across
    fast = a_star(z, cls, dx, 10.0, (19, 0), (19, 29), SPEEDS, 600)
    f = np.ones(cls.shape); f[cls == MEDIUM] = 4.0
    safe = a_star(z, cls, dx, 10.0, (19, 0), (19, 29), SPEEDS, 600, factor=f)
    assert on_med_count(fast, cls) > 0  # fastest cuts straight through
    assert on_med_count(safe, cls) < on_med_count(fast, cls)


def on_med_count(path, cls):
    return sum(int(cls[q] == MEDIUM) for q in path)


def test_route_stats_times_and_naismith():
    # 1 km due east on a 10 m grid, rising 60 m in total, all easy
    w = 101
    z = np.tile(np.linspace(0, 60, w), (3, 1)); cls = np.zeros((3, w), "uint8"); dx = np.full(3, 10.0)
    path = [(1, c) for c in range(w)]
    st, prof = route_stats(path, z, cls, np.zeros((3, w)), dx, 10.0, SPEEDS, 600, budget_h=8)
    walk = np.hypot(1000, 60) / 3600  # 3D distance at 3.6 km/h
    assert abs(prof["t_out_h"][-1] - (walk + 60 / 600)) < 1e-3   # climbing on the way out
    assert abs(prof["t_home_h"][-1] - walk) < 1e-3               # downhill home: no Naismith
    assert st["elev_gain_m"] == 60 and st["fits_eva"] and st["turnaround_is_goal"]


def test_walk_back_limit_when_route_too_long():
    w = 101  # 1 km flat, budget only enough to go 0.5 km and back
    z = np.zeros((3, w)); cls = np.zeros((3, w), "uint8"); dx = np.full(3, 10.0)
    path = [(1, c) for c in range(w)]
    budget = 2 * 0.5 / 3.6
    st, _ = route_stats(path, z, cls, z, dx, 10.0, SPEEDS, 600, budget_h=budget + 1e-9)
    assert not st["fits_eva"] and abs(st["turnaround_km"] - 0.5) < 1e-9


def test_safest_blocks_hard_cells_when_alternative_exists():
    from backend.routing import _search
    from backend.terrain import HARD
    z, cls, dx = _flat()
    cls[5:20, 15] = HARD                       # hard wall with a gap at the top rows
    area = {"z": z, "cls": cls, "dx": dx, "dy": 10.0, "start": (10, 0), "goal": (10, 29), "sci": None}
    s = {"routing": {"safest_factor_medium": {"value": 1.5}, "safest_factor_hard": {"value": 4}}}
    path, blocked = _search("safest", area, SPEEDS, 600, s)
    assert blocked and all(cls[p] != HARD for p in path)
    cls[:, 15] = HARD                          # no way around: falls back to penalty
    path, blocked = _search("safest", area, SPEEDS, 600, s)
    assert path is not None and not blocked


def test_alternatives_are_different_and_honest(syn):
    from backend.routing import alternatives, ctx_area, speeds_and_budget
    from tests.conftest import ll
    s = syn.settings
    speeds, nai, budget = speeds_and_budget(s)
    area = ctx_area(syn, ll(syn, 60, 20), ll(syn, 60, 120), ["fastest"], s)
    alts = alternatives(area, s, speeds, nai, budget, "ctx_20m", 3)
    assert len(alts) == 3
    times = [a["stats"]["time_round_trip_h"] for a in alts]
    assert times[0] == min(times)                                   # Route A is the quickest
    assert all(a["overlap_with_earlier"] <= s["alternatives"]["max_overlap"]["value"] for a in alts)
    assert len({tuple(map(tuple, a["coordinates"])) for a in alts}) == 3     # three different lines
    assert all(a["stats"]["nogo_cells_on_route"] == 0 for a in alts)
