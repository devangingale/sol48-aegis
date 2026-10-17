"""Phase D: everywhere a walker can reach from a start point and still get back within the EVA budget.

Method (pure function, CTX 20 m):
1. Dijkstra from the start over the walking-time graph -> time OUT to every cell.
2. Dijkstra from the start over the REVERSED graph -> time BACK from every cell to the start
   (different from the time out, because climbing costs more than descending).
3. Round trip = out + back. A cell is reachable if round trip <= budget (limit x (1 - reserve)).
   The quickest way out and the quickest way back may be different paths.
4. Rings (isochrones): outlines of "round trip <= 1 h, 2 h, ..." drawn on 60 m cells.
5. Suggested science stops: in each geologic unit, the reachable point (at least explore_min_stop_km from
   the start) with the shortest round trip;
   ranked by team priority (high first), then by time. One suggestion per unit.
"""
import math
import time

import numpy as np
import shapely
from affine import Affine
from rasterio.features import rasterize, shapes
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from shapely.geometry import Point, mapping, shape
from shapely.ops import transform as shp_transform

from backend import routing
from backend.context import crop
from backend.io_utils import setting


def round_trip_times(area, speeds, naismith, budget_h):
    """Out, back and round-trip hours for every cell of the area (inf = not reachable within budget)."""
    h, w = area["cls"].shape
    src, dst, cost = routing.edge_list(area["z"], area["cls"], area["dx"], area["dy"], speeds, naismith,
                                       force=(area["start"],))
    g = csr_matrix((cost, (src, dst)), shape=(h * w, h * w))
    s_i = area["start"][0] * w + area["start"][1]
    out = dijkstra(g, directed=True, indices=s_i, limit=budget_h)
    back = dijkstra(g.T.tocsr(), directed=True, indices=s_i, limit=budget_h)
    return out.reshape(h, w), back.reshape(h, w), (out + back).reshape(h, w)


