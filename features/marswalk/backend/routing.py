"""Phase 3: route options, walk-back limit, and a HiRISE 1 m corridor check.

Shortest-path search (Dijkstra, scipy): starting from the start cell, it repeatedly settles the
cell with the lowest total time so far and updates its neighbours, until every reachable cell has
its quickest time. The path to the goal is then the quickest one under our cost rules - the same
answer the A* version gave (A* only adds a shortcut estimate to look at fewer cells), but the work
runs in compiled code, so it is many times faster.

Step cost (hours) between neighbouring cells a -> b:
  3D distance / speed(class)  +  climb (only uphill) / Naismith 600 m per h
  class = the worse of the two cells; no-go and no-data cells cannot be entered.
Route options only change how the path is CHOSEN (a multiplier on that cost):
  FASTEST: x1;  SAFEST: x factor for medium / hard;  SCIENCE: x (1 - bonus) inside high-priority units.
All reported times are real walking times (multipliers removed).
"""
import json
import math
import time

import numpy as np
import rasterio
import shapely
from rasterio.features import rasterize
from rasterio.windows import Window, from_bounds
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from shapely.geometry import LineString, mapping

from backend import science
from backend.context import crop, load_appdata
from backend.io_utils import FIGURES, OUTPUTS, RAW, load_settings, provenance, setting, write_json
from backend.terrain import (CLASS_NAMES, CLASS_NODATA, EASY, HARD, MEDIUM, NOGO, DemGrid,
                             class_thresholds, classify_slope, read_dem, slope_deg)

MOVES = [(-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)]


# ------------------------------------------------------------------ the search
def edge_list(z, cls, dx_rows, dy, speed_kmh, naismith_m, force=(), restrict=None):
    """Every allowed step between neighbouring cells, with its walking time in hours (vectorised).

    Returns (src, dst, hours) as flat cell indices. A step may only END on a passable cell
    (not no-go, not no-data, inside `restrict` if given); cells in `force` (start, goal) always count
    as passable so you can stand where you start or finish.
    """
    h, w = cls.shape
    idx = np.arange(h * w).reshape(h, w)
    passable = (cls != NOGO) & (cls != CLASS_NODATA) & ~np.isnan(z)
    if restrict is not None:
        passable &= restrict
    for rc in force:
        passable[rc] = True
    spd = np.array([speed_kmh[EASY], speed_kmh[MEDIUM], speed_kmh[HARD]], float) * 1000.0  # m/h
    src, dst, cost = [], [], []
    for dr, dc in MOVES:
        sr, tr = slice(max(0, -dr), h - max(0, dr)), slice(max(0, dr), h - max(0, -dr))
        sc, tc = slice(max(0, -dc), w - max(0, dc)), slice(max(0, dc), w - max(0, -dc))
        ok = passable[tr, tc] & passable[sr, sc]
        dz = z[tr, tc] - z[sr, sc]
        flat = np.hypot(dc * dx_rows[sr][:, None], dr * dy)
        k = np.minimum(np.maximum(cls[sr, sc], cls[tr, tc]), HARD)
        with np.errstate(invalid="ignore"):
            t = np.hypot(flat, dz) / spd[k] + np.where(dz > 0, dz, 0.0) / naismith_m
        ok &= np.isfinite(t)
        src.append(idx[sr, sc][ok]); dst.append(idx[tr, tc][ok]); cost.append(t[ok])
    return np.concatenate(src), np.concatenate(dst), np.concatenate(cost)


