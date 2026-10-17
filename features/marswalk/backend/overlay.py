"""Map overlays rendered per view (one PNG of all Mars is not practical).

GET /api/overlay.png?west=..&south=..&east=..&north=..&width=..  returns a PNG that exactly covers the
requested lon/lat box (plain lon/lat image: place it with those bounds). What it shows depends on the view:

  walking_classes : wherever the Jezero CTX map has data and <= 400 m per pixel -> easy/medium/hard/no-go colours
                    (drawn on top of the slope ramp, so tiles that only partly cover Jezero show both)
  slope_deg       : anywhere, <= 500 m per pixel -> slope from the 200 m DEM as a colour ramp (NO class
                    labels: 200 m slopes are not walker slopes)
  elevation       : zoomed out further -> shaded relief tinted by height (slope is meaningless there)
"""
import io
import math

import numpy as np
from PIL import Image

from backend import tiers
from backend.io_utils import setting
from backend.point import UserError
from backend.terrain import CLASS_NODATA, normalize_lon, slope_deg

CLASS_RGBA = {0: (46, 139, 87, 150), 1: (240, 196, 25, 150), 2: (230, 126, 34, 170), 3: (192, 57, 43, 180)}
# colour ramps: (value, (r, g, b)) - linear in between
SLOPE_RAMP = [(0, (255, 255, 229)), (5, (254, 227, 145)), (10, (254, 178, 76)), (15, (240, 100, 40)),
              (20, (200, 30, 30)), (30, (110, 0, 40))]
ELEV_RAMP = [(-8000, (40, 60, 120)), (-4000, (70, 130, 150)), (-2000, (120, 170, 120)), (0, (200, 190, 130)),
             (4000, (190, 130, 90)), (10000, (150, 90, 80)), (21000, (245, 245, 245))]
JEZERO_CLASS_MAX_RES_M = 400.0     # coarser than this, 20 m classes would be mostly guesswork


def _ramp(values, ramp):
    xs = [p[0] for p in ramp]
    out = np.zeros(values.shape + (3,), dtype="uint8")
    for i in range(3):
        out[..., i] = np.interp(values, xs, [p[1][i] for p in ramp]).astype("uint8")
    return out


def _render_imagery(data, west, south, east, north, width, layer):
    from backend import imagery
    s = data.settings
    if not (-90 <= south < north <= 90):
        raise UserError("overlay needs south < north, both between -90 and 90")
    span = (east - west) % 360.0 or 360.0
    max_px = int(setting(s, "global_tier.overlay_max_px"))
    width = int(min(max(16, width), max_px))
    height = int(min(max_px, max(8, round(width * (north - south) / span))))
    R = setting(s, "visibility.mars_radius")
    res_m = math.radians((north - south) / height) * R
    rgba = imagery.render(data, layer, west, south, east, north, width, height, res_m, R)
    meta = {"layer": layer, "data_tier": tiers.JEZERO if layer == "photo" else tiers.GLOBAL,
            "resolution_m": round(res_m, 1), "bounds_lonlat": [west, south, west + span, north],
            "size_px": [width, height]}
    return _png(rgba), meta


def legend():
    """Static description of the three layers, for /api/info."""
    return {
        "walking_classes": {"where": f"inside Jezero, <= {JEZERO_CLASS_MAX_RES_M:.0f} m per pixel",
                            "colours": {"easy": list(CLASS_RGBA[0]), "medium": list(CLASS_RGBA[1]),
                                        "hard": list(CLASS_RGBA[2]), "no-go": list(CLASS_RGBA[3])}},
        "slope_deg": {"where": "anywhere, when zoomed in", "note": "slope from the 200 m DEM - NOT walker slope",
                      "ramp": [{"value": v, "rgb": list(c)} for v, c in SLOPE_RAMP]},
        "color": {"where": "anywhere", "note": "realistic: Viking colour mosaic (925 m) x relief shading from the 200 m DEM"},
        "tint": {"where": "anywhere", "note": "Viking colour only (regional colour)"},
        "tan": {"where": "anywhere", "note": "plain natural Mars tan, for a light colour wash over grey photos"},
        "photo": {"where": "inside the HiRISE photo strip in Jezero, <= 60 m per pixel",
                  "note": "real HiRISE photo (0.5 m), coloured with the Viking mosaic; transparent elsewhere"},
        "elevation": {"where": "when zoomed out", "unit": "m (MOLA areoid)",
                      "ramp": [{"value": v, "rgb": list(c)} for v, c in ELEV_RAMP]},
    }


def _png(rgba):
    buf = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(buf, format="PNG")
    return buf.getvalue()


