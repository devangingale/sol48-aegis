"""What each API endpoint does, as plain functions (no web server needed, easy to test).

backend/api.py only turns HTTP requests into calls to these functions and their dicts into JSON.
"""
import copy
import json
import math
import time
from collections import OrderedDict

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components

from backend import dust, explore as explore_mod, overlay, routing, science, sun, tiers, visibility
from backend.context import crop
from backend.io_utils import setting
from backend.point import UserError, point_info, snap_point
from backend.terrain import CLASS_NAMES, CLASS_NODATA, normalize_lon

OPTION_NOTES = {"fastest": "quickest walk under our cost rules",
                "safest": "avoids hard (15-20 deg) slopes completely if possible, penalises medium slopes",
                "science": "prefers walking through map units with high team priority"}


# ------------------------------------------------------------------ helpers
def jsonable(o):
    """Turn numpy scalars / arrays (and tuples) into plain Python so FastAPI can send them."""
    if isinstance(o, dict):
        return {str(k): jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [jsonable(v) for v in o]
    if isinstance(o, np.ndarray):
        return jsonable(o.tolist())
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating):
        return None if np.isnan(o) else float(o)
    if isinstance(o, float) and math.isnan(o):
        return None
    return o


class ResponseCache:
    """Remembers the last N responses; identical requests are answered from memory."""

    def __init__(self, size):
        self.size, self.store = size, OrderedDict()

    def get(self, key):
        if key in self.store:
            self.store.move_to_end(key)
            return copy.deepcopy(self.store[key])
        return None

    def put(self, key, value):
        self.store[key] = copy.deepcopy(value)
        self.store.move_to_end(key)
        while len(self.store) > self.size:
            self.store.popitem(last=False)


def _flat_settings(s):
    out = []
    for section, entries in s.items():
        for key, e in entries.items():
            if isinstance(e, dict) and "value" in e:
                out.append({"key": f"{section}.{key}", "value": e["value"], "unit": e["unit"],
                            "source": e["source"], "reason": e["reason"], "status": e.get("status", "agreed")})
    return out


def _distance_km(data, a, b):
    xa, ya = data.grid.lonlat_to_xy(*a)
    xb, yb = data.grid.lonlat_to_xy(*b)
    return math.hypot(xb - xa, yb - ya) / 1000


# ------------------------------------------------------------------ /api/info
def _clickable(data):
    """[west, south, east, north] where clicks are accepted (whole Mars band if the global DEM is installed)."""
    if data.global_dem is None:
        return data.bounds_ll
    lim = setting(data.settings, "global_tier.max_abs_latitude")
    return [-180.0, -lim, 180.0, lim]


def _tiers_info(data):
    out = [{**tiers.describe(data, tiers.JEZERO), "bounds_lonlat": data.bounds_ll}]
    if data.global_dem is not None:
        out.append({**tiers.describe(data, tiers.GLOBAL), "bounds_lonlat": _clickable(data)})
    return out