def shortest_path(shape, edges, start, goal, factor=None, allowed=None):
    """Quickest path (list of (row, col)) from start to goal over precomputed edges, or None.

    Dijkstra (scipy, compiled code) gives the same optimum as A*: the lowest total cost.
    factor: per-cell multiplier on the cost of stepping INTO that cell; allowed: bool mask of cells
    that may be entered (start and goal always allowed).
    """
    h, w = shape
    src, dst, cost = edges
    s_i, g_i = start[0] * w + start[1], goal[0] * w + goal[1]
    if allowed is not None:
        keep = allowed.ravel()[dst] | (dst == s_i) | (dst == g_i)
        src, dst, cost = src[keep], dst[keep], cost[keep]
    if factor is not None:
        cost = cost * factor.ravel()[dst]
    graph = csr_matrix((cost, (src, dst)), shape=(h * w, h * w))
    dist, pred = dijkstra(graph, directed=True, indices=s_i, return_predecessors=True)
    if not np.isfinite(dist[g_i]):
        return None
    path, cur = [], g_i
    while cur >= 0:
        path.append(divmod(int(cur), w))
        if cur == s_i:
            break
        cur = pred[cur]
    return path[::-1]


def a_star(z, cls, dx_rows, dy, start, goal, speed_kmh, naismith_m, factor=None, min_factor=1.0, allowed=None):
    """Quickest path under our cost rules (name kept from the first planner; now solved with Dijkstra).

    z: elevation (m); cls: class per cell; dx_rows: true E-W cell size per row (m); dy: N-S size (m)
    speed_kmh: {class: km/h}; naismith_m: metres of climb that cost 1 hour
    factor: optional per-cell cost multiplier; allowed: optional bool mask of enterable cells.
    min_factor is unused (it was needed only by the A* estimate) and kept for compatibility.
    """
    edges = edge_list(z, cls, dx_rows, dy, speed_kmh, naismith_m, force=(start, goal))
    return shortest_path(cls.shape, edges, start, goal, factor, allowed)


# ------------------------------------------------------------------ route numbers
def route_stats(path, z, cls, slope, dx_rows, dy, speed_kmh, naismith_m, budget_h):
    """Distance, climb, class shares, out/back time and the walk-back (turn-around) limit."""
    rows = np.array([p[0] for p in path]); cols = np.array([p[1] for p in path])
    elev = z[rows, cols]
    dr, dc = np.diff(rows), np.diff(cols)
    flat = np.hypot(dc * dx_rows[rows[:-1]], dr * dy)
    dz = np.diff(elev)
    d3 = np.hypot(flat, dz)
    seg_cls = np.minimum(np.maximum(cls[rows[:-1], cols[:-1]], cls[rows[1:], cols[1:]]), HARD)
    spd = np.array([speed_kmh[int(k)] for k in seg_cls]) * 1000.0
    t_out = d3 / spd + np.clip(dz, 0, None) / naismith_m       # walking away from base
    t_back = d3 / spd + np.clip(-dz, 0, None) / naismith_m     # same segment, walked home
    cum_out = np.concatenate([[0], np.cumsum(t_out)])
    home_from = np.concatenate([[0], np.cumsum(t_back)])       # time from vertex i back to start
    cum_km = np.concatenate([[0], np.cumsum(d3)]) / 1000
    # walk-back limit: furthest vertex where (time to get there) + (time to get home) <= budget
    ok = np.where(cum_out + home_from <= budget_h)[0]
    turn = int(ok.max())
    total = float(cum_out[-1] + home_from[-1])
    raw_cls = cls[rows, cols]
    route_slope = slope[rows, cols]
    return {
        "distance_km": round(float(cum_km[-1]), 3),
        "elev_gain_m": round(float(np.clip(dz, 0, None).sum()), 1),
        "elev_loss_m": round(float(-np.clip(dz, None, 0).sum()), 1),
        "max_slope_deg": round(float(np.nanmax(route_slope)), 1),
        "class_percent_by_distance": {CLASS_NAMES[k]: round(100 * float(d3[seg_cls == k].sum() / d3.sum()), 1)
                                      for k in (EASY, MEDIUM, HARD)},
        "nogo_cells_on_route": int((raw_cls == NOGO).sum()),
        "time_out_h": round(float(cum_out[-1]), 2),
        "time_back_h": round(float(home_from[-1]), 2),
        "time_round_trip_h": round(total, 2),
        "budget_h": round(budget_h, 2),
        "fits_eva": bool(total <= budget_h),
        "turnaround_index": turn,
        "turnaround_km": round(float(cum_km[turn]), 3),
        "turnaround_is_goal": bool(turn == len(path) - 1),
        "slack_h": round(budget_h - total, 2),
    }, {
        "km": np.round(cum_km, 3).tolist(), "elev_m": np.round(elev, 1).tolist(),
        "slope_deg": np.round(route_slope, 1).tolist(), "class": raw_cls.astype(int).tolist(),
        "t_out_h": np.round(cum_out, 3).tolist(), "t_home_h": np.round(home_from, 3).tolist(),
    }


