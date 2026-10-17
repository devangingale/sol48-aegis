"""Pure functions for a single clicked location: what is here, and where is the nearest walkable ground."""
import math

import numpy as np
from shapely.geometry import Point

from backend.context import crop
from backend.io_utils import setting
from backend.terrain import CLASS_NAMES, CLASS_NODATA, NOGO
from backend.visibility import los_visible


class UserError(ValueError):
    """Bad input that the user can fix (the API answers HTTP 400 with this message)."""


def walkable(cls, z):
    """Cells a walker may stand on: easy / medium / hard with a valid elevation."""
    return (cls != CLASS_NODATA) & (cls != NOGO) & ~np.isnan(z)


def to_cell(data, lon, lat, what="point"):
    """(row, col) in the full CTX DEM, or UserError if the point is outside the map."""
    if not (-180 <= lon <= 360 and -90 <= lat <= 90):
        raise UserError(f"{what} ({lon}, {lat}) is not a valid longitude/latitude")
    r, c = data.grid.lonlat_to_rowcol(lon, lat)
    if not data.grid.inside(r, c):
        w, s, e, n = data.bounds_ll
        raise UserError(f"{what} ({lon:.4f} E, {lat:.4f} N) is outside the map "
                        f"(lon {w:.3f}..{e:.3f} E, lat {s:.3f}..{n:.3f} N)")
    return int(r), int(c)


def snap_to_walkable(cls, z, rc, dx, dy, max_m):
    """Nearest walkable cell to rc within max_m metres. Returns ((row, col), moved_m) or (None, None)."""
    r, c = rc
    ok = walkable(cls, z)
    if ok[r, c]:
        return (r, c), 0.0
    nr, nc = int(math.ceil(max_m / dy)), int(math.ceil(max_m / dx))
    r0, r1 = max(0, r - nr), min(cls.shape[0], r + nr + 1)
    c0, c1 = max(0, c - nc), min(cls.shape[1], c + nc + 1)
    rr, cc = np.mgrid[r0:r1, c0:c1]
    d = np.hypot((rr - r) * dy, (cc - c) * dx)
    cand = ok[r0:r1, c0:c1] & (d <= max_m)
    if not cand.any():
        return None, None
    i = np.argmin(np.where(cand, d, np.inf))
    return (int(rr.flat[i]), int(cc.flat[i])), float(d.flat[i])


def snap_point(data, lon, lat, max_m, what="point"):
    """Snap a lon/lat to walkable ground. Returns dict with the (possibly moved) lon/lat and a message."""
    r, c = to_cell(data, lon, lat, what)
    dx = float(data.dx_rows[r])
    (rc, moved) = snap_to_walkable(data.cls, data.z, (r, c), dx, data.dy, max_m)
    if rc is None:
        why = "no elevation data here" if np.isnan(data.z[r, c]) else \
            f"terrain is steeper than {setting(data.settings, 'terrain.slope_hard_max')} deg (no-go)"
        raise UserError(f"{what} is not walkable ({why}) and there is no walkable ground within {max_m:.0f} m. "
                        "Please pick another place.")
    # keep the exact click if it is already walkable; otherwise use the centre of the walkable cell
    lon2, lat2 = (lon, lat) if moved == 0 else data.grid.rowcol_to_lonlat(*rc)
    out = {"lon": round(float(lon2), 6), "lat": round(float(lat2), 6), "moved_m": round(moved, 1),
           "requested": {"lon": lon, "lat": lat}}
    if moved > 0:
        reason = "no elevation data" if np.isnan(data.z[r, c]) else f"{CLASS_NAMES.get(int(data.cls[r, c]), '?')} terrain"
        out["message"] = f"{what} moved {moved:.0f} m to walkable ground (clicked on {reason})"
    return out


def unit_at(data, x, y):
    """(symbol, name) of the geologic unit at projected x, y (CTX CRS), or (None, None)."""
    if data.units is None:
        return None, None
    p = Point(x, y)
    idx = data.units.sindex.query(p, predicate="intersects")
    if not len(idx):
        return None, None
    row = data.units.iloc[int(idx[0])]
    return str(row["symbol"]), str(row["name"])


def point_info(data, lon, lat, base=None):
    """Everything about one location. base: optional (lon, lat) of a radio base for line of sight."""
    s = data.settings
    r, c = to_cell(data, lon, lat)
    z = data.z[r, c]
    x, y = data.grid.lonlat_to_xy(lon, lat)
    sym, name = unit_at(data, x, y)
    pr = data.priorities.get(sym, (None, "")) if sym else (None, "")
    cls = int(data.cls[r, c])
    out = {
        "lon": lon, "lat": lat,
        "elevation_m": None if np.isnan(z) else round(float(z), 1),
        "slope_deg": None if np.isnan(data.slope[r, c]) else round(float(data.slope[r, c]), 1),
        "terrain_class": cls if cls != CLASS_NODATA else None,
        "terrain_class_name": CLASS_NAMES.get(cls, "no data"),
        "walkable": bool(walkable(data.cls[r:r + 1, c:c + 1], data.z[r:r + 1, c:c + 1])[0, 0]),
        "geologic_unit": {"symbol": sym, "name": name, "priority": pr[0], "reason": pr[1]} if sym else None,
        "inside_hirise": data.inside_hirise(lon, lat),
        "dem": "ctx_20m",
    }
    if base is not None:
        out["line_of_sight"] = los_to_base(data, base, (lon, lat))
    return out


def los_to_base(data, base_ll, point_ll):
    """Line of sight between a base antenna and a walker on the CTX DEM (curvature included)."""
    s = data.settings
    to_cell(data, *base_ll, what="base")
    area = crop(data, [base_ll, point_ll], 60)
    g = area["grid"]
    a = g.lonlat_to_rowcol(*base_ll); b = g.lonlat_to_rowcol(*point_ll)
    dx = float(np.mean(area["dx"]))
    vis = los_visible(area["z"], dx, area["dy"], (int(a[0]), int(a[1])), (int(b[0]), int(b[1])),
                      setting(s, "visibility.base_antenna_height"), setting(s, "visibility.walker_antenna_height"),
                      setting(s, "visibility.mars_radius"))
    xa, ya = data.grid.lonlat_to_xy(*base_ll); xb, yb = data.grid.lonlat_to_xy(*point_ll)
    return {"base": {"lon": base_ll[0], "lat": base_ll[1]}, "visible": vis,
            "distance_km": round(math.hypot(xb - xa, yb - ya) / 1000, 3), "dem": "ctx_20m"}