def info(data):
    s = data.settings
    w, so, e, n = data.bounds_ll
    hb = data.hirise_bounds_ll
    options = routing.available_options(data.priorities)
    return jsonable({
        "name": "Marswalk API", "version": "1.0",
        "coordinates": "lon/lat in degrees, east-positive longitude, Mars 2000 sphere",
        "map": {"bounds_lonlat": [w, so, e, n], "bounds_order": "[west, south, east, north]",
                "dem": "ctx_20m", "resolution_m": round(abs(data.grid.transform.a), 2),
                "size_px": [data.grid.width, data.grid.height]},
        "clickable_bounds_lonlat": _clickable(data),
        "tiers": _tiers_info(data),
        "overlay": {"endpoint": "/api/overlay.png?west=&south=&east=&north=&width=", "layers": overlay.legend(),
                    "max_width_px": setting(s, "global_tier.overlay_max_px"),
                    "response_headers": ["X-Layer", "X-Data-Tier", "X-Resolution-M", "X-Bounds-Lonlat"]},
        "hirise": {"available": hb is not None, "resolution_m": 1.0,
                   "coverage": None if hb is None else {"type": "Polygon", "coordinates": [[
                       [hb[0], hb[1]], [hb[2], hb[1]], [hb[2], hb[3]], [hb[0], hb[3]], [hb[0], hb[1]]]]}},
        "seasons": {"ls_bins": [[lo, lo + 30] for lo in range(0, 360, 30)],
                    "dust_history_mars_years": sorted(int(k) for k in (data.dust or {}).get("global_storms", {})),
                    "sun_mars_years": "any Mars year (sun is computed, not looked up)",
                    "default": {"mars_year": setting(s, "sun.mars_year"), "ls": setting(s, "sun.target_ls")}},
        "defaults": {"eva_limit_h": setting(s, "eva.limit"), "reserve_fraction": setting(s, "eva.reserve_fraction"),
                     "start": {"lon": setting(s, "route.start_lon"), "lat": setting(s, "route.start_lat")},
                     "goal": {"lon": setting(s, "route.goal_lon"), "lat": setting(s, "route.goal_lat")}},
        "limits": {"max_straight_km": setting(s, "api.max_straight_km"),
                   "snap_radius_m": setting(s, "api.snap_radius_m")},
        "route_options": {o: OPTION_NOTES[o] for o in options},
        "science_route_available": "science" in options,
        "terrain_classes": {str(k): v for k, v in CLASS_NAMES.items()},
        "settings": _flat_settings(s),
    })


# ------------------------------------------------------------------ /api/point
def point(data, lon, lat, base=None):
    tier = tiers.pick(data, [(lon, lat)] + ([base] if base else []))
    out = tiers.point(data, tier, lon, lat, base)
    if out["walkable"] is False:
        try:
            out["nearest_walkable"] = tiers.snap(data, tier, lon, lat, setting(data.settings, "api.snap_radius_m"))
        except UserError as e:
            out["nearest_walkable"] = None
            out["note"] = str(e)
    return jsonable(out)


# ------------------------------------------------------------------ /api/route
def explain_no_path(area, speeds, naismith, hard_max):
    """Why no route exists: is the start or goal walled in, or is the way round outside the search box?"""
    src, dst, _ = routing.area_edges(area, speeds, naismith)
    h, w = area["cls"].shape
    g = csr_matrix((np.ones(len(src)), (src, dst)), shape=(h * w, h * w))
    _, label = connected_components(g, directed=False)
    labels = label.reshape(h, w)
    cell_km2 = float(np.mean(area["dx"])) * area["dy"] / 1e6

    def region(rc):
        lab = labels[rc]
        mask = labels == lab
        border = mask[0, :].any() or mask[-1, :].any() or mask[:, 0].any() or mask[:, -1].any()
        return mask.sum() * cell_km2, border

    a_km2, a_border = region(area["start"])
    b_km2, b_border = region(area["goal"])
    if not b_border and b_km2 < a_km2:
        return (f"The goal is enclosed by steep (>= {hard_max} deg) slopes or missing data: the walkable "
                f"ground around it is only {b_km2:.2f} km2. Pick a goal outside that enclosure.")
    if not a_border and a_km2 < b_km2:
        return (f"The start is enclosed by steep (>= {hard_max} deg) slopes or missing data: the walkable ground "
                f"around it is only {a_km2:.2f} km2. Pick a start outside that enclosure.")
    return ("No route exists inside the search area (straight line plus margin). Steep slopes block the "
            "direct way; a route around them may exist further out. Try a closer or different goal.")


def _route_key(req):
    r = copy.deepcopy(req)
    for k in ("start", "goal", "base"):
        if r.get(k):
            r[k] = {"lon": round(r[k]["lon"], 5), "lat": round(r[k]["lat"], 5)}
    return json.dumps(r, sort_keys=True)