# ------------------------------------------------------------------ helpers
def _speeds(s):
    return {EASY: setting(s, "walking.speed_easy"), MEDIUM: setting(s, "walking.speed_medium"),
            HARD: setting(s, "walking.speed_hard")}


def _option_factor(option, cls, sci_factor, s):
    if option == "fastest":
        return None, 1.0
    if option == "safest":
        f = np.ones(cls.shape)
        f[cls == MEDIUM] = setting(s, "routing.safest_factor_medium")
        f[cls == HARD] = setting(s, "routing.safest_factor_hard")
        return f, 1.0
    if option == "science":
        return sci_factor, float(sci_factor.min())
    raise ValueError(option)


def _search(option, area, speeds, naismith, s):
    """Run the route search for one option on one terrain grid. Returns (path, hard_cells_blocked).

    SAFEST first tries with hard cells blocked completely; only if no such path exists does it fall
    back to allowing hard cells at the safest_factor_hard penalty.
    """
    f, _ = _option_factor(option, area["cls"], area["sci"], s)
    edges = area_edges(area, speeds, naismith)
    shape, a, b = area["cls"].shape, area["start"], area["goal"]
    if option == "safest":
        path = shortest_path(shape, edges, a, b, f, allowed=area["cls"] != HARD)
        if path is not None:
            return path, True
    return shortest_path(shape, edges, a, b, f), False


def area_edges(area, speeds, naismith):
    """Step list of an area, built once and cached in the area dict (all route options reuse it)."""
    if "_edges" not in area:
        area["_edges"] = edge_list(area["z"], area["cls"], area["dx"], area["dy"], speeds, naismith,
                                   force=(area["start"], area["goal"]), restrict=area.get("allowed"))
    return area["_edges"]


def _path_lonlat(path, grid):
    rows = np.array([p[0] for p in path]); cols = np.array([p[1] for p in path])
    lon, lat = grid.rowcol_to_lonlat(rows, cols)
    return [[round(float(a), 6), round(float(b), 6)] for a, b in zip(lon, lat)]


def _plane_slope_3x3(z, dx_rows, dy):
    """Slope (deg) of the least-squares plane through each 3x3 window (Prewitt). Any NaN -> NaN.
    Same method that matched rover tilt best at walker scale in Phase 2."""
    h, w = z.shape
    pad = np.pad(z, 1, constant_values=np.nan)
    sx = np.zeros((h, w), "float32"); sy = np.zeros((h, w), "float32")
    for d in (-1, 0, 1):
        sx += pad[1 + d:1 + d + h, 2:] - pad[1 + d:1 + d + h, :-2]   # right minus left column
        sy += pad[2:, 1 + d:1 + d + w] - pad[:-2, 1 + d:1 + d + w]   # lower minus upper row
    gx = sx / (6.0 * dx_rows.reshape(-1, 1).astype("float32"))
    gy = sy / (6.0 * dy)
    return np.degrees(np.arctan(np.hypot(gx, gy)))


