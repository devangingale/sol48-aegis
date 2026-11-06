"""Build Cesium geographic quantized-mesh tiles from layered Mars DEM sources."""
from __future__ import annotations

import gzip
import json
import math
import multiprocessing as mp
import os
import sys
import struct
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import numpy as np

from data.tiles.qmesh import MARS_A, Martini, encode_mesh, padded_grid_normals


@dataclass(frozen=True)
class DemSource:
    """A DEM source; higher priority wins, subject to its maximum level."""

    path: str | Path
    priority: int
    max_level: int
    feather_m: float = 0.0

    def __post_init__(self):
        object.__setattr__(self, "path", str(self.path))
        if self.max_level < 0:
            raise ValueError("max_level must be non-negative")
        if self.feather_m < 0:
            raise ValueError("feather_m must be non-negative")


def tile_bounds(z: int, x: int, y: int) -> tuple[int, float, float, float, float]:
    """Return (level, west, east, south, north); y is TMS, increasing northward."""
    _validate_tile(z, x, y)
    span = 180.0 / (1 << z)
    west = -180.0 + x * span
    south = -90.0 + y * span
    return z, west, west + span, south, south + span


def tile_index(latitude: float, longitude: float, level: int) -> tuple[int, int, int]:
    """Map geographic coordinates to (level, x, y) in Cesium's geographic/TMS grid."""
    if not math.isfinite(latitude) or not math.isfinite(longitude):
        raise ValueError("latitude and longitude must be finite")
    if not 0 <= level <= 30:
        raise ValueError("level must be between 0 and 30")
    lat = min(90.0, max(-90.0, float(latitude)))
    lon = ((float(longitude) + 180.0) % 360.0) - 180.0
    width = 1 << (level + 1)
    height = 1 << level
    span = 180.0 / height
    x = min(width - 1, max(0, int(math.floor((lon + 180.0) / span))))
    y = min(height - 1, max(0, int(math.floor((lat + 90.0) / span))))
    return level, x, y


def _validate_tile(z: int, x: int, y: int) -> None:
    if z < 0 or z > 30 or not (0 <= x < (1 << (z + 1))) or not (0 <= y < (1 << z)):
        raise ValueError(f"invalid geographic tile coordinates {(z, x, y)}")


def _bounds_tuple(bounds) -> tuple[float, float, float, float]:
    if bounds is None:
        return -180.0, -90.0, 180.0, 90.0
    if isinstance(bounds, dict):
        if {"w", "s", "e", "n"} <= set(bounds):
            return float(bounds["w"]), float(bounds["s"]), float(bounds["e"]), float(bounds["n"])
        if {"west", "south", "east", "north"} <= set(bounds):
            return float(bounds["west"]), float(bounds["south"]), float(bounds["east"]), float(bounds["north"])
    if len(bounds) != 4:
        raise ValueError("bounds must be (west, south, east, north) or a matching mapping")
    w, s, e, n = map(float, bounds)
    if not (-180 <= w < e <= 180 and -90 <= s < n <= 90):
        raise ValueError("bounds must lie within [-180,180] x [-90,90] without crossing the seam")
    return w, s, e, n


def _tiles_for_bounds(level: int, bounds, ring: int = 0) -> tuple[list[tuple[int, int]], dict]:
    w, s, e, n = _bounds_tuple(bounds)
    nx, ny = 1 << (level + 1), 1 << level
    span = 180.0 / ny
    x0 = max(0, min(nx - 1, int(math.floor((w + 180) / span))))
    x1 = max(0, min(nx - 1, int(math.ceil((e + 180) / span) - 1)))
    y0 = max(0, min(ny - 1, int(math.floor((s + 90) / span))))
    y1 = max(0, min(ny - 1, int(math.ceil((n + 90) / span) - 1)))
    if ring > 0:
        x0 = max(0, x0 - ring)
        x1 = min(nx - 1, x1 + ring)
        y0 = max(0, y0 - ring)
        y1 = min(ny - 1, y1 + ring)
    return [(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)], {
        "startX": x0, "startY": y0, "endX": x1, "endY": y1}