def route(data, req, cache=None):
    """req: {start:{lon,lat}, goal:{lon,lat}, eva_limit_h, season, refine_hirise, base} (see docs/API.md)."""
    t0 = time.time()
    key = _route_key(req)
    if cache is not None:
        hit = cache.get(key)
        if hit is not None:
            hit["cached"] = True
            return hit
    s = data.settings
    warnings, notes = [], []
    limit = req.get("eva_limit_h") or setting(s, "eva.limit")
    speeds, naismith, budget = routing.speeds_and_budget(s, limit)
    radius = setting(s, "api.snap_radius_m")

    tier = tiers.pick(data, [(float(req[k]["lon"]), float(req[k]["lat"])) for k in ("start", "goal")])
    is_global = tier == tiers.GLOBAL
    if is_global:
        warnings.append("ESTIMATE ONLY: this route uses 200 m whole-Mars terrain data, which cannot show the "
                        "slopes a walker meets. Do not treat it as a safe route.")
    ends = {}
    for name in ("start", "goal"):
        p = req[name]
        ends[name] = tiers.snap(data, tier, float(p["lon"]), float(p["lat"]), radius, what=name)
        if ends[name].get("message"):
            warnings.append(ends[name]["message"])
    a = (ends["start"]["lon"], ends["start"]["lat"])
    b = (ends["goal"]["lon"], ends["goal"]["lat"])
    if is_global:
        straight = tiers.great_circle_km(a, b, setting(s, "visibility.mars_radius"))
    else:
        straight = _distance_km(data, a, b)
    max_km = setting(s, "api.max_straight_km")
    if straight > max_km:
        raise UserError(f"start and goal are {straight:.1f} km apart; the limit is {max_km} km straight-line "
                        "(longer than one EVA anyway). Pick a closer goal.")
    if straight < 0.05:
        raise UserError("start and goal are the same place (less than 50 m apart).")

    if is_global:
        options = ["fastest"]
        notes.append("Whole-Mars tier: only the FASTEST option (no SAFEST: 200 m data cannot judge safety), no "
                     "science stops (the geologic map covers Jezero only) and no 1 m refinement.")
        area = tiers.with_ends(tiers.area(data, tier, [a, b], setting(s, "routing.search_margin")), a, b)
    else:
        options = routing.available_options(data.priorities)
        if "science" not in options:
            notes.append("SCIENCE route not available: the team has not set science priorities > 1 yet "
                         "(config/science_priority.csv).")
        area = routing.ctx_area(data, a, b, options, s)
        area["dem"] = "ctx_20m"
    results = routing.plan_on_area(area, options, s, speeds, naismith, budget, area["dem"])

    # ---- optional 1 m refinement (falls back to CTX with a note)
    refined, hirise = {}, None
    if req.get("refine_hirise") and not is_global:
        found = {o: r for o, r in results.items() if r is not None}
        refined, hirise = _refine(data, found, a, b, options, speeds, naismith, budget)
        if hirise.get("note"):
            notes.append(hirise["note"])

    base = (normalize_lon(req["base"]["lon"]), req["base"]["lat"]) if req.get("base") else a
    if req.get("base") and tiers.pick(data, [base]) != tier and not is_global:
        raise UserError("the radio base must be inside the Jezero map when the route is.")
    out_opts, explanation = {}, None
    for opt in options:
        res = refined.get(opt) or results.get(opt)
        if res is None:
            explanation = explanation or explain_no_path(area, speeds, naismith, setting(s, "terrain.slope_hard_max"))
            out_opts[opt] = {"option": opt, "found": False, "explanation": explanation}
            continue
        out_opts[opt] = _option_payload(data, opt, res, budget, limit, tier)
        if hirise and hirise.get("ran"):
            out_opts[opt]["ctx_route_seen_at_1m"] = hirise["checks"].get(opt)
            if refined.get(opt) is None:
                out_opts[opt]["note"] += ("; 1 m refinement found no route inside the corridor, "
                                          "so this is the CTX 20 m route - check ctx_route_seen_at_1m")
        if not res["stats"]["fits_eva"]:
            warnings.append(f"{opt}: round trip {res['stats']['time_round_trip_h']} h does not fit the "
                            f"{budget:.1f} h budget; turn around at km {res['stats']['turnaround_km']} at the latest.")

    # ---- several clearly different routes to choose from (Route A = quickest)
    n_alt = req.get("alternatives")
    n_alt = setting(s, "alternatives.count") if n_alt is None else int(n_alt)
    alts = {}
    if n_alt > 0:
        for i, res in enumerate(routing.alternatives(area, s, speeds, naismith, budget, area["dem"], n_alt)):
            letter = "ABCDE"[i]
            alts[letter] = _option_payload(data, f"route_{letter}", res, budget, limit, tier)
            alts[letter].update({"label": f"Route {letter}" + (" (quickest)" if i == 0 else ""),
                                 "overlap_with_earlier": res["overlap_with_earlier"]})
        if len(alts) < n_alt:
            notes.append(f"Only {len(alts)} clearly different route(s) found (asked for {n_alt}): the terrain "
                         "leaves few other ways through.")
        if req.get("refine_hirise") and not is_global:
            notes.append("Route alternatives are planned on the 20 m CTX map (only the main options are refined at 1 m).")

    # ---- radio line of sight along every route (same DEM the route was planned on)
    t_los = time.time()
    _add_line_of_sight(data, out_opts, base, tier)
    _add_line_of_sight(data, alts, base, tier)
    los_seconds = round(time.time() - t_los, 2)

    # ---- season: dust history + sun / daylight window
    conditions = _conditions(data, a, req.get("season"), tier)
    warnings += conditions.pop("_warnings")
    for opt, o in list(out_opts.items()) + [(f"route {k}", v) for k, v in alts.items()]:
        if o.get("found") and conditions.get("sun"):
            need = o["science"]["stops_vs_time"][-1]["total_h"] if o["science"] else o["stats"]["time_round_trip_h"]
            o["fits_daylight"] = bool(need <= conditions["sun"]["window_earth_h"])
            if not o["fits_daylight"]:
                warnings.append(f"{opt}: walk + planned stops ({need} h) is longer than the daylight EVA window "
                                f"({conditions['sun']['window_earth_h']} h with sun >= "
                                f"{conditions['sun']['min_elevation_deg']} deg).")

    resp = {
        "request": req, "data_tier": tiers.describe(data, tier), "start": ends["start"], "goal": ends["goal"],
        "straight_line_km": round(straight, 3), "eva_limit_h": limit,
        "reserve_fraction": setting(s, "eva.reserve_fraction"), "budget_h": round(budget, 2),
        "options": out_opts, "alternatives": alts, "alternatives_summary": _compare(alts),
        "conditions": conditions,
        "line_of_sight_base": {"lon": base[0], "lat": base[1], "is_start": base == a},
        "hirise": hirise, "warnings": warnings, "notes": notes,
        "search_area_cells": list(area["z"].shape),
        "timing_seconds": {"line_of_sight": los_seconds,
                           "hirise_refinement": hirise.get("seconds") if hirise else None},
        "compute_seconds": round(time.time() - t0, 2), "cached": False,
    }
    resp = jsonable(resp)
    if cache is not None:
        cache.put(key, resp)
    return resp


