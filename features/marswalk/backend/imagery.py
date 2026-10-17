"""Realistic map imagery for the 3D view (local, works offline).

Three extra overlay layers (GET /api/overlay.png?...&layer=...):
  color : Viking colour mosaic (925 m, NASA/USGS) x relief shading from the 200 m DEM -> natural-looking Mars
  tint  : the Viking colour alone (regional colour)
  tan   : a plain natural Mars tan - the 3D page lays it lightly over the grey CTX photos
  photo : the real HiRISE photo we have (ESP_088206_1985_RED, 0.5 m, part of Jezero), given a natural Mars tan;
          transparent outside the photo
If the Viking file is not installed yet, `color` falls back to a plain Mars-brown x relief and `photo` to a fixed tint.
"""
import math
import os

import numpy as np
import rasterio
from rasterio.windows import Window

from backend.io_utils import RAW
from backend.terrain import DemGrid, normalize_lon

MARS_BROWN = np.array([176, 118, 82], float)            # fallback colour when no colour mosaic is installed
PHOTO_MAX_RES_M = 60.0                                   # coarser than this the 0.5 m photo adds nothing
PHOTO_TAN = np.array([1.21, 0.98, 0.82])                 # warm Mars tan for grey photos (mean 1.0)


class ColorMosaic:
    """Whole-planet RGB mosaic in an equirectangular (lat_ts = 0) or lon/lat grid, read in windows."""

    def __init__(self, path):
        self.path = str(path)
        with rasterio.open(self.path) as src:
            self.width, self.height = src.width, src.height
            b = src.bounds
            if src.crs.is_geographic:
                k = 1.0
            else:                                        # metres on a sphere with true scale at the equator
                k = math.radians(1) * float(src.crs.to_dict().get("R", 3396190))
            self.left, self.top = b.left / k, b.top / k
            self.res = src.res[0] / k                    # degrees per pixel
        self.wraps = self.width * self.res > 359.9

    def view(self, west, south, east, north, out_w, out_h):
        """RGB (out_h, out_w, 3) float 0..255 for a lon/lat box; NaN outside the mosaic."""
        west = normalize_lon(west)
        span = (east - west) % 360.0 or 360.0
        out = np.full((out_h, out_w, 3), np.nan)
        n2, s2 = min(north, self.top), max(south, self.top - self.height * self.res)
        if n2 <= s2:
            return out
        i0 = int(round((north - n2) / (north - south) * out_h)); i1 = int(round((north - s2) / (north - south) * out_h))
        if i1 <= i0:
            return out
        r0 = max(0, int((self.top - n2) / self.res))
        r1 = min(self.height, max(r0 + 1, int(math.ceil((self.top - s2) / self.res))))
        c0 = int(math.floor((west - self.left) / self.res)); ncols = max(1, int(round(span / self.res)))
        h = i1 - i0
        with rasterio.open(self.path) as src:
            def part(cs, n, w):
                return src.read([1, 2, 3], window=Window(cs, r0, n, r1 - r0), out_shape=(3, h, w))
            W = self.width
            if not self.wraps or (c0 >= 0 and c0 + ncols <= W):
                c0 = max(0, c0); ncols = min(ncols, W - c0)
                a = part(c0, ncols, out_w)
            else:
                c0 %= W
                n1 = W - c0
                w2 = int(round(out_w * (ncols - n1) / ncols))
                pieces = [part(c0, n1, out_w - w2)] + ([part(0, ncols - n1, w2)] if w2 > 0 else [])
                a = np.concatenate(pieces, axis=2)
        rgb = np.moveaxis(a, 0, -1).astype(float)
        rgb[(a == 0).all(axis=0)] = np.nan               # 0,0,0 = no data
        out[i0:i1] = rgb
        return out