def _mola_geometry(path: str):
    """Open MEGDR PDS tile labels and map source latitude bands."""
    from osgeo import gdal
    gdal.UseExceptions()
    root = Path(path)
    if root.is_file():
        root = root.parent
    ds = {}
    for prefix in ("megt88n", "megt44n", "megt00n", "megt44s"):
        for lon in ("000", "090", "180", "270"):
            ds[(prefix, lon)] = gdal.Open(str(root / f"{prefix}{lon}hb.lbl"), gdal.GA_ReadOnly)
            if ds[(prefix, lon)] is None:
                raise RuntimeError(f"could not open MOLA PDS label {root / f'{prefix}{lon}hb.lbl'}")
    return ds


def _mola_sample(datasets, lat, lon):
    """Bilinear MEGDR sampling; polar rows clamp to the nearest available ±88° data."""
    from osgeo import gdal
    lat, lon = np.broadcast_arrays(np.asarray(lat, dtype=np.float64), np.asarray(lon, dtype=np.float64))
    wrapped = ((lon + 180) % 360) - 180
    row = np.clip((88.0 - lat) * 128.0 - 0.5, 0, 44 * 128 * 4 - 1e-6)
    # MEGDR products are named by western longitude: 000 starts at 0°E, not 180°W.
    col = (wrapped % 360.0) * 128.0 - 0.5
    col %= 360 * 128
    r0, c0 = np.floor(row).astype(np.int64), np.floor(col).astype(np.int64)
    fr, fc = row - r0, col - c0

    max_row = 44 * 128 * 4 - 1

    def read_points(rows, cols):
        rows = np.clip(rows, 0, max_row)
        cols = cols % (360 * 128)
        out = np.full(rows.shape, np.nan, dtype=np.float32)
        sectors = ("megt88n", "megt44n", "megt00n", "megt44s")
        lon_names = ("000", "090", "180", "270")
        sector_id = rows // (44 * 128)
        sector_row = rows % (44 * 128)
        lon_id = cols // (90 * 128)
        local_col = cols % (90 * 128)
        for sr in np.unique(sector_id):
            for lc in np.unique(lon_id):
                mask = (sector_id == sr) & (lon_id == lc)
                selected = np.flatnonzero(mask)
                band = datasets[(sectors[int(sr)], lon_names[int(lc)])].GetRasterBand(1)
                rr, cc = sector_row[selected], local_col[selected]
                rlo, rhi = int(rr.min()), int(rr.max()) + 1
                clo, chi = int(cc.min()), int(cc.max()) + 1
                if (rhi - rlo) * (chi - clo) <= 2_000_000:
                    block = band.ReadAsArray(clo, rlo, chi - clo, rhi - rlo)
                    values = block[rr - rlo, cc - clo].astype(np.float32)
                    values[values == -32768] = np.nan
                    out[selected] = values
                else:
                    for source_row in np.unique(rr):
                        row_mask = rr == source_row
                        positions = selected[row_mask]
                        row_cols = local_col[positions]
                        c_lo, c_hi = int(row_cols.min()), int(row_cols.max()) + 1
                        line = band.ReadAsArray(c_lo, int(source_row), c_hi - c_lo, 1)[0]
                        values = line[row_cols - c_lo].astype(np.float32)
                        values[values == -32768] = np.nan
                        out[positions] = values
        return out

    r0f, c0f = r0.ravel(), c0.ravel()
    a = read_points(r0f, c0f)
    b = read_points(r0f, c0f + 1)
    c = read_points(r0f + 1, c0f)
    d = read_points(r0f + 1, c0f + 1)
    fy, fx = fr.ravel(), fc.ravel()
    vals = np.stack((a, b, c, d))
    weights = np.stack(((1 - fx) * (1 - fy), fx * (1 - fy), (1 - fx) * fy, fx * fy))
    valid = np.isfinite(vals)
    weights = np.where(valid, weights, 0)
    denom = weights.sum(0)
    out = np.where(denom > 0, (np.where(valid, vals, 0) * weights).sum(0) / np.maximum(denom, 1e-20), np.nan)
    return out.reshape(lat.shape).astype(np.float32)