def _compare(alts):
    """Which alternative is best for what - so the user can choose."""
    if not alts:
        return None

    def pick(key, best=min):
        vals = {k: key(v) for k, v in alts.items() if key(v) is not None}
        return best(vals, key=vals.get) if vals else None

    return {
        "quickest": pick(lambda v: v["stats"]["time_round_trip_h"]),
        "shortest": pick(lambda v: v["stats"]["distance_km"]),
        "least_climb": pick(lambda v: v["stats"]["elev_gain_m"]),
        "gentlest": pick(lambda v: v["stats"]["max_slope_deg"]),
        "best_radio_contact": pick(lambda v: (v.get("line_of_sight") or {}).get("los_percent_of_route_distance"), max),
        "table": [{"route": k, "distance_km": v["stats"]["distance_km"], "round_trip_h": v["stats"]["time_round_trip_h"],
                   "elev_gain_m": v["stats"]["elev_gain_m"], "max_slope_deg": v["stats"]["max_slope_deg"],
                   "fits_eva": v["stats"]["fits_eva"],
                   "radio_percent": (v.get("line_of_sight") or {}).get("los_percent_of_route_distance"),
                   "overlap_with_earlier": v["overlap_with_earlier"]} for k, v in alts.items()],
    }


def _hirise_window_mpx(routes_ll, halfwidth_m, radius_m):
    """Size (million 1 m pixels) of the rectangle the refinement would read (the DTM is true scale at 0 deg)."""
    pts = np.array([p for ll in routes_ll for p in ll])
    w = np.radians(np.ptp(pts[:, 0])) * radius_m + 2 * halfwidth_m
    h = np.radians(np.ptp(pts[:, 1])) * radius_m + 2 * halfwidth_m
    return w * h / 1e6


