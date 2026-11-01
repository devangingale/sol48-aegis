"""Build global terrain screening layers from MOLA MEGDR and TES TI."""
from __future__ import annotations

import gc
import json
import time
import numpy as np

from data.prep.grid import GRID, lat_of_rows, warp_to_grid, write_layer
from engine.config.settings import load_settings, paths, require, value


_MOLA_PPD = 128
_MOLA_PIXEL_NS_M = 463.08
_BLOCK = 8
_STRIP_ROWS = 256
_TILE_COLS = 11520
_NATIVE_COLS = 46080
_NATIVE_ROWS = 15360
# Contiguous native rows over +60 to -60 degrees, using the 44/88 degree
# PDS tile bands. local0 is the first row within the named tile band.
_SEGMENTS = (
    (0, 2048, "megt88n", 3584),
    (2048, 7680, "megt44n", 0),
    (7680, 13312, "megt00n", 0),
    (13312, 15360, "megt44s", 0),
)
_LON_TILES = ("000", "090", "180", "270")


def _gdal():
    from osgeo import gdal

    gdal.UseExceptions()
    # Terrain's strip processing needs GDAL cache headroom; grid._gdal stays cache-neutral.
    gdal.SetCacheMax(256 * 1024 * 1024)
    return gdal


def slope_deg(dem: np.ndarray, px_m: np.ndarray | float, py_m: float | None = None) -> np.ndarray:
    """Central-difference slope magnitude in degrees; longitude wraps."""
    z = np.asarray(dem, dtype=np.float32)
    if z.ndim != 2:
        raise ValueError("dem must be a 2-D array")
    east = (np.roll(z, -1, axis=1) - np.roll(z, 1, axis=1)) * 0.5
    north = np.empty_like(z)
    north[1:-1] = (z[:-2] - z[2:]) * 0.5
    north[0] = z[0] - z[1]
    north[-1] = z[-2] - z[-1]
    east_west_size = np.asarray(px_m, dtype=np.float32)
    north_south_size = _MOLA_PIXEL_NS_M if py_m is None else float(py_m)
    if east_west_size.ndim == 0:
        east_west_size = float(east_west_size)
        north_south_size = east_west_size if py_m is None else float(py_m)
    elif east_west_size.ndim == 1:
        if east_west_size.size != z.shape[0]:
            raise ValueError("px_m row vector length must match dem rows")
        east_west_size = east_west_size[:, None]
    gx = east / east_west_size
    gy = north / north_south_size
    return np.degrees(np.arctan(np.hypot(gx, gy))).astype(np.float32)