def _blocks(a, n, how):
    h, w = (a.shape[0] // n) * n, (a.shape[1] // n) * n
    b = a[:h, :w].reshape(h // n, n, w // n, n)
    return getattr(np, how)(b, axis=(1, 3))


# ------------------------------------------------------------------ HiRISE corridor
def hirise_corridor(s, ctx_routes_ll, start_ll, goal_ll, priorities, options, units=None):
    """Load the 1 m DTM only around the CTX routes, build walker-scale classes on 3 m cells.
    units: optional GeoDataFrame of map units (any CRS) so it is not re-read from disk."""
    half = setting(s, "routing.hirise_corridor_halfwidth")
    n = int(setting(s, "routing.hirise_cell"))
    with rasterio.open(RAW["hirise_dtm"]) as src:
        full = DemGrid.from_dataset(src)
        lines = []
        for ll in ctx_routes_ll:
            x, y = full.lonlat_to_xy(*zip(*ll))
            lines.append(LineString(zip(x, y)).buffer(half))
        corridor = shapely.union_all(lines)
        minx, miny, maxx, maxy = corridor.bounds
        win = from_bounds(minx - 10, miny - 10, maxx + 10, maxy + 10, transform=src.transform)
        win = win.intersection(Window(0, 0, src.width, src.height)).round_offsets().round_lengths()
    z1, g1 = read_dem(RAW["hirise_dtm"], win)
    z1 = z1.astype("float32")
    dx1 = g1.ground_dx().astype("float32")
    slope1 = _plane_slope_3x3(z1, dx1, abs(g1.transform.e))
    nodata_1m = int(np.isnan(z1).sum())
    cls1 = classify_slope(slope1, *class_thresholds(s))
    del z1
    # 3 m cells: worst class, steepest slope, mean elevation (NaN-safe)
    cls3 = _blocks(cls1, n, "max")              # 255 (no data) is also the 'worst'
    slope3 = _blocks(np.nan_to_num(slope1, nan=-1.0), n, "max").astype("float64")
    slope3[slope3 < 0] = np.nan
    del slope1, cls1
    z_full, _ = read_dem(RAW["hirise_dtm"], win)
    with np.errstate(all="ignore"):
        z3 = _blocks(z_full, n, "nanmean")
    del z_full
    t3 = g1.transform @ rasterio.Affine.scale(n)
    g3 = DemGrid(g1.crs.to_wkt(), t3, z3.shape[1], z3.shape[0])
    allowed = rasterize([(corridor, 1)], out_shape=z3.shape, transform=t3, fill=0, dtype="uint8").astype(bool)
    sci = None
    if "science" in options:
        u = units.to_crs(g3.crs.to_wkt()) if units is not None else science.read_units(g3.crs.to_wkt())
        sci = science.science_factor_grid(u, priorities, setting(s, "routing.science_bonus"), t3, z3.shape)
    start = tuple(int(v) for v in g3.lonlat_to_rowcol(*start_ll))
    goal = tuple(int(v) for v in g3.lonlat_to_rowcol(*goal_ll))
    info = {"window_m": [int(win.width), int(win.height)], "cell_m": n, "corridor_halfwidth_m": half,
            "cells_in_corridor": int(allowed.sum()), "nodata_1m_pixels": nodata_1m}
    return {"z": z3, "grid": g3, "dx": g3.ground_dx(), "dy": abs(t3.e), "slope": slope3, "cls": cls3,
            "start": start, "goal": goal, "sci": sci, "allowed": allowed, "info": info}


def sample_along(ll, area):
    """Class and slope of the HiRISE 3 m cells under a lon/lat polyline (densified to ~1 cell)."""
    g = area["grid"]
    x, y = g.lonlat_to_xy(*zip(*ll))
    line = LineString(zip(x, y))
    step = abs(g.transform.a)
    pts = [line.interpolate(d) for d in np.arange(0, line.length, step)]
    xs = np.array([p.x for p in pts]); ys = np.array([p.y for p in pts])
    lon, lat = g.xy_to_lonlat(xs, ys)
    r, c = g.lonlat_to_rowcol(lon, lat)
    ok = g.inside(r, c)
    cl = np.full(len(r), CLASS_NODATA); sl = np.full(len(r), np.nan)
    cl[ok] = area["cls"][r[ok], c[ok]]; sl[ok] = area["slope"][r[ok], c[ok]]
    km = np.arange(len(r)) * step / 1000
    return cl, sl, km


def _stretches(cl, km, bad=(HARD, NOGO)):
    """Continuous stretches whose class is in `bad`, as [start_km, end_km, worst class]."""
    out, i = [], 0
    while i < len(cl):
        if cl[i] in bad:
            j = i
            while j + 1 < len(cl) and cl[j + 1] in bad:
                j += 1
            out.append({"from_km": round(float(km[i]), 3), "to_km": round(float(km[j]), 3),
                        "worst": CLASS_NAMES[int(cl[i:j + 1].max())]})
            i = j + 1
        else:
            i += 1
    return out


# ------------------------------------------------------------------ pure building blocks (used by API + batch)
def speeds_and_budget(s, eva_limit_h=None):
    """Walking speeds, Naismith constant and EVA budget (limit x (1 - reserve)) from settings."""
    limit = setting(s, "eva.limit") if eva_limit_h is None else float(eva_limit_h)
    return _speeds(s), setting(s, "walking.naismith_climb_per_hour"), limit * (1 - setting(s, "eva.reserve_fraction"))


def route_result(path, area, speeds, naismith, budget, dem_label, hard_blocked):
    """Numbers + lon/lat line + per-point profile for one found path."""
    st, prof = route_stats(path, area["z"], area["cls"], area["slope"], area["dx"], area["dy"],
                           speeds, naismith, budget)
    ll = _path_lonlat(path, area["grid"])
    st["turnaround_lonlat"] = ll[st["turnaround_index"]]
    st["hard_cells_blocked"] = hard_blocked
    return {"dem": dem_label, "coordinates": ll, "stats": st, "profile": prof}


def plan_on_area(area, options, s, speeds, naismith, budget, dem_label):
    """Run every route option on one terrain area. Returns {option: result or None}.
    area needs: z, cls, slope, dx, dy, grid, start, goal, sci (factor grid or None), optional allowed."""
    out = {}
    for opt in options:
        t0 = time.time()
        path, hard_blocked = _search(opt, area, speeds, naismith, s)
        if path is None:
            out[opt] = None
            continue
        res = route_result(path, area, speeds, naismith, budget, dem_label, hard_blocked)
        res["search_seconds"] = round(time.time() - t0, 2)
        out[opt] = res
    return out


def _near_mask(path, shape, radius_px):
    """Cells within radius_px of a path (a disk-shaped 'brush' dragged along it)."""
    from scipy.ndimage import binary_dilation
    m = np.zeros(shape, bool)
    rows, cols = zip(*path)
    m[list(rows), list(cols)] = True
    r = max(1, int(round(radius_px)))
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    return binary_dilation(m, structure=(yy * yy + xx * xx) <= r * r)


def alternatives(area, s, speeds, naismith, budget, dem_label, count=None):
    """Up to `count` clearly different routes between the area's start and goal (penalty method).

    Route A is the quickest. For each next route, every cell within buffer_m of the routes found so far
    costs `penalty` times more, the search runs again, and the result is kept only if at most
    max_overlap of it runs near an earlier route. The penalty is used only to FIND the route: the numbers
    returned are real walking times. Returns a list of results (route_result dicts + overlap info).
    """
    count = int(setting(s, "alternatives.count") if count is None else count)
    penalty = float(setting(s, "alternatives.penalty"))
    max_overlap = float(setting(s, "alternatives.max_overlap"))
    radius_px = setting(s, "alternatives.buffer_m") / float(np.mean(area["dx"]))
    shape, a, b = area["cls"].shape, area["start"], area["goal"]
    edges = area_edges(area, speeds, naismith)
    t0 = time.time()
    first = shortest_path(shape, edges, a, b)
    if first is None:
        return []
    found, masks = [first], [_near_mask(first, shape, radius_px)]
    factor = np.ones(shape)
    tries = 0
    while len(found) < count and tries < 3 * count:
        tries += 1
        factor[masks[-1]] *= penalty               # make ground near the latest route more expensive
        path = shortest_path(shape, edges, a, b, factor)
        if path is None:
            break
        rows, cols = zip(*path)
        overlap = max(float(m[rows, cols].mean()) for m in masks)
        if overlap <= max_overlap:
            found.append(path)
        masks.append(_near_mask(path, shape, radius_px))   # penalise it too, so the next try goes elsewhere
    out = []
    for i, path in enumerate(found):
        res = route_result(path, area, speeds, naismith, budget, dem_label, False)
        rows, cols = zip(*path)
        res["overlap_with_earlier"] = 0.0 if i == 0 else round(
            max(float(masks_i[rows, cols].mean()) for masks_i in [_near_mask(p, shape, radius_px) for p in found[:i]]), 2)
        res["search_seconds"] = round(time.time() - t0, 2)
        out.append(res)
    return out


def hirise_check(ll, hi):
    """How a (CTX) route looks on the HiRISE walker-scale classes."""
    cl, sl, km = sample_along(ll, hi)
    n_ok = max(1, int((cl != CLASS_NODATA).sum()))
    return {"ctx_route_seen_by_hirise": {CLASS_NAMES[k]: round(100 * float((cl == k).sum()) / n_ok, 1)
                                         for k in CLASS_NAMES},
            "no_data_percent": round(100 * float((cl == CLASS_NODATA).mean()), 1),
            "max_slope_deg": None if np.all(np.isnan(sl)) else round(float(np.nanmax(sl)), 1),
            "hard_or_nogo_stretches": _stretches(cl, km)}


def refine_hirise(s, ctx_routes_ll, start_ll, goal_ll, options, speeds, naismith, budget,
                  priorities=None, units=None):
    """Re-plan each option inside a corridor around the CTX routes on the 1 m DTM.
    Returns (results {option: result or None}, checks {option: hirise_check}, info)."""
    t0 = time.time()
    hi = hirise_corridor(s, list(ctx_routes_ll.values()), start_ll, goal_ll, priorities or {}, options, units)
    checks = {opt: hirise_check(ll, hi) for opt, ll in ctx_routes_ll.items()}
    results = plan_on_area(hi, options, s, speeds, naismith, budget, "hirise_1m_corridor")
    hi["info"]["seconds"] = round(time.time() - t0, 1)
    return results, checks, hi["info"], hi


# ------------------------------------------------------------------ main (batch pipeline)
def ctx_area(data, start_ll, goal_ll, options, s):
    """CTX search area (crop of the in-memory DEM) around start and goal, ready for plan_on_area."""
    area = crop(data, [start_ll, goal_ll], setting(s, "routing.search_margin"))
    g = area["grid"]
    area["start"] = tuple(int(v) for v in g.lonlat_to_rowcol(*start_ll))
    area["goal"] = tuple(int(v) for v in g.lonlat_to_rowcol(*goal_ll))
    area["sci"] = None
    if "science" in options:
        area["sci"] = science.science_factor_grid(data.units, data.priorities, setting(s, "routing.science_bonus"),
                                                  g.transform, area["z"].shape)
    return area


def available_options(priorities):
    """SCIENCE needs at least one unit with a team priority above 1."""
    return ["fastest", "safest"] + (["science"] if any(p > 1 for p, _ in priorities.values()) else [])


def run(data=None):
    s = data.settings if data else load_settings()
    data = data or load_appdata(s)
    speeds, naismith, budget = speeds_and_budget(s)
    start_ll = (setting(s, "route.start_lon"), setting(s, "route.start_lat"))
    goal_ll = (setting(s, "route.goal_lon"), setting(s, "route.goal_lat"))

    options = available_options(data.priorities)
    if "science" not in options:
        print("  SCIENCE route skipped: config/science_priority.csv has no priorities > 1 yet "
              "(team decision - see Phase 4).")
    print(f"Start {start_ll}  ->  goal {goal_ll};  EVA budget {budget:.2f} h "
          f"({setting(s, 'eva.limit')} h x (1 - {setting(s, 'eva.reserve_fraction')}) reserve)")
    ctx = ctx_area(data, start_ll, goal_ll, options, s)
    print(f"  CTX search area {ctx['z'].shape[1]} x {ctx['z'].shape[0]} cells of ~20 m")

    features, profiles, report = [], {}, {}
    ctx_res = plan_on_area(ctx, options, s, speeds, naismith, budget, "ctx_20m")
    ctx_ll = {}
    for opt, res in ctx_res.items():
        if res is None:
            print(f"  {opt}: NO ROUTE FOUND on CTX"); continue
        ctx_ll[opt] = res["coordinates"]
        report[f"{opt}_ctx"] = res["stats"]; profiles[f"{opt}_ctx"] = res["profile"]
        features.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": res["coordinates"]},
                         "properties": {"option": opt, "dem": "ctx_20m", **res["stats"]}})
        _print_route(f"{opt.upper()} (CTX 20 m)", res["stats"], res["search_seconds"])

    print("\nHiRISE 1 m corridor check (walker-scale slope, 3x3 px, worst class per 3 m cell)")
    hi_res, checks, info, hi = refine_hirise(s, ctx_ll, start_ll, goal_ll, options, speeds, naismith, budget,
                                             data.priorities, data.units)
    print(f"  HiRISE corridor: window {info['window_m'][0]} x {info['window_m'][1]} m, {info['cells_in_corridor']:,} "
          f"cells of {info['cell_m']} m inside +/-{info['corridor_halfwidth_m']} m; 1 m no-data pixels: "
          f"{info['nodata_1m_pixels']:,}; {info['seconds']} s")
    for opt, res in hi_res.items():
        c = checks.get(opt)
        if c:
            print(f"  CTX {opt} route seen at 1 m: " + ", ".join(f"{k} {v}%" for k, v in c["ctx_route_seen_by_hirise"].items())
                  + f"; max slope {c['max_slope_deg']} deg; {len(c['hard_or_nogo_stretches'])} hard/no-go stretches")
        if res is None:
            print(f"  {opt}: NO ROUTE inside the HiRISE corridor (blocked) - keep CTX route, see stretches")
            if c:
                c["refined"] = None
            continue
        report[f"{opt}_hirise"] = res["stats"]; profiles[f"{opt}_hirise"] = res["profile"]
        if c:
            c["refined"] = f"{opt}_hirise"
        features.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": res["coordinates"]},
                         "properties": {"option": opt, "dem": "hirise_1m_corridor", **res["stats"]}})
        _print_route(f"{opt.upper()} refined (HiRISE 3 m cells)", res["stats"], res["search_seconds"])

    keys = ["walking.speed_easy", "walking.speed_medium", "walking.speed_hard", "walking.naismith_climb_per_hour",
            "eva.limit", "eva.reserve_fraction", "terrain.slope_easy_max", "terrain.slope_medium_max",
            "terrain.slope_hard_max", "routing.search_margin", "routing.safest_factor_medium",
            "routing.safest_factor_hard", "routing.science_bonus", "routing.hirise_corridor_halfwidth",
            "routing.hirise_slope_window", "routing.hirise_cell", "route.start_lon", "route.start_lat",
            "route.goal_lon", "route.goal_lat"]
    prov = provenance(["ctx_dem", "hirise_dtm", "geologic_gdb"], keys, s)
    gj = {"type": "FeatureCollection", "features": features, "provenance": prov}
    (OUTPUTS / "route_options.geojson").write_text(json.dumps(gj), encoding="utf-8")
    write_json({"profiles": profiles, "_provenance": prov}, "route_profiles.json")
    write_json({"routes": report, "hirise_check": checks, "options_run": options, "_provenance": prov},
               "routing_report.json")
    print("\nSaved outputs/route_options.geojson, route_profiles.json, routing_report.json")
    _figures(ctx, hi, features, profiles, start_ll, goal_ll)
    return report, checks