def _refine(data, ctx_found, a, b, options, speeds, naismith, budget):
    """Try the 1 m corridor refinement. Returns (results {option: result or None}, hirise info dict)."""
    s = data.settings
    if not ctx_found:
        return {}, {"ran": False, "note": "HiRISE refinement skipped: no CTX route to refine."}
    if not (data.inside_hirise(*a) and data.inside_hirise(*b)):
        return {}, {"ran": False, "note": "HiRISE refinement skipped: start or goal is outside the 1 m DTM "
                                          "coverage (see /api/info hirise.coverage); CTX 20 m routes shown."}
    ctx_ll = {o: r["coordinates"] for o, r in ctx_found.items()}
    mpx = _hirise_window_mpx(ctx_ll.values(), setting(s, "routing.hirise_corridor_halfwidth"),
                             setting(s, "visibility.mars_radius"))
    cap = setting(s, "api.hirise_max_window_mpx")
    if mpx > cap:
        return {}, {"ran": False, "window_mpx": round(mpx, 1),
                    "note": f"HiRISE refinement skipped: the routes need a {mpx:.0f} million-pixel window of the "
                            f"1 m DTM (limit {cap}); CTX 20 m routes shown. Pick a shorter route to refine."}
    t0 = time.time()
    try:
        res, checks, info, _ = routing.refine_hirise(s, ctx_ll, a, b, list(ctx_ll), speeds, naismith, budget,
                                                     data.priorities, data.units)
    except Exception as e:  # never break the demo: fall back to CTX
        return {}, {"ran": False, "note": f"HiRISE refinement failed ({e.__class__.__name__}: {e}); "
                                          "CTX 20 m routes shown.", "seconds": round(time.time() - t0, 1)}
    return res, {"ran": True, "seconds": round(time.time() - t0, 1), "window_mpx": round(mpx, 1),
                 "corridor": info, "checks": checks}


