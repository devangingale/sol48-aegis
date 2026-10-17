"""Data tiers: which terrain data answers a request, and how much it can be trusted.

  jezero_high_detail : CTX 20 m (+ HiRISE 1 m refinement), geologic map, validated against the rover.
  global_estimate    : whole-Mars HRSC+MOLA 200 m DEM. ESTIMATE ONLY - 200 m pixels hide every slope a
                       walker would feel, so there are no walking classes, no SAFEST option, no science
                       stops and no claim of safety. Distances, climb and times are rough estimates.

The best tier is picked per request: Jezero if ALL its points are inside the CTX DEM, else global.
"""
import math

import numpy as np

from backend.context import crop
from backend.io_utils import setting
from backend.point import UserError, point_info, snap_point, snap_to_walkable
from backend.sources import DEM_LABEL
from backend.terrain import NOGO, normalize_lon

JEZERO, GLOBAL = "jezero_high_detail", "global_estimate"


def describe(data, tier):
    """The `data_tier` block returned with every answer, so the UI can show the confidence."""
    if tier == JEZERO:
        return {"id": JEZERO, "label": "Jezero high detail", "dem": "ctx_20m",
                "resolution_m": round(abs(data.grid.transform.a), 1), "confidence": "validated",
                "walking_classes": True, "science_stops": True, "hirise_refinement": data.hirise_bounds_ll is not None,
                "caveat": "20 m slopes agree with Perseverance tilt (r = 0.54); use refine_hirise for walker-scale slopes."}
    return {"id": GLOBAL, "label": "Whole Mars - estimate only", "dem": DEM_LABEL,
            "resolution_m": data.global_dem.resolution_m, "confidence": "estimate_only",
            "walking_classes": False, "science_stops": False, "hirise_refinement": False,
            "caveat": "200 m terrain data cannot show the slopes a walker meets. Distance, climb and time are "
                      "rough estimates; this is NOT a safety assessment."}


def in_jezero(data, lon, lat):
    w, s, e, n = data.bounds_ll
    return w <= normalize_lon(lon) <= e and s <= lat <= n


def pick(data, points):
    """Tier for a set of (lon, lat) points; UserError if they cannot be served."""
    for lon, lat in points:
        if not (-90 <= lat <= 90) or not math.isfinite(lon):
            raise UserError(f"({lon}, {lat}) is not a valid longitude/latitude")
    if all(in_jezero(data, *p) for p in points):
        return JEZERO
    if data.global_dem is None:
        w, s, e, n = data.bounds_ll
        raise UserError(f"point is outside the Jezero map (lon {w:.3f}..{e:.3f} E, lat {s:.3f}..{n:.3f} N) and the "
                        "whole-Mars DEM is not installed (see README: global DEM download).")
    lim = setting(data.settings, "global_tier.max_abs_latitude")
    for lon, lat in points:
        if abs(lat) > lim:
            raise UserError(f"latitude {lat:.2f} is outside the supported band (+/-{lim} deg): too close to the "
                            "poles for a human landing site, and the global map is not reliable there.")
        if not data.global_dem.contains(lon, lat):
            raise UserError(f"({lon:.4f}, {lat:.4f}) is outside the whole-Mars DEM")
    return GLOBAL


def area(data, tier, points, margin_m):
    """Terrain window around points for the tier (same dict shape for both tiers)."""
    if tier == JEZERO:
        a = crop(data, [(normalize_lon(p[0]), p[1]) for p in points], margin_m)
        a["dem"] = "ctx_20m"
        return a
    try:
        return data.global_dem.window(points, margin_m, data.settings)
    except ValueError as e:
        raise UserError(str(e))


def with_ends(a, start, goal=None):
    g = a["grid"]
    a["start"] = tuple(int(v) for v in g.lonlat_to_rowcol(*start))
    if goal is not None:
        a["goal"] = tuple(int(v) for v in g.lonlat_to_rowcol(*goal))
    a.setdefault("sci", None)
    return a


def snap(data, tier, lon, lat, max_m, what="point"):
    """Move a point to passable ground if needed. Same result shape as point.snap_point."""
    if tier == JEZERO:
        return snap_point(data, normalize_lon(lon), lat, max_m, what)
    lon = normalize_lon(lon)
    a = area(data, tier, [(lon, lat)], max_m + 3 * data.global_dem.resolution_m)
    r, c = (int(v) for v in a["grid"].lonlat_to_rowcol(lon, lat))
    rc, moved = snap_to_walkable(a["cls"], a["z"], (r, c), float(a["dx"][r]), a["dy"], max_m)
    if rc is None:
        why = "no elevation data here" if np.isnan(a["z"][r, c]) else "terrain is very steep even at 200 m"
        raise UserError(f"{what} cannot be used ({why}) and there is no better ground within {max_m:.0f} m. "
                        "Please pick another place.")
    lon2, lat2 = (lon, lat) if moved == 0 else a["grid"].rowcol_to_lonlat(*rc)
    out = {"lon": round(float(lon2), 6), "lat": round(float(lat2), 6), "moved_m": round(moved, 1),
           "requested": {"lon": lon, "lat": lat}}
    if moved > 0:
        out["message"] = f"{what} moved {moved:.0f} m (clicked on steep or missing 200 m terrain)"
    return out


def point(data, tier, lon, lat, base=None):
    """What is at one location, for either tier."""
    if tier == JEZERO:
        out = point_info(data, normalize_lon(lon), lat, base)
        out["data_tier"] = describe(data, tier)
        return out
    lon = normalize_lon(lon)
    a = area(data, tier, [(lon, lat)], 3 * data.global_dem.resolution_m)
    r, c = (int(v) for v in a["grid"].lonlat_to_rowcol(lon, lat))
    z, sl = a["z"][r, c], a["slope"][r, c]
    return {"lon": lon, "lat": lat,
            "elevation_m": None if np.isnan(z) else round(float(z), 1),
            "slope_deg": None if np.isnan(sl) else round(float(sl), 1),
            "slope_scale_m": data.global_dem.resolution_m,
            "terrain_class": None, "terrain_class_name": "not classified (200 m data)",
            "walkable": None if np.isnan(z) else bool(a["cls"][r, c] != NOGO),
            "geologic_unit": None, "inside_hirise": False, "dem": DEM_LABEL,
            "data_tier": describe(data, tier)}


def great_circle_km(a, b, radius_m):
    """Distance on the sphere between two (lon, lat) points."""
    l1, p1, l2, p2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin((l2 - l1) / 2) ** 2
    return 2 * radius_m * math.asin(min(1.0, math.sqrt(h))) / 1000