def _blocks(a: np.ndarray, k: int) -> np.ndarray:
    h, w = a.shape
    if k <= 0 or h % k or w % k:
        raise ValueError(f"shape {a.shape} must be divisible by positive block size {k}")
    return a.reshape(h // k, k, w // k, k).transpose(0, 2, 1, 3)


def block_p90(a: np.ndarray, k: int = 8) -> np.ndarray:
    """90th percentile of finite values in each k-by-k block."""
    a = np.asarray(a, dtype=np.float32)
    blocks = _blocks(a, k)
    out = np.empty(blocks.shape[:2], dtype=np.float32)
    rows_per_chunk = 32
    for row in range(0, out.shape[0], rows_per_chunk):
        end = min(row + rows_per_chunk, out.shape[0])
        with np.errstate(invalid="ignore"):
            out[row:end] = np.nanpercentile(blocks[row:end], 90, axis=(2, 3))
    return out


def block_detrended_std(dem: np.ndarray, k: int = 8) -> np.ndarray:
    """Population std of per-block residuals after a least-squares plane fit."""
    dem = np.asarray(dem, dtype=np.float32)
    blocks = _blocks(dem, k)
    result = np.empty(blocks.shape[:2], dtype=np.float32)
    coord = np.arange(k, dtype=np.float64) - (k - 1) / 2
    xx, yy = np.meshgrid(coord, coord)
    sxx, syy = float(np.sum(coord * coord) * k), float(np.sum(coord * coord) * k)
    rows_per_chunk = 32
    for row in range(0, result.shape[0], rows_per_chunk):
        end = min(row + rows_per_chunk, result.shape[0])
        b = blocks[row:end].astype(np.float64, copy=False)
        valid = np.isfinite(b)
        n = valid.sum(axis=(2, 3))
        z = np.where(valid, b, 0.0)
        sz = z.sum(axis=(2, 3))
        szz = np.square(z).sum(axis=(2, 3))
        sxz = (z * coord[None, None, None, :]).sum(axis=(2, 3))
        syz = (z * coord[None, None, :, None]).sum(axis=(2, 3))
        rss = szz - sz * sz / np.maximum(n, 1) - sxz * sxz / sxx - syz * syz / syy
        local = np.sqrt(np.maximum(rss / np.maximum(n, 1), 0.0))
        local[n < 3] = np.nan
        # Missing values break coordinate orthogonality; fit only those partial blocks.
        partial = (~valid.all(axis=(2, 3))) & (n >= 3)
        for iy, ix in zip(*np.where(partial)):
            mask = valid[iy, ix]
            design = np.column_stack((np.ones(mask.sum()), xx[mask], yy[mask]))
            coefficients, *_ = np.linalg.lstsq(design, b[iy, ix][mask], rcond=None)
            local[iy, ix] = np.std(b[iy, ix][mask] - design @ coefficients)
        result[row:end] = local.astype(np.float32)
    return result


def thermal_inertia_layers(ti_tiu: np.ndarray, optimum_tiu: float | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Mask unmapped TES pixels and compute log-distance from optimum TIU."""
    if optimum_tiu is None:
        s = load_settings()
        require(s, "ti_optimum_tiu")
        optimum = float(value(s, "ti_optimum_tiu"))
    else:
        optimum = float(optimum_tiu)
    if optimum <= 0:
        raise ValueError("optimum_tiu must be positive")
    ti = np.asarray(ti_tiu, dtype=np.float32).copy()
    ti[(ti <= 0) | (ti == -32768) | ~np.isfinite(ti)] = np.nan
    with np.errstate(divide="ignore", invalid="ignore"):
        ti_dev = np.abs(np.log(ti / optimum)).astype(np.float32)
    return ti, ti_dev


def _tile_datasets() -> dict[tuple[str, str], object]:
    gdal = _gdal()
    root = paths().raw / "mola_megdr_128"
    datasets = {}
    for prefix in ("megt88n", "megt44n", "megt00n", "megt44s"):
        for longitude in _LON_TILES:
            label = root / f"{prefix}{longitude}hb.lbl"
            ds = gdal.Open(str(label), gdal.GA_ReadOnly)
            if ds is None:
                raise RuntimeError(f"PDS driver could not open {label}")
            datasets[(prefix, longitude)] = ds
    return datasets


def _read_native(datasets: dict[tuple[str, str], object], start: int, end: int) -> np.ndarray:
    """Read native MOLA rows over the screening latitude band, including halos."""
    result = np.empty((end - start, _NATIVE_COLS), dtype=np.float32)
    cursor = start
    for global0, global1, prefix, local0 in _SEGMENTS:
        row0, row1 = max(cursor, global0), min(end, global1)
        if row0 >= row1:
            continue
        for tile_i, longitude in enumerate(_LON_TILES):
            band = datasets[(prefix, longitude)].GetRasterBand(1)
            raw = band.ReadAsArray(0, local0 + row0 - global0, _TILE_COLS, row1 - row0)
            arr = raw.astype(np.float32)
            arr[raw == -32768] = np.nan
            result[row0 - start:row1 - start, tile_i * _TILE_COLS:(tile_i + 1) * _TILE_COLS] = arr
        cursor = row1
    if start < 0:
        for tile_i, longitude in enumerate(_LON_TILES):
            raw = datasets[("megt88n", longitude)].GetRasterBand(1).ReadAsArray(0, 3583, _TILE_COLS, 1)
            result[0, tile_i * _TILE_COLS:(tile_i + 1) * _TILE_COLS] = raw[0].astype(np.float32)
    if end > _NATIVE_ROWS:
        for tile_i, longitude in enumerate(_LON_TILES):
            raw = datasets[("megt44s", longitude)].GetRasterBand(1).ReadAsArray(0, 2048, _TILE_COLS, 1)
            result[-1, tile_i * _TILE_COLS:(tile_i + 1) * _TILE_COLS] = raw[0].astype(np.float32)
    result[result == -32768] = np.nan
    return result


def _peak_working_set_mb() -> float | None:
    try:
        import psutil
    except ImportError:
        return None
    info = psutil.Process().memory_info()
    return getattr(info, "peak_wset", info.rss) / (1024**2)


def _block_mean(a: np.ndarray, k: int = 8) -> np.ndarray:
    blocks = _blocks(np.asarray(a, dtype=np.float32), k)
    valid = np.isfinite(blocks)
    total = np.where(valid, blocks, 0.0).sum(axis=(2, 3), dtype=np.float64)
    count = valid.sum(axis=(2, 3))
    result = (total / np.maximum(count, 1)).astype(np.float32)
    result[count == 0] = np.nan
    return result


def process_mola() -> tuple[np.ndarray, np.ndarray, np.ndarray, dict]:
    """Compute and write MOLA elevation, p90 slope and detrended roughness."""
    started = time.perf_counter()
    datasets = _tile_datasets()
    elevation = np.full((GRID.rows, GRID.cols), np.nan, dtype=np.float32)
    slope = np.full_like(elevation, np.nan)
    roughness = np.full_like(elevation, np.nan)
    strips = []
    for row0 in range(0, GRID.rows, _STRIP_ROWS):
        row1 = min(row0 + _STRIP_ROWS, GRID.rows)
        strip_started = time.perf_counter()
        native0, native1 = row0 * _BLOCK, row1 * _BLOCK
        dem = _read_native(datasets, native0 - 1, native1 + 1)
        native_lat = 60.0 - (np.arange(native0 - 1, native1 + 1, dtype=np.float64) + 0.5) / _MOLA_PPD
        pixel_east_west = _MOLA_PIXEL_NS_M * np.cos(np.radians(native_lat))
        slope_native = slope_deg(dem, pixel_east_west)[1:-1]
        core = dem[1:-1]
        elevation[row0:row1] = _block_mean(core)
        slope[row0:row1] = block_p90(slope_native, _BLOCK)
        roughness[row0:row1] = block_detrended_std(core, _BLOCK)
        strip_stat = {"rows": [row0, row1], "seconds": time.perf_counter() - strip_started,
                      "peak_working_set_mb": _peak_working_set_mb()}
        strips.append(strip_stat)
        print(f"MOLA strip {row0}:{row1} {strip_stat['seconds']:.2f}s peak={strip_stat['peak_working_set_mb']} MiB", flush=True)
        del dem, slope_native, core
        gc.collect()
    datasets.clear()
    meta = {
        "source": "MOLA MEGDR L3 128 ppd (MGS), PDS MGS-M-MOLA-5-MEGDR-L3-V1.0",
        "vertical_datum": "areoid (GMM3 degree/order 50)",
        "native_resolution_ppd": _MOLA_PPD,
        "native_pixel_ns_m": _MOLA_PIXEL_NS_M,
        "aggregation": "8x8 native pixels to 1/16 degree; slope p90; detrended population std",
    }
    for name, data in (("elevation_m", elevation), ("slope_p90_deg", slope), ("roughness_m", roughness)):
        write_layer(data, name, meta)
    timing = {"strips": strips, "elapsed_seconds": time.perf_counter() - started,
              "peak_working_set_mb": _peak_working_set_mb()}
    return elevation, slope, roughness, timing


def process_tes() -> tuple[np.ndarray, np.ndarray, dict]:
    """Warp TES 2007 nighttime TI to the screening grid and write TI layers."""
    s = load_settings()
    require(s, "ti_optimum_tiu")
    label = paths().raw / "tes_ti_2007" / "mgst_9001" / "mgst_9001" / "data" / "global_ti_night_2007.lbl"
    ti = warp_to_grid(str(label), "average", src_nodata=[0, -32768])
    ti, ti_dev = thermal_inertia_layers(ti, float(value(s, "ti_optimum_tiu")))
    meta = {
        "source": "TES nighttime thermal inertia (MGS), processed by Putzig & Mellon 2007; PDS MGS-M-TES-5-TIMAP-V1.0",
        "source_variable": "global_ti_night_2007",
        "nodata_values": [0, -32768],
        "ti_dev_definition": "abs(ln(ti_tiu) - ln(ti_optimum_tiu))",
        "ti_optimum_tiu": float(value(s, "ti_optimum_tiu")),
    }
    write_layer(ti, "ti_tiu", meta)
    write_layer(ti_dev, "ti_dev", meta)
    return ti, ti_dev, meta


def main() -> None:
    started = time.perf_counter()
    s = load_settings()
    require(s, "lat_max_deg", "slope_p90_max_deg", "roughness_max_m")
    lat_max = float(value(s, "lat_max_deg"))
    slope_max = float(value(s, "slope_p90_max_deg"))
    roughness_max = float(value(s, "roughness_max_m"))
    _, slope, roughness, mola_timing = process_mola()
    _, _, _ = process_tes()
    lat = lat_of_rows()[:, None]
    valid_band = np.abs(lat) <= lat_max
    cells = np.broadcast_to(valid_band, slope.shape)
    slope_valid = cells & np.isfinite(slope)
    roughness_valid = cells & np.isfinite(roughness)
    slope_share = float(np.count_nonzero(slope_valid & (slope > slope_max)) / np.count_nonzero(slope_valid))
    rough_share = float(np.count_nonzero(roughness_valid & (roughness > roughness_max)) / np.count_nonzero(roughness_valid))
    summary = {
        "mola": mola_timing,
        "total_elapsed_seconds": time.perf_counter() - started,
        "peak_working_set_mb": _peak_working_set_mb(),
        "screening_thresholds": {
            "lat_max_deg": lat_max,
            "slope_p90_max_deg": slope_max,
            "roughness_max_m": roughness_max,
        },
        "within_lat_band": {
            "slope_exceedance_share": slope_share,
            "roughness_exceedance_share": rough_share,
        },
        "layers_dir": str(paths().layers),
    }
    print("TERRAIN SUMMARY " + json.dumps(summary), flush=True)


if __name__ == "__main__":
    main()