def _add_line_of_sight(data, out_opts, base, tier):
    """Radio line of sight from base to every point of each found route, on the DEM it was planned on."""
    s = data.settings
    hb, hw = setting(s, "visibility.base_antenna_height"), setting(s, "visibility.walker_antenna_height")
    R = setting(s, "visibility.mars_radius")
    windows = {}
    for opt, o in out_opts.items():
        if not o.get("found"):
            continue
        ll = o["route"]["geometry"]["coordinates"]
        if o["dem"] == "hirise_1m_corridor":
            if "hirise" not in windows:
                all_ll = [p for x in out_opts.values() if x.get("found") and x["dem"] == "hirise_1m_corridor"
                          for p in x["route"]["geometry"]["coordinates"]]
                windows["hirise"] = visibility.hirise_window(all_ll, [base])
            z, g = windows["hirise"]
        elif tier == tiers.GLOBAL:
            area = tiers.area(data, tier, [base] + list(ll), 3 * data.global_dem.resolution_m)
            z, g = area["z"], area["grid"]
        else:
            area = crop(data, list(ll) + [base], 60)
            z, g = area["z"], area["grid"]
        vis, _ = visibility.los_along(z, g, ll, base, hb, hw, R)
        summ = visibility.los_summary(vis, o["profile"]["km"])
        o["line_of_sight"] = {"dem": o["dem"], **summ,
                              "note": "direct radio line of sight to the base antenna; gaps need masts or an "
                                      "orbital relay (orbiter pass times not modelled)"}


def _conditions(data, start, season, tier=tiers.JEZERO):
    """Dust history and sun for the requested season (default: settings sun.mars_year / sun.target_ls)."""
    s = data.settings
    my = season["mars_year"] if season else setting(s, "sun.mars_year")
    ls = season["ls"] if season else setting(s, "sun.target_ls")
    warns = []
    out = {"season": {"mars_year": my, "ls": ls, "from": "request" if season else "default settings"}}
    if data.dust_table is not None:      # dust for the grid cell under the click (anywhere on Mars)
        out["dust"] = dust.dust_conditions_at(data.dust_table, data.dust, start[0], start[1], ls,
                                              setting(s, "dust.go_max"), setting(s, "dust.caution_max"))
    elif data.dust and tier == tiers.JEZERO:   # older precomputed calendar: Jezero's cell only
        out["dust"] = dust.dust_conditions(data.dust, ls)
    if out.get("dust"):
        if out["dust"]["status_13_years"] != "GO":
            warns.append(f"Dust: Ls {out['dust']['ls_bin'][0]}-{out['dust']['ls_bin'][1]} was "
                         f"{out['dust']['status_13_years']} in the 13-year record (NO-GO years: "
                         f"{', '.join('MY%d' % y for y in out['dust']['years_nogo']) or 'none'}).")
    else:
        out["dust"] = None
        warns.append("Dust history not available for this place (run run_all.py to build the dust tables).")
    key = ("sun", my, round(ls, 1), round(start[0], 2), round(start[1], 2))
    if key not in data._cache:
        min_el = setting(s, "sun.min_elevation")
        sun_ = sun.sun_conditions(start[0], start[1], my, ls, min_el, step_min=setting(s, "api.sun_step_min"))
        sun_["min_elevation_deg"] = min_el
        data._cache[key] = sun_
    out["sun"] = copy.deepcopy(data._cache[key])
    out["_warnings"] = warns
    return out


def _slope_shares(st, s):
    """Share of distance per SLOPE RANGE (plain numbers, no easy/medium/hard labels)."""
    e, m, h = (setting(s, f"terrain.slope_{k}_max") for k in ("easy", "medium", "hard"))
    c = st["class_percent_by_distance"]
    return {f"below_{e}_deg": c["easy"], f"{e}_to_{m}_deg": c["medium"], f"{m}_to_{h}_deg": c["hard"]}


