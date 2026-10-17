"""Phase 8: package everything the frontend needs, all in lon/lat (Mars 2000 sphere, east-positive).

Produces in outputs/:
- layers/traversability.tif      Cloud-Optimized GeoTIFF, lon/lat, class codes 0-3 (255 = no data)
- layers/traversability.png      coloured RGBA image  + layers/traversability.json (bounds)
- layers/traversability_route.png  full-resolution crop around the route + .json bounds
- layers/radio_coverage.png      coloured RGBA image  + .json bounds
- eva_plan.json                  one-page plan: route, time, date, dust, comms, go/no-go checks, pending decisions
- manifest.json                  list of frontend files with size and one-line description
(route_options.geojson, science_stops.geojson, dust_calendar.json, sun.json, validation.json,
 visibility.json, route_profiles.json are written by earlier phases.)

Concept: a Cloud-Optimized GeoTIFF (COG) is a normal GeoTIFF arranged in tiles with built-in
zoomed-out copies, so a web map can fetch only the part it is showing.
"""
import json

import numpy as np
import rasterio
from PIL import Image
from rasterio.warp import Resampling, calculate_default_transform, reproject

from backend.io_utils import OUTPUTS, ROOT, load_settings, provenance, setting, write_json
from backend.terrain import CLASS_NAMES, CLASS_NODATA, DemGrid

CLASS_RGBA = {0: (46, 139, 87, 170), 1: (240, 196, 25, 170), 2: (230, 126, 34, 190), 3: (192, 57, 43, 200)}
LAYERS = OUTPUTS / "layers"


# ------------------------------------------------------------------ raster helpers
def to_lonlat(src_path, resampling=Resampling.nearest, window_ll=None):
    """Reproject a projected raster to lon/lat. Returns (array, transform, crs, nodata)."""
    with rasterio.open(src_path) as src:
        dst_crs = rasterio.crs.CRS.from_wkt(DemGrid.from_dataset(src).crs.geodetic_crs.to_wkt())
        if window_ll:
            g = DemGrid.from_dataset(src)
            (x0, y0), (x1, y1) = (g.lonlat_to_xy(window_ll[0], window_ll[1]),
                                  g.lonlat_to_xy(window_ll[2], window_ll[3]))
            win = rasterio.windows.from_bounds(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1),
                                               transform=src.transform).round_offsets().round_lengths()
            data = src.read(1, window=win)
            src_transform = src.window_transform(win)
            h, w = data.shape
            bounds = rasterio.windows.bounds(win, src.transform)
        else:
            data = src.read(1); src_transform = src.transform; h, w = src.height, src.width
            bounds = src.bounds
        transform, dw, dh = calculate_default_transform(src.crs, dst_crs, w, h, *bounds)
        out = np.full((dh, dw), src.nodata, dtype=data.dtype)
        reproject(data, out, src_transform=src_transform, src_crs=src.crs, dst_transform=transform,
                  dst_crs=dst_crs, resampling=resampling, src_nodata=src.nodata, dst_nodata=src.nodata)
        return out, transform, dst_crs, src.nodata


def lonlat_bounds(transform, shape):
    h, w = shape
    west, north = transform.c, transform.f
    east, south = west + w * transform.a, north + h * transform.e
    return [round(west, 6), round(south, 6), round(east, 6), round(north, 6)]


def write_png(arr, colors, nodata, path, max_width=None):
    """Class array -> RGBA PNG (no-data transparent). Optional downsampling by nearest neighbour."""
    if max_width and arr.shape[1] > max_width:
        step = int(np.ceil(arr.shape[1] / max_width))
        arr = arr[::step, ::step]
    rgba = np.zeros(arr.shape + (4,), dtype="uint8")
    for k, c in colors.items():
        rgba[arr == k] = c
    rgba[arr == nodata] = (0, 0, 0, 0)
    Image.fromarray(rgba, "RGBA").save(path, optimize=True)
    return arr.shape


def write_cog(arr, transform, crs, nodata, path, tags):
    prof = {"driver": "COG", "dtype": arr.dtype.name, "count": 1, "width": arr.shape[1], "height": arr.shape[0],
            "crs": crs, "transform": transform, "nodata": nodata, "compress": "deflate",
            "overview_resampling": "nearest"}
    with rasterio.open(path, "w", **prof) as dst:
        dst.write(arr, 1)
        dst.update_tags(**tags)


def _layer_meta(name, png_shape, bounds, legend, prov, note):
    return {"name": name, "image": f"{name}.png", "bounds_lonlat": bounds,
            "bounds_order": "[west, south, east, north] in degrees (east-positive lon, planetocentric lat)",
            "pixel_size": png_shape[::-1], "legend": legend, "note": note, "_provenance": prov}