def _global_rgba(data, west, south, east, north, span, width, height, res_m, layer):
    """Slope ramp (zoomed in) or shaded elevation (zoomed out) from the 200 m DEM, width x height pixels."""
    s = data.settings
    R = setting(s, "visibility.mars_radius")
    # never compute on pixels finer than the data: read at native size, enlarge the picture afterwards
    out_w, out_h = width, height
    nat_w = max(8, int(math.ceil(span / data.global_dem.res)))
    nat_h = max(8, int(math.ceil((north - south) / data.global_dem.res)))
    if nat_w < width:
        width, height = nat_w, nat_h
    lats = north - (np.arange(height) + 0.5) * (north - south) / height
    z = data.global_dem.view(west, south, east, north, width, height)
    dy = math.radians((north - south) / height) * R
    dx = math.radians(span / width) * R * np.cos(np.radians(np.clip(lats, -89.9, 89.9)))
    res_m = max(res_m, dy)
    want_slope = layer == "slope_deg" or (layer == "auto" and res_m <= setting(s, "global_tier.overlay_slope_max_res_m"))
    rgba = np.zeros((height, width, 4), "uint8")
    if want_slope:
        sl = slope_deg(z, dx, dy)
        rgba[..., :3] = _ramp(np.nan_to_num(sl), SLOPE_RAMP)
        rgba[..., 3] = np.where(np.isnan(sl), 0, 170)
        used = "slope_deg"
    else:
        gy, gx = np.gradient(np.nan_to_num(z, nan=0.0))
        gx, gy = gx / dx[:, None], gy / dy
        az, alt = math.radians(315), math.radians(45)
        slp, asp = np.arctan(np.hypot(gx, gy) * 3), np.arctan2(-gx, gy)       # x3: exaggerate relief
        shade = np.clip(np.sin(alt) * np.cos(slp) + np.cos(alt) * np.sin(slp) * np.cos(az - asp), 0.25, 1.0)
        rgba[..., :3] = (_ramp(np.nan_to_num(z), ELEV_RAMP) * shade[..., None]).astype("uint8")
        rgba[..., 3] = np.where(np.isnan(z), 0, 220)
        used = "elevation"
    if (width, height) != (out_w, out_h):
        rgba = np.array(Image.fromarray(rgba, "RGBA").resize((out_w, out_h), Image.BILINEAR))
    return rgba, used, res_m


def render(data, west, south, east, north, width, layer="auto"):
    """Returns (png_bytes, meta). meta: layer, data_tier, resolution_m, bounds_lonlat, size_px."""
    s = data.settings
    if layer in ("color", "tint", "tan", "photo"):                  # realistic imagery (backend/imagery.py)
        return _render_imagery(data, west, south, east, north, width, layer)
    if not (-90 <= south < north <= 90):
        raise UserError("overlay needs south < north, both between -90 and 90")
    span = (east - west) % 360.0 or 360.0
    max_px = int(setting(s, "global_tier.overlay_max_px"))
    width = int(min(max(16, width), max_px))
    height = int(min(max_px, max(8, round(width * (north - south) / span))))
    R = setting(s, "visibility.mars_radius")
    res_m = math.radians((north - south) / height) * R
    lats = north - (np.arange(height) + 0.5) * (north - south) / height
    lons = west + (np.arange(width) + 0.5) * span / width

    # 1) whole-Mars base picture (slope ramp or shaded elevation), unless only classes were asked for
    rgba, used, tier = np.zeros((height, width, 4), "uint8"), None, tiers.GLOBAL
    if layer != "walking_classes" and data.global_dem is not None:
        rgba, used, res_m = _global_rgba(data, west, south, east, north, span, width, height, res_m, layer)
    # 2) Jezero walking classes on top, pixel by pixel, wherever the 20 m map has data
    #    (also in tiles that only partly overlap Jezero, so there is no patchwork at tile edges)
    w, s_, e, n = data.bounds_ll
    overlaps = not (normalize_lon(west) > e or normalize_lon(west) + span < w or north < s_ or south > n)
    if layer in ("auto", "walking_classes") and overlaps and res_m <= JEZERO_CLASS_MAX_RES_M:
        lon_g, lat_g = np.meshgrid(np.array([normalize_lon(x) for x in lons]), lats)
        r, c = data.grid.lonlat_to_rowcol(lon_g.ravel(), lat_g.ravel())
        ok = data.grid.inside(r, c)
        cls = np.full(r.shape, CLASS_NODATA, "uint8")
        cls[ok] = data.cls[r[ok], c[ok]]
        cls = cls.reshape(height, width)
        if (cls != CLASS_NODATA).any():
            for k, col in CLASS_RGBA.items():
                rgba[cls == k] = col
            used, tier = "walking_classes", tiers.JEZERO
    if used is None:
        if data.global_dem is None:
            raise UserError("this view needs the whole-Mars DEM, which is not installed (see README).")
        used = "walking_classes"                                    # asked for classes outside Jezero: empty image
    meta = {"layer": used, "data_tier": tier, "resolution_m": round(res_m, 1),
            "bounds_lonlat": [west, south, west + span, north], "size_px": [width, height]}
    return _png(rgba), meta
