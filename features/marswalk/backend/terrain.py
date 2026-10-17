"""Phase 1: terrain — DEM loading, lon/lat <-> pixel, slope, roughness, traversability classes.

Concepts
- NoData: a special number (here -3.4e38) meaning "no measurement". We turn it into NaN
  so it can never be mistaken for a real elevation.
- Projection: the DEM is a flat grid in metres. To go from lon/lat to a pixel we use the
  DEM's own CRS (and its geodetic_crs = the Mars sphere lon/lat it is based on).
- Equirectangular scale: these DEMs are only true-scale east-west at one latitude (lat_ts).
  At other latitudes a pixel is really dx * cos(lat) / cos(lat_ts) metres wide; we correct for that.
"""
import json
import math
import warnings

import numpy as np
import rasterio
from pyproj import CRS, Transformer
from rasterio.windows import Window

from backend.io_utils import FIGURES, OUTPUTS, RAW, load_settings, provenance, setting

# Class codes used in every output raster
EASY, MEDIUM, HARD, NOGO = 0, 1, 2, 3
CLASS_NAMES = {EASY: "easy", MEDIUM: "medium", HARD: "hard", NOGO: "no-go"}
CLASS_NODATA = 255


# ------------------------------------------------------------------ lon/lat <-> pixel
class DemGrid:
    """One shared converter between lon/lat (deg, Mars 2000 sphere) and a raster's pixels."""

    def __init__(self, crs_wkt, transform, width, height):
        self.crs = CRS.from_wkt(crs_wkt)
        self.transform = transform
        self.width, self.height = width, height
        assert transform.b == 0 and transform.d == 0, "rotated grids not supported"
        self._to_xy = Transformer.from_crs(self.crs.geodetic_crs, self.crs, always_xy=True)
        self._to_ll = Transformer.from_crs(self.crs, self.crs.geodetic_crs, always_xy=True)
        with warnings.catch_warnings():  # to_dict() warns that PROJ strings are lossy; we only need lat_ts
            warnings.simplefilter("ignore", UserWarning)
            p = self.crs.to_dict()
        self.lat_ts = p.get("lat_ts", 0.0)

    @classmethod
    def from_dataset(cls, src):
        return cls(src.crs.to_wkt(), src.transform, src.width, src.height)

    def lonlat_to_xy(self, lon, lat):
        return self._to_xy.transform(lon, lat)

    def xy_to_lonlat(self, x, y):
        return self._to_ll.transform(x, y)

    def lonlat_to_rowcol(self, lon, lat):
        """Returns (row, col) as integer arrays (pixel that contains the point)."""
        x, y = self.lonlat_to_xy(np.asarray(lon, float), np.asarray(lat, float))
        t = self.transform  # north-up grid (no rotation terms)
        col, row = (np.asarray(x) - t.c) / t.a, (np.asarray(y) - t.f) / t.e
        return np.floor(row).astype(int), np.floor(col).astype(int)

    def rowcol_to_lonlat(self, row, col):
        """Pixel centre -> (lon, lat)."""
        t = self.transform
        x = t.c + (np.asarray(col, float) + 0.5) * t.a
        y = t.f + (np.asarray(row, float) + 0.5) * t.e
        return self.xy_to_lonlat(x, y)

    def inside(self, row, col):
        row, col = np.asarray(row), np.asarray(col)
        return (row >= 0) & (row < self.height) & (col >= 0) & (col < self.width)

    def row_latitudes(self, row0=0, nrows=None):
        nrows = self.height if nrows is None else nrows
        rows = np.arange(row0, row0 + nrows)
        _, lat = self.rowcol_to_lonlat(rows, np.zeros_like(rows))
        return np.asarray(lat)

    def ground_dx(self, row0=0, nrows=None):
        """True east-west pixel size (m) for each row, corrected for the equirectangular scale."""
        lat = self.row_latitudes(row0, nrows)
        return abs(self.transform.a) * np.cos(np.radians(lat)) / math.cos(math.radians(self.lat_ts))