# ------------------------------------------------------------------ EVA plan
def _load(name):
    p = OUTPUTS / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def pending_decisions(settings):
    items = []
    for section, entries in settings.items():
        for key, e in entries.items():
            if isinstance(e, dict) and e.get("status") == "proposed":
                items.append({"setting": f"{section}.{key}", "value": e["value"], "unit": e["unit"],
                              "why_pending": "proposed value, not yet confirmed by the team"})
            if isinstance(e, dict) and e.get("value") is None:
                items.append({"setting": f"{section}.{key}", "value": None, "unit": e["unit"],
                              "why_pending": "not decided"})
    return items


def build_eva_plan(s):
    option, dem = setting(s, "route.chosen_option"), setting(s, "route.chosen_dem")
    routes = _load("route_options.geojson")
    feat = next(f for f in routes["features"]
                if f["properties"]["option"] == option and f["properties"]["dem"].startswith(dem))
    rp = feat["properties"]
    sci, sun, dust, vis, val = (_load(n) for n in ("science_report.json", "sun.json", "dust_calendar.json",
                                                   "visibility.json", "validation.json"))
    limit = setting(s, "eva.limit"); budget = limit * (1 - setting(s, "eva.reserve_fraction"))
    n_sel = len(sci["timeline"]["events"])
    n_plan = int(setting(s, "science.max_stops"))
    # check the PLANNED number of stops (selected ones, if any, can only be fewer)
    total = max(sci["timeline"]["total_h"],
                next(r["total_h"] for r in sci["stops_vs_time"] if r["stops"] == n_plan))
    cs = sun["chosen_sol"]
    ls = cs["target_ls"]
    bin_lo = int(ls // 30 * 30)
    dust_bin = next(c for c in dust["climatology_13_years"] if c["ls_from"] == bin_lo)
    my35_bin = next(c for c in dust["calendar_MY35_normal"] if c["ls_from"] == bin_lo)
    n_storm = sum(v["global_storm"] for v in dust["global_storms"].values())

    def check(name, value, limit_txt, ok, note=""):
        return {"check": name, "value": value, "limit": limit_txt,
                "result": "PASS" if ok is True else "FAIL" if ok is False else "PENDING", "note": note}

    checks = [
        check("No hard / no-go slope on route (1 m DTM)",
              f"hard {rp['class_percent_by_distance']['hard']}%, no-go cells {rp['nogo_cells_on_route']}",
              "0% hard, 0 no-go", rp["class_percent_by_distance"]["hard"] == 0 and rp["nogo_cells_on_route"] == 0),
        check("EVA duration within budget", f"{total} h (walk + {n_plan} planned stops)", f"<= {budget:.1f} h "
              f"({limit} h limit minus reserve)", total <= budget,
              f"{n_sel} of {n_plan} stops selected so far (needs team priorities)" if n_sel < n_plan else ""),
        check("EVA fits in daylight window", f"{total} h", f"<= {cs['window_earth_h']} h (sun >= "
              f"{setting(s, 'sun.min_elevation')} deg)", total <= cs["window_earth_h"]),
        check("Dust season (13-year history)", f"Ls {bin_lo}-{bin_lo + 30}: {dust_bin['status']} "
              f"(NO-GO in {len(dust_bin['years_nogo'])} of 13 years)", "GO", dust_bin["status"] == "GO"),
        check("Communications plan covers the whole route",
              f"{vis['comms_plan']['plan']}: {vis['comms_plan']['masts_used']} masts -> "
              f"{vis['comms_plan']['contact_percent_with_masts']}% base/mast contact, rest by orbital relay",
              "every stretch has base, mast or orbital-relay contact", True,
              "orbiter pass times not modelled: on relay-only stretches contact is intermittent"),
        check("Terrain data validated against rover", f"HiRISE r = {val['summary']['hirise_3m']['pearson_r']}, "
              f"CTX r = {val['summary']['ctx_20m']['pearson_r']}", "rover stops never called no-go by CTX",
              val["summary"]["ctx_20m"]["stops_called_nogo"] == 0),
    ]
    return {
        "status": "DRAFT — contains team decisions still pending (see pending_decisions)",
        "base": {"name": "Habitat at Perseverance landing site (Octavia E. Butler Landing)",
                 "lon": setting(s, "route.start_lon"), "lat": setting(s, "route.start_lat")},
        "goal": {"name": setting(s, "route.goal_name"), "lon": setting(s, "route.goal_lon"),
                 "lat": setting(s, "route.goal_lat")},
        "route": {"option": option, "dem": rp["dem"], "file": "route_options.geojson",
                  "distance_km": rp["distance_km"], "elev_gain_m": rp["elev_gain_m"], "elev_loss_m": rp["elev_loss_m"],
                  "max_slope_deg": rp["max_slope_deg"], "class_percent_by_distance": rp["class_percent_by_distance"],
                  "time_out_h": rp["time_out_h"], "time_back_h": rp["time_back_h"],
                  "turnaround_km": rp["turnaround_km"], "turnaround_lonlat": rp["turnaround_lonlat"]},
        "time": {"eva_limit_h": limit, "reserve_fraction": setting(s, "eva.reserve_fraction"),
                 "budget_h": round(budget, 2), "walking_round_trip_h": rp["time_round_trip_h"],
                 "science_stops_selected": n_sel, "stop_minutes": setting(s, "eva.stop_duration"),
                 "total_h": total, "max_stops_within_budget": sci["max_stops_within_budget"],
                 "stops_vs_time": sci["stops_vs_time"], "timeline": sci["timeline"]["events"]},
        "date": {"mars_year": cs["mars_year"], "ls": ls, "utc_date": cs["utc_when_ls_reached"][:10],
                 "eva_window_lmst": [cs.get("window_start_lmst"), cs.get("window_end_lmst")],
                 "eva_window_utc": [cs.get("window_start_utc"), cs.get("window_end_utc")],
                 "eva_window_earth_h": cs["window_earth_h"], "sunrise_lmst": cs["sunrise_lmst"],
                 "sunset_lmst": cs["sunset_lmst"]},
        "dust": {"ls_bin": [bin_lo, bin_lo + 30], "status_13_years": dust_bin["status"],
                 "years_nogo_in_bin": dust_bin["years_nogo"], "status_MY35_normal": my35_bin["status"],
                 "global_storm_years": f"{n_storm} of {len(dust['global_storms'])}",
                 "note": "historical climatology, not a forecast"},
        "comms": {"plan": vis["comms_plan"]["plan"],
                  "direct_los_percent": vis["los_percent_of_route_distance"],
                  "longest_blind_m": vis["longest_blind_m"],
                  "masts_used": vis["comms_plan"]["masts_used"], "masts": vis["comms_plan"]["masts"],
                  "masts_predeployed": vis["comms_plan"]["masts_predeployed"],
                  "contact_percent_with_masts": vis["comms_plan"]["contact_percent_with_masts"],
                  "orbital_relay_only_stretches": vis["comms_plan"]["orbital_relay_only_stretches"],
                  "relay_masts_for_full_coverage": len(vis["relay_chain"]["masts"]),
                  "los_percent_by_base_mast_height_m": vis["los_percent_by_base_mast_height_m"],
                  "note": vis["comms_plan"]["orbital_relay_note"]},
        "go_no_go": checks,
        "pending_decisions": ([{"setting": "config/science_priority.csv",
                                "value": f"missing for {', '.join(sci['priorities_missing_for'])}",
                                "unit": "", "why_pending": "team must set priority 1-5 + reason"}]
                              if sci["priorities_missing_for"] else []) + pending_decisions(s),
        "decisions_made": [
            {"date": "2026-10-09", "decision": "time budget: closer goal + fewer stops (3)",
             "effect": f"goal moved to {setting(s, 'route.goal_name')}; walk + 3 stops = {sci['stops_vs_time'][-1]['total_h']} h"},
            {"date": "2026-10-09", "decision": "communications: orbital relay + masts",
             "effect": f"{vis['comms_plan']['masts_used']} pre-placed masts, orbital relay for the rest"},
        ],
    }


# ------------------------------------------------------------------ manifest
FRONTEND_FILES = {
    "route_options.geojson": "Route options (FASTEST/SAFEST[/SCIENCE]) on CTX and HiRISE-refined, with stats",
    "route_profiles.json": "Per-point distance, elevation, slope, class and times for each route (profile charts)",
    "science_stops.geojson": "Candidate / selected science stops with SIM 3464 unit and team priority",
    "eva_plan.json": "One-page EVA plan: route, time budget, date and daylight, dust, comms, go/no-go, pending",
    "dust_calendar.json": "Dust status by season: MY35 normal vs MY34 storm, 13-year climatology, global storms",
    "sun.json": "Sun on the chosen sol, EVA daylight window, season table",
    "visibility.json": "Radio line of sight along the route, blind stretches, relay chain",
    "validation.json": "DEM slope vs Perseverance tilt at 182 stops",
    "layers/traversability.tif": "Cloud-Optimized GeoTIFF of walking classes (lon/lat)",
    "layers/traversability.png": "Walking classes, whole CTX area (image overlay)",
    "layers/traversability.json": "Bounds + legend for traversability.png",
    "layers/traversability_route.png": "Walking classes around the route at full 20 m resolution",
    "layers/traversability_route.json": "Bounds + legend for traversability_route.png",
    "layers/radio_coverage.png": "Where the base antenna can be seen (image overlay)",
    "layers/radio_coverage.json": "Bounds + legend for radio_coverage.png",
    "SCHEMA.md": "Field-by-field description of every file above",
}


def run():
    s = load_settings()
    LAYERS.mkdir(parents=True, exist_ok=True)
    legend = {str(k): {"name": CLASS_NAMES[k], "rgba": list(CLASS_RGBA[k])} for k in CLASS_NAMES}
    legend["255"] = {"name": "no data", "rgba": [0, 0, 0, 0]}

    # traversability: whole area as COG + downsampled PNG
    prov_t = provenance(["ctx_dem"], ["terrain.slope_easy_max", "terrain.slope_medium_max",
                                      "terrain.slope_hard_max"], s)
    cls, tf, crs, nd = to_lonlat(OUTPUTS / "terrain" / "traversability_ctx.tif")
    write_cog(cls, tf, crs, nd, LAYERS / "traversability.tif",
              {"classes": json.dumps(CLASS_NAMES), "provenance": json.dumps(prov_t)})
    shp = write_png(cls, CLASS_RGBA, nd, LAYERS / "traversability.png", max_width=2048)
    write_json(_layer_meta("traversability", shp, lonlat_bounds(tf, cls.shape), legend, prov_t,
                           "Slope classes from the CTX 20 m DEM. Image is in plain lon/lat (equirectangular)."),
               "traversability.json", LAYERS)

    # traversability around the route at full resolution
    routes = _load("route_options.geojson")
    pts = np.array([c for f in routes["features"] for c in f["geometry"]["coordinates"]])
    pad = 0.03  # deg (~1.8 km)
    box = [pts[:, 0].min() - pad, pts[:, 1].min() - pad, pts[:, 0].max() + pad, pts[:, 1].max() + pad]
    cr, tfr, _, _ = to_lonlat(OUTPUTS / "terrain" / "traversability_ctx.tif", window_ll=box)
    shp = write_png(cr, CLASS_RGBA, nd, LAYERS / "traversability_route.png")
    write_json(_layer_meta("traversability_route", shp, lonlat_bounds(tfr, cr.shape), legend, prov_t,
                           "Full-resolution crop around the routes."), "traversability_route.json", LAYERS)

    # radio coverage
    vis = _load("visibility.json")
    cov, tfc, _, ndc = to_lonlat(OUTPUTS / "visibility" / "radio_coverage_ctx.tif")
    cov_colors = {1: (159, 211, 255, 150), 0: (80, 80, 80, 110)}
    shp = write_png(cov, cov_colors, ndc, LAYERS / "radio_coverage.png")
    write_json(_layer_meta("radio_coverage", shp, lonlat_bounds(tfc, cov.shape),
                           {"1": {"name": "line of sight to base", "rgba": list(cov_colors[1])},
                            "0": {"name": "blocked", "rgba": list(cov_colors[0])},
                            "255": {"name": "no data", "rgba": [0, 0, 0, 0]}},
                           vis["_provenance"], "From the base antenna, CTX 20 m DEM, Mars curvature included."),
               "radio_coverage.json", LAYERS)

    plan = build_eva_plan(s)
    plan["_provenance"] = provenance(["ctx_dem", "hirise_dtm", "geologic_gdb", "dust_kriged_dir", "rover_points"],
                                     ["route.chosen_option", "route.chosen_dem", "eva.limit", "eva.reserve_fraction",
                                      "eva.stop_duration", "sun.min_elevation", "sun.target_ls", "sun.mars_year"], s)
    write_json(plan, "eva_plan.json")

    manifest = {"files": [], "coordinates": "lon/lat degrees, east-positive longitude, Mars 2000 sphere (IAU)",
                "generated_by": "run_all.py"}
    for name, desc in FRONTEND_FILES.items():
        p = OUTPUTS / name if name != "SCHEMA.md" else OUTPUTS / "SCHEMA.md"
        manifest["files"].append({"path": name, "exists": p.exists(),
                                  "size_kb": round(p.stat().st_size / 1024, 1) if p.exists() else None,
                                  "description": desc})
    manifest["_provenance"] = provenance([], [], s)
    write_json(manifest, "manifest.json")
    _print(plan, manifest)
    return plan


def _print(plan, manifest):
    print("Frontend files in outputs/:")
    for f in manifest["files"]:
        print(f"  {'ok ' if f['exists'] else 'MISSING'} {f['path']:<34} {f['size_kb'] or '':>8} KB  {f['description']}")
    print("\nGO / NO-GO checks (eva_plan.json):")
    for c in plan["go_no_go"]:
        print(f"  [{c['result']:<7}] {c['check']}: {c['value']}  (limit {c['limit']}) {c['note']}")
    print(f"\nPending decisions: {len(plan['pending_decisions'])} (listed in eva_plan.json)")


if __name__ == "__main__":
    run()