def _block_max(a, n):
    h, w = (a.shape[0] // n) * n, (a.shape[1] // n) * n
    return a[:h, :w].reshape(h // n, n, w // n, n).max(axis=(1, 3))


def rings(total, grid, step_h, budget_h, cell, simplify_m):
    """Nested polygons of 'round trip <= T' for T = step, 2*step, ..., and the budget itself (lon/lat)."""
    coarse = _block_max(total, cell)                       # slowest cell of each block: never overstates reach
    t = grid.transform @ Affine.scale(cell)
    levels = [k * step_h for k in range(1, int(budget_h // step_h) + 1)]
    if not levels or abs(levels[-1] - budget_h) > 1e-6:
        levels.append(budget_h)

    def to_ll(x, y, z=None):
        lon, lat = grid.xy_to_lonlat(np.asarray(x), np.asarray(y))
        return np.asarray(lon), np.asarray(lat)

    feats = []
    cell_km2 = (abs(t.a) * abs(t.e)) / 1e6
    for lv in levels:
        mask = (coarse <= lv).astype("uint8")
        if not mask.any():
            continue
        polys = [shape(g) for g, v in shapes(mask, mask=mask.astype(bool), transform=t) if v == 1]
        geom = shapely.union_all(polys).simplify(simplify_m)
        geom_ll = shp_transform(to_ll, geom)
        feats.append({"type": "Feature", "geometry": mapping(geom_ll),
                      "properties": {"max_round_trip_h": round(lv, 2), "is_budget": abs(lv - budget_h) < 1e-6,
                                     "area_km2": round(float(mask.sum()) * cell_km2, 2)}})
    return {"type": "FeatureCollection", "features": feats}


def suggest_stops(data, area, out_t, back_t, total, budget_h, stop_h, top_n, min_km=0.0):
    """Best reachable point per geologic unit (at least min_km from the start), ranked by team priority
    then round-trip time."""
    g = area["grid"]
    units = data.units
    if units is None or not len(units):
        return []
    symbols = sorted(units["symbol"].unique())
    code = {sym: i + 1 for i, sym in enumerate(symbols)}
    lab = rasterize([(geom, code[sym]) for sym, geom in zip(units["symbol"], units.geometry) if geom is not None],
                    out_shape=total.shape, transform=g.transform, fill=0, dtype="int32")
    ok = np.isfinite(total) & (total + stop_h <= budget_h)
    h, w = total.shape
    rr, cc = np.mgrid[0:h, 0:w]
    r0, c0 = area["start"]
    dist_km = np.hypot((cc - c0) * area["dx"][:, None], (rr - r0) * area["dy"]) / 1000
    ok &= dist_km >= min_km
    out = []
    for sym, k in code.items():
        m = ok & (lab == k)
        if not m.any():
            continue
        i = int(np.argmin(np.where(m, total, np.inf)))
        r, c = divmod(i, total.shape[1])
        lon, lat = g.rowcol_to_lonlat(r, c)
        x, y = g.lonlat_to_xy(float(lon), float(lat))
        near = ""
        if data.places is not None and len(data.places):
            d = data.places.distance(Point(x, y))
            near = str(data.places.loc[d.idxmin(), "TYPE"]) if d.min() <= setting(data.settings, "science.label_radius") else ""
        pr, why = data.priorities.get(sym, (None, ""))
        name = str(units.loc[units["symbol"] == sym, "name"].iloc[0])
        sx, sy = g.lonlat_to_xy(*g.rowcol_to_lonlat(*area["start"]))
        out.append({"unit_symbol": sym, "unit_name": name, "priority": pr, "reason": why,
                    "lon": round(float(lon), 6), "lat": round(float(lat), 6), "near_feature": near,
                    "straight_km": round(math.hypot(x - sx, y - sy) / 1000, 3),
                    "time_out_h": round(float(out_t[r, c]), 2), "time_back_h": round(float(back_t[r, c]), 2),
                    "round_trip_h": round(float(total[r, c]), 2),
                    "round_trip_with_stop_h": round(float(total[r, c]) + stop_h, 2)})
    out.sort(key=lambda s: (-(s["priority"] or 0), s["round_trip_h"]))
    for rank, s in enumerate(out, 1):
        s["rank"] = rank
    return out[:top_n]


def explore(data, start_ll, eva_limit_h=None, tier=None):
    """Pure: reachability rings + suggested stops for a (walkable) start point, on the given data tier."""
    from backend import tiers
    tier = tier or tiers.JEZERO
    s = data.settings
    t0 = time.time()
    speeds, naismith, budget = routing.speeds_and_budget(s, eva_limit_h)
    # farthest possible reach: half the budget walking out at top speed on flat ground
    radius_m = budget / 2 * max(speeds.values()) * 1000
    area = tiers.with_ends(tiers.area(data, tier, [start_ll], radius_m), start_ll)
    out_t, back_t, total = round_trip_times(area, speeds, naismith, budget)
    total = np.where(total <= budget, total, np.inf)
    reach = np.isfinite(total)
    cell_km2 = float(np.mean(area["dx"])) * area["dy"] / 1e6
    g = area["grid"]
    rr, cc = np.nonzero(reach)
    sx, sy = g.lonlat_to_xy(*start_ll)
    xs, ys = g.transform.c + (cc + 0.5) * g.transform.a, g.transform.f + (rr + 0.5) * g.transform.e
    far = float(np.max(np.hypot(xs - sx, ys - sy))) / 1000 if len(rr) else 0.0
    cell = int(setting(s, "api.explore_cell")) if tier == tiers.JEZERO else 1   # 200 m cells are coarse already
    ring_fc = rings(total, g, setting(s, "api.explore_ring_step_h"), budget, cell,
                    setting(s, "api.explore_simplify_m"))
    stop_h = setting(s, "eva.stop_duration") / 60
    stops = [] if tier != tiers.JEZERO else suggest_stops(
        data, area, out_t, back_t, total, budget, stop_h, int(setting(s, "api.explore_top_stops")),
        setting(s, "api.explore_min_stop_km"))
    hit_edge = bool(reach[0, :].any() or reach[-1, :].any() or reach[:, 0].any() or reach[:, -1].any())
    return {"budget_h": round(budget, 2), "reachable_area_km2": round(float(reach.sum()) * cell_km2, 2),
            "farthest_reach_km": round(far, 2), "rings": ring_fc, "suggested_stops": stops,
            "search_area_cells": list(total.shape), "reaches_search_edge": hit_edge,
            "compute_seconds": round(time.time() - t0, 2)}