class LocalGrid(DemGrid):
    """Metre grid for a window of a lon/lat (degree) raster such as the global DEM.

    The window is treated as an equirectangular map centred on (lon0, lat_ts):
        x = R * cos(lat_ts) * (lon - lon0)   [radians],   y = R * lat
    so its pixels are a regular grid in metres and every DemGrid method works. Longitudes come back
    CONTINUOUS around lon0 (they may pass +/-180 near the date line) so routes never jump by 360 deg.
    """

    def __init__(self, lon0, lat_ts, radius, transform, width, height):
        self.lon0, self.lat_ts, self.radius = float(lon0), float(lat_ts), float(radius)
        self.transform, self.width, self.height = transform, width, height
        self.crs = CRS.from_proj4(f"+proj=eqc +lat_ts={lat_ts} +lat_0=0 +lon_0={lon0} +x_0=0 +y_0=0 "
                                  f"+R={radius} +units=m +no_defs")
        self._k = self.radius * math.cos(math.radians(self.lat_ts))

    def lonlat_to_xy(self, lon, lat):
        dlon = (np.asarray(lon, float) - self.lon0 + 180.0) % 360.0 - 180.0   # shortest way round
        return self._k * np.radians(dlon), self.radius * np.radians(np.asarray(lat, float))

    def xy_to_lonlat(self, x, y):
        return self.lon0 + np.degrees(np.asarray(x, float) / self._k), np.degrees(np.asarray(y, float) / self.radius)


def normalize_lon(lon):
    """Any longitude (0..360 or -180..180 or beyond) -> [-180, 180)."""
    return (float(lon) + 180.0) % 360.0 - 180.0


# ------------------------------------------------------------------ reading
def read_dem(path=None, window=None):
    """Read a DEM (or a window of it) as float64 with NaN for NoData. Returns (z, grid)."""
    path = path or RAW["ctx_dem"]
    with rasterio.open(path) as src:
        window = window or Window(0, 0, src.width, src.height)
        z = src.read(1, window=window).astype("float64")
        if src.nodata is not None:
            z[z == src.nodata] = np.nan
        z[z < -1e30] = np.nan  # float32 NoData is sometimes stored with rounding error
        grid = DemGrid(src.crs.to_wkt(), src.window_transform(window), int(window.width), int(window.height))
    return z, grid


# ------------------------------------------------------------------ terrain metrics
def slope_deg(z, dx, dy):
    """Slope in degrees. dx may be a number or one value per row (ground-corrected)."""
    dx = np.broadcast_to(np.asarray(dx, float).reshape(-1, 1), z.shape) if np.ndim(dx) else dx
    dz_dy, dz_dx_px = np.gradient(z, 1.0, 1.0)  # change per pixel step
    dz_dx = dz_dx_px / dx
    dz_dy = dz_dy / dy
    slope = np.degrees(np.arctan(np.hypot(dz_dx, dz_dy)))
    slope[np.isnan(z)] = np.nan  # np.gradient skips the centre pixel: never give NoData a slope
    return slope


def roughness_m(z):
    """Local roughness (m) in a 3x3 window = std of elevation left over after removing the
    best-fit tilted plane. A smooth slope therefore has roughness 0; bumps, boulders and
    scarps that the plane cannot follow give large values. Any NaN in the window -> NaN."""
    zc = z.astype("float64")
    h, w = zc.shape
    pad = np.pad(zc, 1, constant_values=np.nan)
    s1 = np.zeros((h, w)); s2 = np.zeros((h, w)); sx = np.zeros((h, w)); sy = np.zeros((h, w))
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            d = pad[1 + dr:1 + dr + h, 1 + dc:1 + dc + w] - zc  # relative to centre: keeps precision
            s1 += d; s2 += d * d; sx += dc * d; sy += dr * d
    # residual sum of squares of a least-squares plane on a 3x3 grid (sum x^2 = sum y^2 = 6)
    rss = s2 - s1 * s1 / 9.0 - sx * sx / 6.0 - sy * sy / 6.0
    return np.sqrt(np.clip(rss, 0, None) / 9.0)


def classify_slope(slope, easy_max, medium_max, hard_max):
    """0 easy (<easy_max), 1 medium, 2 hard, 3 no-go (>=hard_max), 255 = no data."""
    cls = np.full(slope.shape, CLASS_NODATA, dtype="uint8")
    ok = ~np.isnan(slope)
    cls[ok & (slope < easy_max)] = EASY
    cls[ok & (slope >= easy_max) & (slope < medium_max)] = MEDIUM
    cls[ok & (slope >= medium_max) & (slope < hard_max)] = HARD
    cls[ok & (slope >= hard_max)] = NOGO
    return cls