def _option_payload(data, opt, res, budget, limit, tier=tiers.JEZERO):
    s = data.settings
    st = res["stats"]
    st["slope_percent_by_distance"] = _slope_shares(st, s)
    if tier == tiers.GLOBAL:
        st["class_percent_by_distance"] = None     # 200 m slopes must not be shown as walking classes
        return {
            "option": opt, "found": True, "dem": res["dem"],
            "note": OPTION_NOTES.get(opt, "alternative route") + " - ESTIMATE ONLY on 200 m data",
            "route": {"type": "Feature", "geometry": {"type": "LineString", "coordinates": res["coordinates"]},
                      "properties": {"option": opt, "dem": res["dem"], **st}},
            "stats": st,
            "walk_back_limit": {"km": st["turnaround_km"], "lonlat": st["turnaround_lonlat"],
                                "is_goal": st["turnaround_is_goal"]},
            "profile": {k: v for k, v in res["profile"].items() if k != "class"},
            "science": None, "search_seconds": res["search_seconds"],
        }
    sci = science.stops_for_route(res["coordinates"], res["profile"], data.grid, data.units, data.places,
                                  data.priorities, s, budget, limit)
    feats = science.stop_features(sci["candidates"])
    return {
        "option": opt, "found": True, "dem": res["dem"], "note": OPTION_NOTES.get(opt, "alternative route"),
        "route": {"type": "Feature", "geometry": {"type": "LineString", "coordinates": res["coordinates"]},
                  "properties": {"option": opt, "dem": res["dem"], **st}},
        "stats": st,
        "walk_back_limit": {"km": st["turnaround_km"], "lonlat": st["turnaround_lonlat"],
                            "is_goal": st["turnaround_is_goal"]},
        "profile": res["profile"],
        "science": {"stops": {"type": "FeatureCollection", "features": [f for f in feats if f["properties"]["selected"]]},
                    "candidates": {"type": "FeatureCollection", "features": feats},
                    "timeline": sci["timeline"], "stops_vs_time": sci["stops_vs_time"],
                    "max_stops_within_budget": sci["max_stops_within_budget"],
                    "priorities_missing_for": sci["priorities_missing_for"]},
        "search_seconds": res["search_seconds"],
    }


# ------------------------------------------------------------------ /api/explore
def explore(data, req, cache=None):
    """req: {start:{lon,lat}, eva_limit_h}. Reachability rings + top science stops (see docs/API.md)."""
    t0 = time.time()
    key = "explore:" + _route_key(req)
    if cache is not None:
        hit = cache.get(key)
        if hit is not None:
            hit["cached"] = True
            return hit
    s = data.settings
    limit = req.get("eva_limit_h") or setting(s, "eva.limit")
    tier = tiers.pick(data, [(float(req["start"]["lon"]), float(req["start"]["lat"]))])
    start = tiers.snap(data, tier, float(req["start"]["lon"]), float(req["start"]["lat"]),
                       setting(s, "api.snap_radius_m"), what="start")
    warnings = [start["message"]] if start.get("message") else []
    res = explore_mod.explore(data, (start["lon"], start["lat"]), limit, tier)
    res["data_tier"] = tiers.describe(data, tier)
    notes = ["Round trip = quickest way out + quickest way back (they may be different paths).",
             "Rings keep the slowest time of each drawn cell, so they never overstate how far you can go."]
    if tier == tiers.GLOBAL:
        warnings.insert(0, "ESTIMATE ONLY: rings use 200 m whole-Mars terrain data, which cannot show the slopes "
                           "a walker meets. Real reach is smaller wherever the ground is rough.")
        notes.append("No suggested science stops outside Jezero (the geologic map covers Jezero only).")
    elif not any(st["priority"] for st in res["suggested_stops"]):
        notes.append("No team science priorities set yet: stops are ranked by round-trip time only "
                     "(config/science_priority.csv).")
    if res["reaches_search_edge"]:
        warnings.append("Reachable area touches the edge of the map; it may continue beyond it.")
    resp = jsonable({"request": req, "start": start, "eva_limit_h": limit,
                     "reserve_fraction": setting(s, "eva.reserve_fraction"), **res,
                     "stop_minutes": setting(s, "eva.stop_duration"),
                     "warnings": warnings, "notes": notes,
                     "compute_seconds": round(time.time() - t0, 2), "cached": False})
    if cache is not None:
        cache.put(key, resp)
    return resp