class HirisePhoto:
    """The single HiRISE image we have, read at the right level of detail for a view."""

    def __init__(self, path):
        self.path = str(path)
        with rasterio.open(self.path) as src:
            self.grid = DemGrid.from_dataset(src)
            self.width, self.height, self.res_m = src.width, src.height, abs(src.transform.a)
            ov = src.read(1, out_shape=(max(1, src.height // 64), max(1, src.width // 64)))
        v = ov[ov > 0]
        self.lo, self.hi = (np.percentile(v, [1, 99]) if v.size else (0, 1))   # contrast stretch
        lon0, lat0 = self.grid.rowcol_to_lonlat(self.height - 1, 0)
        lon1, lat1 = self.grid.rowcol_to_lonlat(0, self.width - 1)
        self.bounds_ll = [float(min(lon0, lon1)), float(lat0), float(max(lon0, lon1)), float(lat1)]

    def view(self, lons, lats, res_m):
        """Grey 0..1 for a grid of output pixel centres (2D arrays); NaN outside the photo."""
        x, y = self.grid.lonlat_to_xy(lons, lats)
        t = self.grid.transform
        col, row = (np.asarray(x) - t.c) / t.a, (np.asarray(y) - t.f) / t.e
        inside = (row >= 0) & (row < self.height) & (col >= 0) & (col < self.width)
        out = np.full(lons.shape, np.nan)
        if not inside.any():
            return out
        r0, r1 = int(row[inside].min()), int(math.ceil(row[inside].max())) + 1
        c0, c1 = int(col[inside].min()), int(math.ceil(col[inside].max())) + 1
        r1, c1 = min(r1, self.height), min(c1, self.width)
        dec = max(1, int(res_m / self.res_m))              # read only as much detail as the view can show
        with rasterio.open(self.path) as src:
            a = src.read(1, window=Window(c0, r0, c1 - c0, r1 - r0),
                         out_shape=(max(1, (r1 - r0) // dec), max(1, (c1 - c0) // dec)))
        rr = np.clip(((row[inside] - r0) * a.shape[0] / (r1 - r0)).astype(int), 0, a.shape[0] - 1)
        cc = np.clip(((col[inside] - c0) * a.shape[1] / (c1 - c0)).astype(int), 0, a.shape[1] - 1)
        v = a[rr, cc].astype(float)
        g = np.clip((v - self.lo) / (self.hi - self.lo), 0, 1)
        g[v == 0] = np.nan                                   # 0 = outside the image strip
        out[inside] = g
        return out


_cache = {}


def mosaic():
    """ColorMosaic if the Viking file is installed, else None (checked again on each call until found)."""
    if "mosaic" not in _cache:
        p = RAW["viking_color"]
        if not os.path.exists(p):
            return None
        _cache["mosaic"] = ColorMosaic(p)
    return _cache["mosaic"]


def photo():
    if "photo" not in _cache:
        _cache["photo"] = HirisePhoto(RAW["hirise_image"]) if os.path.exists(RAW["hirise_image"]) else None
    return _cache["photo"]


def _shade(data, west, south, east, north, span, w, h, R):
    """Relief shading 0.45..1.25 from the 200 m DEM (1.0 on flat ground), or ones if not installed."""
    if data.global_dem is None:
        return np.ones((h, w))
    z = data.global_dem.view(west, south, east, north, w, h)
    lats = north - (np.arange(h) + 0.5) * (north - south) / h
    dy = math.radians((north - south) / h) * R
    dx = math.radians(span / w) * R * np.cos(np.radians(np.clip(lats, -89.9, 89.9)))
    gy, gx = np.gradient(np.nan_to_num(z, nan=float(np.nanmean(z)) if np.isfinite(z).any() else 0.0))
    gx, gy = gx / dx[:, None], gy / dy
    slp, asp = np.arctan(np.hypot(gx, gy) * 2), np.arctan2(-gx, gy)
    az, alt = math.radians(315), math.radians(40)
    s = np.sin(alt) * np.cos(slp) + np.cos(alt) * np.sin(slp) * np.cos(az - asp)
    return np.clip(0.45 + 0.8 * (s - np.sin(alt)) / (1 - np.sin(alt)) + 0.35, 0.45, 1.25)


def render(data, layer, west, south, east, north, width, height, res_m, R):
    """RGBA uint8 (height, width, 4) for layer 'color', 'tint', 'tan' or 'photo'."""
    span = (east - west) % 360.0 or 360.0
    m = mosaic()
    rgba = np.zeros((height, width, 4), "uint8")
    if layer in ("color", "tint"):
        rgb = m.view(west, south, east, north, width, height) if m else np.full((height, width, 3), np.nan)
        missing = np.isnan(rgb).any(axis=2)
        rgb[missing] = MARS_BROWN
        if layer == "color":
            # relief from the 200 m DEM, computed at no finer than the DEM's own pixels
            nat_w = max(8, int(math.ceil(span / data.global_dem.res))) if data.global_dem else width
            sw, sh = (min(width, nat_w), max(8, int(round(min(width, nat_w) * height / width))))
            sh_img = _shade(data, west, south, east, north, span, sw, sh, R)
            if (sw, sh) != (width, height):
                from PIL import Image
                sh_img = np.asarray(Image.fromarray(sh_img.astype("float32"), "F").resize((width, height), Image.BILINEAR))
            rgb = rgb * sh_img[..., None]
        rgba[..., :3] = np.clip(rgb, 0, 255).astype("uint8")
        rgba[..., 3] = 255
        return rgba
    if layer == "photo":
        p = photo()
        if p is None or res_m > PHOTO_MAX_RES_M:
            return rgba
        b = p.bounds_ll
        if normalize_lon(west) > b[2] or normalize_lon(west) + span < b[0] or north < b[1] or south > b[3]:
            return rgba
        lats = north - (np.arange(height) + 0.5) * (north - south) / height
        lons = np.array([normalize_lon(x) for x in west + (np.arange(width) + 0.5) * span / width])
        lon_g, lat_g = np.meshgrid(lons, lats)
        g = p.view(lon_g, lat_g, res_m)
        ok = ~np.isnan(g)
        if not ok.any():
            return rgba
        # a fixed natural Mars tan (the Viking colour around Jezero is a dark blue-grey that turns grey photos purple)
        rgb = np.clip(np.nan_to_num(g)[..., None] * 230.0 * PHOTO_TAN, 0, 255)
        rgba[..., :3] = rgb.astype("uint8")
        rgba[..., 3] = np.where(ok, 255, 0)
        return rgba
    if layer == "tan":                                     # plain natural Mars tan: colour wash over grey photos
        rgba[..., :3] = np.clip(PHOTO_TAN * 175.0, 0, 255).astype("uint8")
        rgba[..., 3] = 255
        return rgba
    raise ValueError(layer)