def class_thresholds(settings):
    return (setting(settings, "terrain.slope_easy_max"),
            setting(settings, "terrain.slope_medium_max"),
            setting(settings, "terrain.slope_hard_max"))


# ------------------------------------------------------------------ writing
def _write_tif(path, arr, profile, nodata, tags):
    prof = profile.copy()
    prof.update(dtype=arr.dtype.name, count=1, nodata=nodata, compress="deflate",
                tiled=True, blockxsize=512, blockysize=512)
    with rasterio.open(path, "w", **prof) as dst:
        dst.write(arr, 1)
        dst.update_tags(**tags)


def run():
    settings = load_settings()
    keys = ["terrain.slope_easy_max", "terrain.slope_medium_max", "terrain.slope_hard_max",
            "terrain.roughness_window"]
    prov = provenance(["ctx_dem"], keys, settings)

    with rasterio.open(RAW["ctx_dem"]) as src:
        profile = src.profile
    z, grid = read_dem()
    dx_rows = grid.ground_dx()
    dy = abs(grid.transform.e)

    slope = slope_deg(z, dx_rows, dy)
    rough = roughness_m(z)
    cls = classify_slope(slope, *class_thresholds(settings))

    out = OUTPUTS / "terrain"
    out.mkdir(parents=True, exist_ok=True)
    tags = {"provenance": json.dumps(prov)}
    _write_tif(out / "slope_ctx.tif", np.where(np.isnan(slope), -9999, slope).astype("float32"), profile, -9999, tags)
    _write_tif(out / "roughness_ctx.tif", np.where(np.isnan(rough), -9999, rough).astype("float32"), profile, -9999, tags)
    _write_tif(out / "traversability_ctx.tif", cls, profile, CLASS_NODATA,
               {**tags, "classes": json.dumps(CLASS_NAMES)})

    stats = _stats(z, slope, rough, cls, grid, dx_rows)
    stats["_provenance"] = prov
    (out / "terrain_stats.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
    _print_stats(stats)
    _figures(z, slope, rough, cls, grid)
    return stats


def _stats(z, slope, rough, cls, grid, dx_rows):
    v = ~np.isnan(z)
    s = slope[~np.isnan(slope)]
    r = rough[~np.isnan(rough)]
    n_cls = int((cls != CLASS_NODATA).sum())
    pct = lambda a, q: [round(float(x), 2) for x in np.percentile(a, q)]
    return {
        "dem_pixels": int(z.size), "valid_pixels": int(v.sum()), "nodata_pixels": int((~v).sum()),
        "nodata_percent": round(100 * (~v).sum() / z.size, 2),
        "elevation_m": {"min": round(float(np.nanmin(z)), 1), "max": round(float(np.nanmax(z)), 1)},
        "ground_dx_m": {"min": round(float(dx_rows.min()), 3), "max": round(float(dx_rows.max()), 3)},
        "slope_deg": {"mean": round(float(s.mean()), 2), "max": round(float(s.max()), 1),
                      "p50_p90_p99": pct(s, [50, 90, 99])},
        "roughness_m": {"mean": round(float(r.mean()), 3), "max": round(float(r.max()), 1),
                        "p50_p90_p99_p999": pct(r, [50, 90, 99, 99.9])},
        "class_percent": {CLASS_NAMES[k]: round(100 * float((cls == k).sum()) / n_cls, 2) for k in CLASS_NAMES},
    }


def _print_stats(st):
    print(f"DEM pixels           : {st['dem_pixels']:,}  (NoData {st['nodata_pixels']:,} = {st['nodata_percent']} %)")
    print(f"Elevation            : {st['elevation_m']['min']} .. {st['elevation_m']['max']} m")
    print(f"True E-W pixel size  : {st['ground_dx_m']['min']} .. {st['ground_dx_m']['max']} m (nominal 20 m)")
    sl = st["slope_deg"]
    print(f"Slope                : mean {sl['mean']} deg, max {sl['max']} deg, median/90%/99% = {sl['p50_p90_p99']} deg")
    ro = st["roughness_m"]
    print(f"Roughness (3x3)      : mean {ro['mean']} m, max {ro['max']} m, median/90/99/99.9% = {ro['p50_p90_p99_p999']} m")
    print("Classes (% of valid) : " + ", ".join(f"{k} {v}%" for k, v in st["class_percent"].items()))


def _figures(z, slope, rough, cls, grid, step=4):
    """Overview figure (decimated by `step` for plotting only) with the rover path on top."""
    import geopandas as gpd
    import matplotlib.pyplot as plt
    from matplotlib.colors import BoundaryNorm, ListedColormap

    FIGURES.mkdir(exist_ok=True)
    zz, ss, rr, cc = (a[::step, ::step] for a in (z, slope, rough, cls))
    cc = np.where(cc == CLASS_NODATA, np.nan, cc).astype(float)

    # hillshade (sun from NW, 45 deg) for a readable background
    gy, gx = np.gradient(zz, 20.0 * step)
    az, alt = np.radians(315), np.radians(45)
    sl, asp = np.arctan(np.hypot(gx, gy)), np.arctan2(-gx, gy)
    shade = np.sin(alt) * np.cos(sl) + np.cos(alt) * np.sin(sl) * np.cos(az - asp)

    rover = gpd.read_file(RAW["rover_path"])
    rx, ry = zip(*rover.geometry.iloc[0].coords)
    r, c = grid.lonlat_to_rowcol(rx, ry)
    r, c = r / step, c / step

    fig, axes = plt.subplots(1, 3, figsize=(18, 7))
    axes[0].imshow(shade, cmap="gray")
    im = axes[0].imshow(ss, cmap="magma", vmin=0, vmax=30, alpha=0.55)
    fig.colorbar(im, ax=axes[0], shrink=0.7, label="slope (deg)")
    axes[0].set_title("Slope (CTX 20 m)")

    im = axes[1].imshow(rr, cmap="viridis", vmin=0, vmax=float(np.nanpercentile(rough, 99)))
    fig.colorbar(im, ax=axes[1], shrink=0.7, label="roughness (m)")
    axes[1].set_title("Roughness: 3x3 residual std")

    cmap = ListedColormap(["#2e8b57", "#f0c419", "#e67e22", "#c0392b"])
    axes[2].imshow(shade, cmap="gray")
    axes[2].imshow(cc, cmap=cmap, norm=BoundaryNorm([-0.5, 0.5, 1.5, 2.5, 3.5], 4), alpha=0.6)
    axes[2].set_title("Walking classes: green easy / yellow medium / orange hard / red no-go")
    for ax in axes:
        ax.plot(c, r, color="cyan", lw=1.2, label="Perseverance path")
        ax.set_xticks([]); ax.set_yticks([])
    axes[0].legend(loc="lower left", fontsize=8)
    plt.tight_layout()
    plt.savefig(FIGURES / "terrain_overview.png", dpi=110)

    # zoom on the rover area: path should sit mostly on green/yellow
    pad = 2000 / (20.0 * step)  # 2 km margin, in plot pixels
    r0, r1 = r.min() - pad, r.max() + pad
    c0, c1 = c.min() - pad, c.max() + pad
    for ax in axes:
        ax.set_xlim(c0, c1); ax.set_ylim(r1, r0)
    plt.savefig(FIGURES / "terrain_rover_zoom.png", dpi=110)
    plt.close(fig)

    fig, ax = plt.subplots(1, 2, figsize=(12, 4))
    ax[0].hist(slope[~np.isnan(slope)], bins=np.arange(0, 61, 1), color="#555")
    for t in (5, 15, 20):
        ax[0].axvline(t, color="red", ls="--", lw=1)
    ax[0].set_yscale("log"); ax[0].set_xlabel("slope (deg)"); ax[0].set_ylabel("pixels")
    ax[0].set_title("Slope distribution (red = class limits)")
    rv = rough[~np.isnan(rough)]
    ax[1].hist(rv, bins=np.linspace(0, np.percentile(rv, 99.9), 80), color="#555")
    ax[1].set_yscale("log"); ax[1].set_xlabel("roughness (m)"); ax[1].set_title("Roughness distribution")
    plt.tight_layout(); plt.savefig(FIGURES / "terrain_histograms.png", dpi=110); plt.close(fig)


if __name__ == "__main__":
    run()
