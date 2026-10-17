"""Science priorities and stops from the USGS SIM 3464 geologic map.

Phase 3 uses the priorities for the SCIENCE route; Phase 4 (run) finds candidate stops along the
chosen route, selects stops and builds the EVA timeline.

config/science_priority.csv is filled in by the TEAM: one row per map unit, priority 1-5 and a
reason. Empty priority = not decided. Nothing here invents a priority.
"""
import csv
import json
import warnings

import geopandas as gpd
import numpy as np
import rasterio
from rasterio.features import rasterize
from shapely.geometry import LineString, Point
from shapely.ops import nearest_points

from backend.io_utils import CONFIG, FIGURES, OUTPUTS, RAW, load_settings, provenance, setting, write_json
from backend.terrain import DemGrid

PRIORITY_FILE = CONFIG / "science_priority.csv"
UNITS_LAYER = "GeoUnits_v1"
SIM3464 = "Sun & Stack (2020), USGS SIM 3464, Geologic map of Jezero crater and the Nili Planum region, Mars"


def read_units(crs_wkt=None):
    """Geologic unit polygons with columns symbol, name (optionally reprojected)."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # 'organizePolygons' speed warning from GDAL
        units = gpd.read_file(RAW["geologic_gdb"], layer=UNITS_LAYER)
    units = units[["symbol", "name", "geometry"]]
    return units.to_crs(crs_wkt) if crs_wkt else units


def read_location_features(crs_wkt):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        lf = gpd.read_file(RAW["geologic_gdb"], layer="LocationFeatures")
    return lf[["TYPE", "geometry"]].to_crs(crs_wkt)


def ensure_priority_template():
    """Create config/science_priority.csv listing every map unit, priority left EMPTY."""
    if PRIORITY_FILE.exists():
        return False
    units = read_units()
    rows = units.drop_duplicates("symbol").sort_values("symbol")
    with open(PRIORITY_FILE, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["symbol", "name", "priority", "reason"])
        for _, r in rows.iterrows():
            w.writerow([r["symbol"], r["name"], "", ""])
    return True


def load_priorities():
    """{symbol: (priority:int, reason:str)} for rows the team has filled in."""
    ensure_priority_template()
    out = {}
    with open(PRIORITY_FILE, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            p = (row.get("priority") or "").strip()
            if p:
                p = int(p)
                if not 1 <= p <= 5:
                    raise ValueError(f"science_priority.csv: priority for {row['symbol']} must be 1-5, got {p}")
                out[row["symbol"]] = (p, (row.get("reason") or "").strip())
    return out


def science_factor_grid(units, priorities, bonus, transform, shape):
    """Per-cell cost multiplier for the SCIENCE route: 1 - bonus * (priority - 1) / 4.
    Priority 5 -> (1 - bonus); priority 1 or unknown -> 1.0."""
    shapes = [(geom, 1.0 - bonus * (priorities[sym][0] - 1) / 4.0)
              for sym, geom in zip(units["symbol"], units.geometry) if sym in priorities and geom is not None]
    if not shapes:
        return np.ones(shape)
    return rasterize(shapes, out_shape=shape, transform=transform, fill=1.0, dtype="float64")


# ================================================================== Phase 4: science stops
def unit_candidates(route, units, near_m, min_crossing_m):
    """One candidate per map unit on / near the route (route and units in the same metric CRS).

    Crossed unit -> stop in the middle of the longest stretch of route inside it (detour 0 m).
    Nearby unit  -> stop at the unit's closest point; detour = distance from the route.
    Units the route only clips for < min_crossing_m are skipped (edge effects of the map).
    """
    near = units[units.intersects(route.buffer(near_m))]
    out = []
    for sym, grp in near.groupby("symbol"):
        geom = grp.geometry.union_all() if hasattr(grp.geometry, "union_all") else grp.geometry.unary_union
        inside = route.intersection(geom)
        crossed_m = inside.length
        if crossed_m >= min_crossing_m:
            parts = list(getattr(inside, "geoms", [inside]))
            on_route = max(parts, key=lambda g: g.length).interpolate(0.5, normalized=True)
            stop, detour = on_route, 0.0
        elif crossed_m > 0:
            continue
        else:
            on_route, stop = nearest_points(route, geom)
            detour = on_route.distance(stop)
        out.append({"symbol": sym, "name": grp["name"].iloc[0], "crossed_m": round(crossed_m),
                    "detour_m": round(detour), "along_km": round(route.project(on_route) / 1000, 3),
                    "x": stop.x, "y": stop.y})
    return sorted(out, key=lambda c: c["along_km"])


def select_stops(candidates, priorities, max_stops, min_gap_km):
    """Highest priority first, then shortest detour; stops at least min_gap_km apart along the route.
    Units with no team priority are NOT selected (we never assume a priority)."""
    ranked = sorted([c for c in candidates if c["symbol"] in priorities],
                    key=lambda c: (-priorities[c["symbol"]][0], c["detour_m"]))
    chosen = []
    for c in ranked:
        if all(abs(c["along_km"] - s["along_km"]) >= min_gap_km for s in chosen):
            chosen.append(c)
        if len(chosen) == max_stops:
            break
    return sorted(chosen, key=lambda c: c["along_km"])


def timeline(profile, stops, stop_h, detour_kmh, budget_h, limit_h):
    """EVA timeline: walk out, stop at each science stop on the way, walk home."""
    km = np.array(profile["km"]); t_out = np.array(profile["t_out_h"]); t_home = np.array(profile["t_home_h"])
    events, extra = [], 0.0
    for i, s in enumerate(stops, 1):
        detour_h = 2 * s["detour_m"] / 1000 / detour_kmh  # there and back
        arrive = float(np.interp(s["along_km"], km, t_out)) + extra
        extra += stop_h + detour_h
        events.append({"stop": i, "symbol": s["symbol"], "along_km": s["along_km"],
                       "arrive_h": round(arrive, 2), "leave_h": round(arrive + stop_h + detour_h, 2),
                       "detour_h": round(detour_h, 2)})
    at_goal = float(t_out[-1]) + extra
    total = at_goal + float(t_home[-1])
    return {"events": events, "at_goal_h": round(at_goal, 2), "total_h": round(total, 2),
            "budget_h": round(budget_h, 2), "limit_h": limit_h,
            "fits_budget": bool(total <= budget_h), "fits_hard_limit": bool(total <= limit_h)}


def stops_for_route(route_ll, profile, grid, units, places, priorities, s, budget_h, limit_h,
                    max_stops=None):
    """Science stops for ANY route (pure: no file reads, no printing).

    route_ll: [[lon, lat], ...]; profile: route profile dict (km, t_out_h, t_home_h);
    grid: DemGrid with a metric CRS (the CTX grid); units / places: GeoDataFrames in that CRS.
    Returns candidates (with lon/lat), selected stops, timeline, stops-vs-time table and gaps.
    """
    stop_h = setting(s, "eva.stop_duration") / 60
    max_stops = int(setting(s, "science.max_stops") if max_stops is None else max_stops)
    x, y = grid.lonlat_to_xy(*zip(*route_ll))
    route = LineString(zip(x, y))
    cands = unit_candidates(route, units, setting(s, "science.near_route"), setting(s, "science.min_crossing"))
    radius = setting(s, "science.label_radius")
    for c in cands:
        if places is not None and len(places):
            d = places.distance(Point(c["x"], c["y"]))
            c["near_feature"] = str(places.loc[d.idxmin(), "TYPE"]) if d.min() <= radius else ""
        else:
            c["near_feature"] = ""
        lon, lat = grid.xy_to_lonlat(c["x"], c["y"])
        c["lon"], c["lat"] = round(float(lon), 6), round(float(lat), 6)
        p, why = priorities.get(c["symbol"], (None, ""))
        c["priority"], c["reason"] = p, why
    missing = [c["symbol"] for c in cands if c["symbol"] not in priorities]
    stops = select_stops(cands, priorities, max_stops, setting(s, "science.min_gap"))
    tl = timeline(profile, stops, stop_h, setting(s, "science.detour_speed"), budget_h, limit_h)
    route_h = profile["t_out_h"][-1] + profile["t_home_h"][-1]
    fit_table = [{"stops": n, "total_h": round(route_h + n * stop_h, 2),
                  "fits_budget": bool(route_h + n * stop_h <= budget_h),
                  "fits_hard_limit": bool(route_h + n * stop_h <= limit_h)} for n in range(max_stops + 1)]
    numbers = {st["symbol"]: i for i, st in enumerate(stops, 1)}
    for c in cands:
        c["selected"], c["stop"] = c["symbol"] in numbers, numbers.get(c["symbol"])
    return {"candidates": cands, "stops": stops, "timeline": tl, "stops_vs_time": fit_table,
            "max_stops_within_budget": max([r["stops"] for r in fit_table if r["fits_budget"]], default=0),
            "priorities_missing_for": missing, "route_walk_h": round(route_h, 2), "_route_line": route}


def stop_features(cands):
    """Candidates -> GeoJSON point features (lon/lat)."""
    return [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [c["lon"], c["lat"]]},
             "properties": {"selected": c["selected"], "stop": c["stop"], "unit_symbol": c["symbol"],
                            "unit_name": c["name"], "priority": c["priority"], "reason": c["reason"],
                            "along_route_km": c["along_km"], "crossed_m": c["crossed_m"], "detour_m": c["detour_m"],
                            "near_feature": c["near_feature"], "source": SIM3464}} for c in cands]


def run(data=None):
    from backend.context import load_appdata
    s = data.settings if data else load_settings()
    data = data or load_appdata(s)
    option, dem = setting(s, "route.chosen_option"), setting(s, "route.chosen_dem")
    key = f"{option}_{dem}"
    limit = setting(s, "eva.limit")
    budget = limit * (1 - setting(s, "eva.reserve_fraction"))
    stop_min = setting(s, "eva.stop_duration")

    gj = json.loads((OUTPUTS / "route_options.geojson").read_text(encoding="utf-8"))
    feat = next(f for f in gj["features"]
                if f["properties"]["option"] == option and f["properties"]["dem"].startswith(dem))
    profile = json.loads((OUTPUTS / "route_profiles.json").read_text(encoding="utf-8"))["profiles"][key]
    res = stops_for_route(feat["geometry"]["coordinates"], profile, data.grid, data.units, data.places,
                          data.priorities, s, budget, limit)
    cands, stops, tl, fit_table = res["candidates"], res["stops"], res["timeline"], res["stops_vs_time"]
    max_fit, missing, route_h = res["max_stops_within_budget"], res["priorities_missing_for"], res["route_walk_h"]
    priorities, units, route = data.priorities, data.units, res["_route_line"]

    print(f"Route used: {option.upper()} ({dem}), {feat['properties']['distance_km']} km, "
          f"walk {route_h:.2f} h round trip; budget {budget:.2f} h, hard limit {limit} h")
    print(f"\n{len(cands)} map units on / near the route (SIM 3464):")
    for c in cands:
        where = f"crossed {c['crossed_m']} m" if c["crossed_m"] else f"{c['detour_m']} m off route"
        pr = priorities.get(c["symbol"], (None, ""))[0]
        print(f"  km {c['along_km']:>6.2f}  {c['symbol']:<6} {c['name']:<26} {where:<16} "
              f"priority {pr if pr else 'NOT SET'}{'  near ' + c['near_feature'] if c['near_feature'] else ''}")
    print(f"\nStops vs time (no detours, {stop_min} min each):")
    for r in fit_table:
        flag = ("fits budget" if r["fits_budget"] else
                "over budget, under hard limit" if r["fits_hard_limit"] else "OVER HARD LIMIT")
        print(f"  {r['stops']} stops -> {r['total_h']:.2f} h  {flag}")
    print(f"  => at most {max_fit} stop(s) fit the {budget:.1f} h budget on this route")
    if missing:
        print(f"\nWAITING FOR TEAM: no priority yet for {', '.join(missing)} in config/science_priority.csv")
    if stops:
        print(f"\nSelected {len(stops)} stops; EVA total {tl['total_h']} h -> "
              f"{'fits' if tl['fits_budget'] else 'EXCEEDS'} budget {tl['budget_h']} h")
        for e in tl["events"]:
            print(f"  Stop {e['stop']}: {e['symbol']} at km {e['along_km']}, arrive {e['arrive_h']} h")
    else:
        print("No stops selected yet (needs priorities).")

    keys = ["route.chosen_option", "route.chosen_dem", "science.near_route", "science.max_stops",
            "science.min_gap", "science.min_crossing", "science.detour_speed", "science.label_radius",
            "eva.stop_duration", "eva.limit", "eva.reserve_fraction"]
    prov = provenance(["geologic_gdb", "hirise_dtm", "ctx_dem"], keys, s)
    prov["priority_file"] = "config/science_priority.csv (team-filled)"
    pts = stop_features(cands)
    (OUTPUTS / "science_stops.geojson").write_text(json.dumps(
        {"type": "FeatureCollection", "features": pts, "provenance": prov}), encoding="utf-8")
    report = {"route": key, "candidates": [{k: v for k, v in c.items() if k not in ("x", "y", "priority", "reason",
                                                                          "selected", "stop")} for c in cands],
              "priorities_missing_for": missing, "timeline": tl, "stops_vs_time": fit_table,
              "max_stops_within_budget": max_fit, "_provenance": prov}
    write_json(report, "science_report.json")
    print("\nSaved outputs/science_stops.geojson, science_report.json")
    _figure(route, units, cands, stops)
    return report


def _figure(route, units, cands, stops):
    import matplotlib.pyplot as plt
    FIGURES.mkdir(exist_ok=True)
    view = route.buffer(1500)
    clip = units[units.intersects(view)]
    fig, ax = plt.subplots(figsize=(12, 6.5))
    clip.plot(ax=ax, column="symbol", cmap="tab20", alpha=0.55, edgecolor="#444", linewidth=0.3, legend=True,
              legend_kwds={"fontsize": 7, "loc": "upper left", "bbox_to_anchor": (1.01, 1), "title": "SIM 3464 unit"})
    xs, ys = route.xy
    ax.plot(xs, ys, color="white", lw=3.5); ax.plot(xs, ys, color="black", lw=1.5)
    chosen = {c["symbol"] for c in stops}
    for c in cands:
        sel = c["symbol"] in chosen
        ax.scatter(c["x"], c["y"], s=150 if sel else 70, c="gold" if sel else "white", edgecolor="black", zorder=5)
        ax.annotate(c["symbol"], (c["x"], c["y"]), xytext=(6, 6), textcoords="offset points", fontsize=8, weight="bold")
    minx, miny, maxx, maxy = view.bounds
    ax.set_xlim(minx, maxx); ax.set_ylim(miny, maxy); ax.set_aspect("equal")
    ax.set_xticks([]); ax.set_yticks([])
    ax.set_title("Geologic units along the chosen route (white = candidate, gold = selected). Source: USGS SIM 3464")
    plt.tight_layout(); plt.savefig(FIGURES / "science_stops.png", dpi=110); plt.close(fig)
    print("Saved figures/science_stops.png")


if __name__ == "__main__":
    run()