def _print_route(name, st, secs):
    cp = st["class_percent_by_distance"]
    print(f"\n  {name}   [search {secs:.1f} s]")
    print(f"    distance {st['distance_km']} km | climb +{st['elev_gain_m']} m / -{st['elev_loss_m']} m | "
          f"max slope {st['max_slope_deg']} deg")
    print(f"    easy {cp['easy']}% / medium {cp['medium']}% / hard {cp['hard']}% (by distance)")
    print(f"    time out {st['time_out_h']} h + back {st['time_back_h']} h = {st['time_round_trip_h']} h "
          f"-> {'FITS' if st['fits_eva'] else 'EXCEEDS'} budget {st['budget_h']} h (slack {st['slack_h']} h)")
    tp = "the goal" if st["turnaround_is_goal"] else f"km {st['turnaround_km']}"
    print(f"    walk-back limit: turn around at {tp}")


def _figures(ctx, hi, features, profiles, start_ll, goal_ll):
    import geopandas as gpd
    import matplotlib.pyplot as plt
    from matplotlib.colors import BoundaryNorm, ListedColormap
    FIGURES.mkdir(exist_ok=True)
    cmap = ListedColormap(["#2e8b57", "#f0c419", "#e67e22", "#c0392b"])
    norm = BoundaryNorm([-0.5, 0.5, 1.5, 2.5, 3.5], 4)
    colors = {"fastest": "#1f4e9c", "safest": "#00a0a0", "science": "#8e24aa"}
    rover = gpd.read_file(RAW["rover_path"]).geometry.iloc[0]

    def draw(ax, area, dem_tag, title):
        g = area["grid"]
        cl = np.where(area["cls"] == CLASS_NODATA, np.nan, area["cls"]).astype(float)
        if "allowed" in area:
            cl[~area["allowed"]] = np.nan
        ax.imshow(cl, cmap=cmap, norm=norm, alpha=0.55, interpolation="nearest")
        r, c = g.lonlat_to_rowcol(*zip(*rover.coords))
        ax.plot(c, r, color="#555", lw=1, ls="--", label="Perseverance path")
        for f in features:
            if f["properties"]["dem"].startswith(dem_tag):
                r, c = g.lonlat_to_rowcol(*zip(*f["geometry"]["coordinates"]))
                p = f["properties"]
                ax.plot(c, r, color=colors[p["option"]], lw=2,
                        label=f"{p['option']}: {p['distance_km']} km, {p['time_round_trip_h']} h round trip")
        for (lon, lat), m, lab in ((start_ll, "o", "start (base)"), (goal_ll, "*", "goal")):
            r, c = g.lonlat_to_rowcol(lon, lat)
            ax.scatter(c, r, marker=m, s=120, color="white", edgecolor="black", zorder=5, label=lab)
        ax.set_title(title); ax.set_xticks([]); ax.set_yticks([]); ax.legend(fontsize=7, loc="lower left")

    fig, ax = plt.subplots(2, 1, figsize=(13, 12))
    draw(ax[0], ctx, "ctx", "Route options on CTX 20 m classes (green easy, yellow medium, orange hard, red no-go)")
    draw(ax[1], hi, "hirise", "Refined inside the HiRISE corridor (1 m slope, worst class per 3 m cell)")
    plt.tight_layout(); plt.savefig(FIGURES / "route_options.png", dpi=110); plt.close(fig)

    fig, ax = plt.subplots(figsize=(11, 4))
    for k, p in profiles.items():
        opt, dem = k.split("_")
        ax.plot(p["km"], p["elev_m"], color=colors[opt], ls="-" if dem == "hirise" else ":",
                label=f"{opt} ({'HiRISE' if dem == 'hirise' else 'CTX'})")
    ax.set_xlabel("distance from base (km)"); ax.set_ylabel("elevation (m, MOLA geoid)")
    ax.set_title("Elevation profiles"); ax.legend(fontsize=8)
    plt.tight_layout(); plt.savefig(FIGURES / "route_profiles.png", dpi=110); plt.close(fig)
    print("Saved figures/route_options.png, figures/route_profiles.png")


if __name__ == "__main__":
    run()