def _feather_weight_dataset(ds, feather_m: float):
    from osgeo import gdal, osr
    from scipy.ndimage import distance_transform_edt
    gt = ds.GetGeoTransform()
    x_res = abs(gt[1])
    proj = ds.GetProjection()
    is_geom = False
    if proj:
        srs = osr.SpatialReference()
        srs.ImportFromWkt(proj)
        is_geom = srs.IsGeographic()
    px_m = x_res * 59274.0 if is_geom else x_res
    downsample = max(1, int(round(20.0 / px_m))) if px_m < 20.0 else 1
    w = max(1, ds.RasterXSize // downsample)
    h = max(1, ds.RasterYSize // downsample)
    band = ds.GetRasterBand(1)
    nodata = band.GetNoDataValue()
    arr = band.ReadAsArray(0, 0, ds.RasterXSize, ds.RasterYSize, buf_xsize=w, buf_ysize=h)
    valid = np.isfinite(arr) if nodata is None else (np.isfinite(arr) & (arr != nodata))
    px_size = px_m * downsample
    feather_px = max(1.0, feather_m / px_size)
    pad_valid = np.pad(valid, 1, mode="constant", constant_values=False)
    pad_dist = distance_transform_edt(pad_valid)[1:-1, 1:-1]
    dist = np.maximum(0.0, pad_dist - 0.5)
    wt = np.clip(dist / feather_px, 0.0, 1.0).astype(np.float32)
    mem_drv = gdal.GetDriverByName("MEM")
    out = mem_drv.Create("", w, h, 1, gdal.GDT_Float32)
    if proj:
        out.SetProjection(proj)
    new_gt = list(gt)
    new_gt[1] *= downsample
    new_gt[5] *= downsample
    out.SetGeoTransform(new_gt)
    out.GetRasterBand(1).WriteArray(wt)
    return out


def _feather_cache_path(cache_dir: Path | str | None, source: DemSource) -> Path | None:
    if source.feather_m <= 0 or not source.path or not Path(source.path).is_file():
        return None
    stem = Path(source.path).stem
    cdir = Path(cache_dir) if cache_dir else (Path(source.path).parent / ".cache")
    return cdir / f"feather_{stem}_{int(source.feather_m)}m.tif"


def _open_raster(source: DemSource, cache_dir: Path | str | None = None):
    from osgeo import gdal
    from osgeo import osr
    gdal.UseExceptions()
    src = gdal.Open(str(source.path), gdal.GA_ReadOnly)
    if src is None:
        raise RuntimeError(f"could not open DEM source {source.path}")
    srs = osr.SpatialReference()
    srs.ImportFromWkt(src.GetProjection())
    geog = srs.CloneGeogCS()
    geog.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    wt_ds = None
    if source.feather_m > 0:
        cpath = _feather_cache_path(cache_dir, source)
        if cpath and cpath.is_file():
            wt_ds = gdal.Open(str(cpath), gdal.GA_ReadOnly)
        if wt_ds is None:
            wt_ds = _feather_weight_dataset(src, source.feather_m)
            if cpath:
                try:
                    cpath.parent.mkdir(parents=True, exist_ok=True)
                    gdal.GetDriverByName("GTiff").CreateCopy(str(cpath), wt_ds)
                    wt_ds = gdal.Open(str(cpath), gdal.GA_ReadOnly)
                except Exception:
                    pass
    return src, geog.ExportToWkt(), wt_ds


def _sample_raster(ds, geog_wkt, lat, lon):
    from osgeo import gdal
    lat, lon = np.asarray(lat, dtype=np.float64), np.asarray(lon, dtype=np.float64)
    shape = lat.shape
    finite = np.isfinite(lat) & np.isfinite(lon) & (lat >= -90) & (lat <= 90)
    result = np.full(shape, np.nan, dtype=np.float32)
    if not finite.any():
        return result
    west, east = float(np.nanmin(lon[finite])), float(np.nanmax(lon[finite]))
    south, north = float(np.nanmin(lat[finite])), float(np.nanmax(lat[finite]))
    if west == east:
        west, east = west - 1e-7, east + 1e-7
    if south == north:
        south, north = max(-90, south - 1e-7), min(90, north + 1e-7)

    # Fast, exact path for regular 2D grids (N x N)
    if lat.ndim == 2 and lat.shape[0] == lat.shape[1] and lat.shape[0] > 1:
        N = lat.shape[0]
        dx = (east - west) / (N - 1)
        dy = (north - south) / (N - 1)
        bounds = [west - 0.5 * dx, south - 0.5 * dy, east + 0.5 * dx, north + 0.5 * dy]
        target = gdal.Warp("", ds, format="MEM", dstSRS=geog_wkt,
                           outputBounds=bounds, width=N, height=N,
                           resampleAlg="bilinear", dstNodata=np.nan, outputType=gdal.GDT_Float32)
        if target is not None:
            arr = target.GetRasterBand(1).ReadAsArray()
            return arr[::-1, :].astype(np.float32)

    target = gdal.Warp("", ds, format="MEM", dstSRS=geog_wkt,
                       outputBounds=[west, south, east, north],
                       width=max(2, int(math.ceil(math.sqrt(lat.size)))),
                       height=max(2, int(math.ceil(math.sqrt(lat.size)))),
                       resampleAlg="bilinear", dstNodata=np.nan, outputType=gdal.GDT_Float32)
    if target is None:
        return result
    arr = target.GetRasterBand(1).ReadAsArray()
    gt = target.GetGeoTransform()
    x = (lon - gt[0]) / gt[1] - 0.5
    y = (gt[3] - lat) / -gt[5] - 0.5
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    fx, fy = x - x0, y - y0
    h, w = arr.shape
    x0, y0 = np.clip(x0, 0, w - 1), np.clip(y0, 0, h - 1)
    x1, y1 = np.clip(x0 + 1, 0, w - 1), np.clip(y0 + 1, 0, h - 1)
    vals = np.stack((arr[y0, x0], arr[y0, x1], arr[y1, x0], arr[y1, x1]))
    weights = np.stack(((1 - fx) * (1 - fy), fx * (1 - fy), (1 - fx) * fy, fx * fy))
    valid = np.isfinite(vals)
    weights = np.where(valid, weights, 0)
    denom = weights.sum(0)
    result = np.where(denom > 0, (np.where(valid, vals, 0) * weights).sum(0) / np.maximum(denom, 1e-20), np.nan)
    return result.astype(np.float32)


_WORKER = {}


def _worker_init(sources, posts: int = 65, cache_dir: Path | str | None = None):
    from osgeo import gdal
    gdal.UseExceptions()
    gdal.SetCacheMax(256 * 1024 * 1024)
    opened = []
    for source in sources:
        if Path(source.path).is_dir() or str(source.path).lower().endswith(".lbl"):
            opened.append((source, "mola", _mola_geometry(source.path)))
        else:
            ds, geog_wkt, wt_ds = _open_raster(source, cache_dir=cache_dir)
            opened.append((source, "raster", (ds, geog_wkt, wt_ds)))
    _WORKER["sources"] = opened
    _WORKER["martini"] = Martini(posts)


def _sample_sources(level, lat, lon):
    out = np.full(np.broadcast(lat, lon).shape, np.nan, dtype=np.float32)
    for source, kind, state in sorted(_WORKER["sources"], key=lambda item: item[0].priority):
        if level > source.max_level:
            continue
        if kind == "mola":
            values = _mola_sample(state, lat, lon)
            valid = np.isfinite(values)
            out[valid] = values[valid]
        else:
            ds, geog_wkt, wt_ds = state
            values = _sample_raster(ds, geog_wkt, lat, lon)
            valid = np.isfinite(values)
            if wt_ds is not None:
                weights = _sample_raster(wt_ds, geog_wkt, lat, lon)
                weights = np.where(valid, np.clip(np.nan_to_num(weights), 0.0, 1.0), 0.0)
                has_bg = np.isfinite(out)
                blend_mask = (weights > 0) & has_bg
                out[blend_mask] = weights[blend_mask] * values[blend_mask] + (1.0 - weights[blend_mask]) * out[blend_mask]
                solo_mask = (weights > 0) & (~has_bg)
                out[solo_mask] = values[solo_mask]
            else:
                out[valid] = values[valid]
    return out


def _build_one(task):
    z, x, y, output, posts, err_factor = task
    try:
        _, west, east, south, north = tile_bounds(z, x, y)
        spacing = (east - west) / (posts - 1)
        lat_pad = np.linspace(south - spacing, north + spacing, posts + 2)
        lon_pad = np.linspace(west - spacing, east + spacing, posts + 2)
        lat_pad_g, lon_pad_g = np.meshgrid(np.clip(lat_pad, -90, 90), lon_pad, indexing="ij")
        h_pad = _sample_sources(z, lat_pad_g, lon_pad_g)
        h = h_pad[1:-1, 1:-1]
        if not np.isfinite(h).any():
            return z, x, y, 0, 0, "no source pixels"
        h = np.where(np.isfinite(h), h, np.nanmean(h)).astype(np.float32)
        lat_g = lat_pad_g[1:-1, 1:-1]
        lon_g = lon_pad_g[1:-1, 1:-1]
        normals = padded_grid_normals(h_pad, south, north, west, east, posts)
        mesh = _WORKER["martini"].mesh(_WORKER["martini"].errors(h), err_factor * _geometric_error(z))
        data = encode_mesh(lat_g, lon_g, h, mesh, normals)
        compressed = gzip.compress(data, compresslevel=6, mtime=0)
        target = Path(output) / str(z) / str(x) / f"{y}.terrain"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(compressed)
        return z, x, y, len(data), len(compressed), None
    except Exception as exc:
        return z, x, y, 0, 0, f"{type(exc).__name__}: {exc}"


def _existing_tile_sizes(path: Path) -> tuple[int, int] | None:
    """Return raw and stored sizes for a decodable tile, or None when it needs rebuilding."""
    try:
        stored = path.read_bytes()
        raw = gzip.decompress(stored) if stored[:2] == b"\x1f\x8b" else stored
        from data.tiles.qmesh import decode_mesh
        decode_mesh(raw)
    except (OSError, EOFError, gzip.BadGzipFile, ValueError, struct.error):
        return None
    if stored[:2] != b"\x1f\x8b":
        stored = gzip.compress(raw, compresslevel=6, mtime=0)
        path.write_bytes(stored)
    return len(raw), len(stored)


def _geometric_error(level: int, posts: int = 65) -> float:
    return MARS_A * 2 * math.pi * 0.25 / (posts * 2) / (1 << level)


def _levels(levels) -> list[int]:
    if isinstance(levels, int):
        return list(range(levels + 1))
    result = sorted(set(int(v) for v in levels))
    if not result or result[0] < 0 or result[-1] > 30:
        raise ValueError("levels must contain integers between 0 and 30")
    return result


def _layer_record(path: Path, level_count: int, *, name: str, description: str) -> dict:
    layer_path = path / "layer.json"
    old = json.loads(layer_path.read_text(encoding="utf-8")) if layer_path.exists() else {}
    available = old.get("available", [])
    target_levels = max(level_count, len(available), int(old.get("maxzoom", 0)) + 1)
    if len(available) < target_levels:
        available.extend([] for _ in range(target_levels - len(available)))
    max_zoom = target_levels - 1
    return {"tilejson": "2.1.0", "name": name, "version": "1.0.0", "format": "quantized-mesh-1.0",
            "scheme": "tms", "tiles": ["{z}/{x}/{y}.terrain"], "projection": "EPSG:4326",
            "bounds": [-180, -90, 180, 90], "minzoom": 0, "maxzoom": max_zoom,
            "extensions": ["octvertexnormals"], "available": available, "gzip": True,
            "description": description}


def raster_geographic_bounds(path: str | Path) -> tuple[float, float, float, float]:
    """Return the source perimeter bounds as west, south, east, north in Mars lon/lat."""
    from osgeo import gdal, osr
    ds = gdal.Open(str(path), gdal.GA_ReadOnly)
    if ds is None:
        raise RuntimeError(f"could not open DEM source {path}")
    src = osr.SpatialReference()
    src.ImportFromWkt(ds.GetProjection())
    dst = src.CloneGeogCS()
    src.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    dst.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    tx = osr.CoordinateTransformation(src, dst)
    gt = ds.GetGeoTransform()
    width, height = ds.RasterXSize, ds.RasterYSize
    points = []
    for i in range(33):
        f = i / 32
        for px, py in ((f * width, 0), (f * width, height), (0, f * height), (width, f * height)):
            points.append(tx.TransformPoint(gt[0] + px * gt[1] + py * gt[2], gt[3] + px * gt[4] + py * gt[5])[:2])
    lon = np.asarray([p[0] for p in points])
    lat = np.asarray([p[1] for p in points])
    centre = math.degrees(math.atan2(np.sin(np.radians(lon)).mean(), np.cos(np.radians(lon)).mean()))
    lon = centre + ((lon - centre + 180) % 360) - 180
    west, east = float(lon.min()), float(lon.max())
    if west < -180:
        west += 360
    if east > 180:
        east -= 360
    return west, float(lat.min()), east, float(lat.max())


def build_tileset(sources: list[DemSource], out_dir: str | Path, levels,
                  bounds=None, ring: int = 0, force: bool = False) -> dict:
    """Build quantized-mesh tiles; `levels` is an inclusive max level or explicit level iterable.

    The function writes gzip-compressed `.terrain` files and updates `layer.json` availability.
    Sources are sampled by worker processes, with higher-priority finite samples overriding lower.
    """
    if not sources:
        raise ValueError("at least one DEM source is required")
    from engine.config.settings import load_settings, value
    settings = load_settings()
    level_list = _levels(levels)
    output = Path(out_dir)
    output.mkdir(parents=True, exist_ok=True)
    cache_dir = output / ".cache"
    for src in sources:
        if src.feather_m > 0 and Path(src.path).is_file():
            _open_raster(src, cache_dir=cache_dir)
    configured_workers = min(int(value(settings, "terrain_tile_workers")), max(1, os.cpu_count() or 1))
    global_posts = int(value(settings, "terrain_global_posts"))
    regional_posts = int(value(settings, "terrain_regional_posts"))
    err_factor = float(value(settings, "terrain_simplification_factor"))
    time_limit = int(value(settings, "terrain_build_time_limit_s"))
    records = {}
    elapsed_all = time.perf_counter()
    avail = {}
    for level in level_list:
        tiles, range_record = _tiles_for_bounds(level, bounds, ring=ring)
        posts = global_posts if level <= 5 else regional_posts
        tasks = []
        sizes = []
        existing_sizes = {}
        level_dir = output / str(level)
        if level_dir.is_dir() and not force:
            for x_entry in os.scandir(level_dir):
                if x_entry.is_dir():
                    try:
                        x_val = int(x_entry.name)
                    except ValueError:
                        continue
                    for f_entry in os.scandir(x_entry.path):
                        if f_entry.name.endswith(".terrain"):
                            try:
                                y_val = int(f_entry.name[:-8])
                                sz = f_entry.stat().st_size
                                if sz > 0:
                                    existing_sizes[(x_val, y_val)] = sz
                            except (ValueError, OSError):
                                pass

        # Spot-check a random sample of ~200 existing tiles for decode validity and true raw size ratio
        mean_ratio = 1.5
        if existing_sizes and not force:
            import random
            keys = list(existing_sizes.keys())
            sample_count = min(200, len(keys))
            sample_keys = random.sample(keys, sample_count) if len(keys) > sample_count else keys
            sample_ratios = []
            for sx, sy in sample_keys:
                tile_p = output / str(level) / str(sx) / f"{sy}.terrain"
                tile_sizes = _existing_tile_sizes(tile_p)
                if tile_sizes is None:
                    existing_sizes.pop((sx, sy), None)
                else:
                    raw_sz, gz_sz = tile_sizes
                    existing_sizes[(sx, sy)] = (raw_sz, gz_sz)
                    if gz_sz > 0:
                        sample_ratios.append(raw_sz / gz_sz)
            if sample_ratios:
                mean_ratio = float(np.mean(sample_ratios))

        if not force:
            for x, y in tiles:
                sz_entry = existing_sizes.get((x, y))
                if sz_entry is not None:
                    if isinstance(sz_entry, tuple):
                        sizes.append(sz_entry)
                    else:
                        sizes.append((int(round(sz_entry * mean_ratio)), sz_entry))
                else:
                    tasks.append((level, x, y, str(output), posts, err_factor))
        else:
            for x, y in tiles:
                tasks.append((level, x, y, str(output), posts, err_factor))
        reused = len(sizes)
        t0 = time.perf_counter()
        errors = []
        retry_tasks = []
        main_file = getattr(sys.modules.get("__main__"), "__file__", None)
        use_serial = len(tasks) <= 1 or not main_file or str(main_file).startswith("<")
        workers = 1 if use_serial else min(configured_workers, len(tasks))
        if tasks:
            if use_serial:
                _worker_init(sources, posts, cache_dir=cache_dir)
                results = map(_build_one, tasks)
            else:
                pool = mp.get_context("spawn").Pool(workers, initializer=_worker_init, initargs=(sources, posts, str(cache_dir)))
                results = pool.imap_unordered(_build_one, tasks, chunksize=4)
            try:
                for result in results:
                    z, x, y, raw_size, gz_size, error = result
                    if error:
                        retry_tasks.append((level, x, y, str(output), posts, err_factor))
                    else:
                        sizes.append((raw_size, gz_size))
            finally:
                if tasks and not use_serial:
                    pool.close()
                    pool.join()
        retry_failures = []
        if retry_tasks:
            _worker_init(sources, posts, cache_dir=cache_dir)
            for retry in retry_tasks:
                z, x, y, raw_size, gz_size, error = _build_one(retry)
                if error:
                    retry_failures.append((x, y, error))
                else:
                    sizes.append((raw_size, gz_size))
        errors.extend(retry_failures)
        seconds = time.perf_counter() - t0
        count = len(tiles)
        records[level] = {"tiles": count, "built": len(sizes) - reused, "reused": reused,
                          "seconds": round(seconds, 2),
                          "raw_bytes": sum(s[0] for s in sizes), "gzip_bytes": sum(s[1] for s in sizes),
                          "mean_gzip_bytes": round(sum(s[1] for s in sizes) / len(sizes)) if sizes else None,
                          "retried": len(retry_tasks),
                          "errors": errors[:20]}
        if not errors:
            avail[level] = [range_record]
        else:
            # Only advertise the enclosing range when every tile was created.
            avail[level] = []
        layer = _layer_record(output, max(level_list) + 1, name="sol48-mars-terrain",
                              description="MOLA MEGDR 128 ppd with higher-priority regional DEM overrides; heights are areoid values above Cesium Ellipsoid.MARS (visual only).")
        for z, ranges in avail.items():
            if z < len(layer["available"]):
                for record in ranges:
                    if record not in layer["available"][z]:
                        layer["available"][z].append(record)
        (output / "layer.json").write_text(json.dumps(layer, indent=2), encoding="utf-8")
        print(f"level {level}: {len(sizes)}/{count} tiles in {seconds:.1f}s ({len(sizes)/max(seconds,1e-9):.2f} tiles/s)", flush=True)
        remaining = [z for z in level_list if z > level]
        if remaining and bounds is None and level >= 8 and len(sizes) > 0:
            # The requested global build has a hard three-hour ceiling from the task contract.
            est_remaining = sum(2 * (4 ** z) for z in remaining) / (len(sizes) / max(seconds, 1e-9))
            if (time.perf_counter() - elapsed_all) + est_remaining > time_limit and max(level_list) >= 9:
                records["stopped_at"] = level
                records["reason"] = f"measured rate predicts >3 h; stopped before requested level {remaining[0]}"
                break
    layer = _layer_record(output, max(level_list) + 1, name="sol48-mars-terrain",
                          description="MOLA MEGDR 128 ppd with higher-priority regional DEM overrides; heights are areoid values above Cesium Ellipsoid.MARS (visual only).")
    for z, ranges in avail.items():
        for record in ranges:
            if record not in layer["available"][z]:
                layer["available"][z].append(record)
    (output / "layer.json").write_text(json.dumps(layer, indent=2), encoding="utf-8")
    return {"levels": records, "elapsed_seconds": round(time.perf_counter() - elapsed_all, 1),
            "output": str(output), "workers": workers}


def write_viewer(out_dir: str | Path) -> Path:
    """Write a Cesium inspection page pointed at this folder's layer.json."""
    page = Path(out_dir) / "viewer.html"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text(_VIEWER_HTML, encoding="utf-8")
    return page


def build_default_terrain(root: str | Path = "D:/NASA - P11", force_regional: bool = False) -> dict:
    """Build MOLA planet levels and Jezero/Gale deep-dive sets under out/web/terrain."""
    root = Path(root)
    from engine.config.settings import load_settings, value
    settings = load_settings()
    planet_max = int(value(settings, "terrain_planet_max_level"))
    zone_max = int(value(settings, "terrain_zone_max_level"))
    raw = root / "raw-data"
    output = root / "out" / "web" / "terrain"
    mola = DemSource(raw / "mola_megdr_128", priority=0, max_level=planet_max)
    planet = build_tileset([mola], output, range(planet_max + 1))
    jezero_ctx = raw / "jezero_ctx" / "M20_JezeroCrater_CTXDEM_20m.tif"
    jezero_hirise = next((raw / "jezero_hirise_dtm").glob("*.tif"))
    blend = DemSource(raw / "mola_hrsc_blend" / "Mars_HRSC_MOLA_BlendDEM_Global_200mp_v2.tif", 1, zone_max)
    jezero_max = min(zone_max, 13)
    jezero_sources = [mola, blend, DemSource(jezero_ctx, 10, jezero_max, feather_m=1000.0), DemSource(jezero_hirise, 20, jezero_max)]
    jezero_bounds = raster_geographic_bounds(jezero_ctx)
    jezero = build_tileset(jezero_sources, output, range(planet_max + 1, jezero_max + 1), jezero_bounds, ring=1, force=force_regional)
    gale = build_gale_terrain(root, force=force_regional)
    viewer = write_viewer(output)
    return {"planet": planet, "jezero": jezero, "gale": gale,
            "jezero_bounds": jezero_bounds, "gale_bounds": gale["gale_bounds"], "viewer": str(viewer)}


def build_gale_terrain(root: str | Path = "D:/NASA - P11", force: bool = False) -> dict:
    """Build or resume the Gale regional levels, preserving other available ranges."""
    root = Path(root)
    from engine.config.settings import load_settings, value
    settings = load_settings()
    planet_max = int(value(settings, "terrain_planet_max_level"))
    zone_max = int(value(settings, "terrain_zone_max_level"))
    raw, output = root / "raw-data", root / "out" / "web" / "terrain"
    mola = DemSource(raw / "mola_megdr_128", 0, planet_max)
    blend = DemSource(raw / "mola_hrsc_blend" / "Mars_HRSC_MOLA_BlendDEM_Global_200mp_v2.tif", 1, zone_max)
    gale_dem = raw / "gale_dem" / "MSL_Gale_DEM_Mosaic_1m_v3.tif"
    sources = [mola, blend, DemSource(gale_dem, 20, zone_max, feather_m=1000.0)]
    bounds = raster_geographic_bounds(gale_dem)
    stats = build_tileset(sources, output, range(planet_max + 1, zone_max + 1), bounds, ring=1, force=force)
    viewer = write_viewer(output)
    return {"gale": stats, "gale_bounds": bounds, "viewer": str(viewer)}


_VIEWER_HTML = '''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>AEGIS Mars terrain</title>
<script>window.CESIUM_BASE_URL='https://cdn.jsdelivr.net/npm/cesium@1.146.0/Build/Cesium/';</script>
<script src="https://cdn.jsdelivr.net/npm/cesium@1.146.0/Build/Cesium/Cesium.js"></script>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/cesium@1.146.0/Build/Cesium/Widgets/widgets.css">
<style>html,body,#c{margin:0;width:100%;height:100%;overflow:hidden;background:#000}#hud{position:absolute;top:8px;left:8px;z-index:5;color:white;background:#000a;padding:8px;font:13px system-ui}</style></head>
<body><div id="c"></div><div id="hud">AEGIS Mars terrain · MOLA planet + regional DEMs<br><span id="status">Loading terrain…</span><br><button onclick="view(77.4508,18.4446,18000)">Perseverance</button> <button onclick="view(137.4417,-4.5896,18000)">Curiosity</button></div>
<script>
const C=Cesium,ell=C.Ellipsoid.MARS;C.Ellipsoid.default=ell;
const viewer=new C.Viewer('c',{globe:new C.Globe(ell),baseLayer:false,skyAtmosphere:false,animation:false,timeline:false,geocoder:false,homeButton:false,sceneModePicker:false,baseLayerPicker:false,navigationHelpButton:false,fullscreenButton:false,infoBox:false,selectionIndicator:false});
viewer.scene.globe.enableLighting=true;window.terrainCheck={viewer,errors:[]};
function view(lon,lat,height){viewer.camera.flyTo({destination:C.Cartesian3.fromDegrees(lon,lat,height,ell),duration:0});}
(async()=>{try{const p=await C.CesiumTerrainProvider.fromUrl('./',{ellipsoid:ell,requestVertexNormals:true});p.errorEvent.addEventListener(e=>terrainCheck.errors.push(String(e.message||e)));viewer.terrainProvider=p;viewer.scene.globe.tileLoadProgressEvent.addEventListener(n=>terrainCheck.pending=n);document.querySelector('#status').textContent='Ready · normals='+p.hasVertexNormals;}catch(e){terrainCheck.errors.push(String(e));document.querySelector('#status').textContent='Terrain failed: '+e;}view(77.4508,18.4446,18000)})();
</script></body></html>'''


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=os.environ.get("AEGIS_ROOT", "D:/NASA - P11"))
    parser.add_argument("--gale-only", action="store_true", help="build/resume the Gale set while preserving other levels")
    parser.add_argument("--force-regional", action="store_true", help="force rebuilding regional levels with feathering")
    args = parser.parse_args()
    if args.gale_only:
        result = build_gale_terrain(args.root, force=args.force_regional)
    else:
        result = build_default_terrain(args.root, force_regional=args.force_regional)
    print(json.dumps(result, indent=2))

