"""Global 1/16 degree Martian screening grid and raster IO."""
from __future__ import annotations

import json
from pathlib import Path
from typing import NamedTuple

import numpy as np

from engine.config.settings import paths


class Grid(NamedTuple):
    rows: int = 1920
    cols: int = 5760
    res: float = 1 / 16
    lat_top: float = 60.0
    lon_left: float = 0.0


GRID = Grid()
GRID_TRANSFORM = (GRID.lon_left, GRID.res, 0.0, GRID.lat_top, 0.0, -GRID.res)
_NODATA = float("nan")


def _gdal():
    from osgeo import gdal

    gdal.UseExceptions()
    return gdal


def cell_of(lat: float, lon_east: float) -> tuple[int, int]:
    if not -60.0 <= lat < 60.0:
        raise ValueError(f"Latitude {lat} is outside the screening grid [-60, 60)")
    lon = lon_east % 360.0
    row = int(np.floor((GRID.lat_top - lat) / GRID.res))
    col = int(np.floor((lon - GRID.lon_left) / GRID.res))
    return row, min(col, GRID.cols - 1)


def centre_of(r: int, c: int) -> tuple[float, float]:
    if not (0 <= r < GRID.rows and 0 <= c < GRID.cols):
        raise IndexError((r, c))
    return GRID.lat_top - (r + 0.5) * GRID.res, GRID.lon_left + (c + 0.5) * GRID.res


def lat_of_rows() -> np.ndarray:
    return GRID.lat_top - (np.arange(GRID.rows, dtype=np.float64) + 0.5) * GRID.res


def lon_of_cols() -> np.ndarray:
    return GRID.lon_left + (np.arange(GRID.cols, dtype=np.float64) + 0.5) * GRID.res


def cell_area_km2() -> np.ndarray:
    # IAU 2015 Mars equatorial radius; this row-wise area uses spherical latitude bands.
    radius_km = 3396.19
    north = np.deg2rad(lat_of_rows() + GRID.res / 2)
    south = np.deg2rad(lat_of_rows() - GRID.res / 2)
    return radius_km**2 * np.deg2rad(GRID.res) * (np.sin(north) - np.sin(south))


def write_layer(arr: np.ndarray, name: str, meta: dict) -> Path:
    if arr.shape != (GRID.rows, GRID.cols):
        raise ValueError(f"Layer shape must be {(GRID.rows, GRID.cols)}, got {arr.shape}")
    gdal = _gdal()
    data = np.asarray(arr, dtype=np.float32)
    memory = gdal.GetDriverByName("MEM").Create("", GRID.cols, GRID.rows, 1, gdal.GDT_Float32)
    memory.SetGeoTransform(GRID_TRANSFORM)
    from osgeo import osr

    grid_srs = osr.SpatialReference()
    grid_srs.SetFromUserInput("IAU_2015:49900")
    memory.SetProjection(grid_srs.ExportToWkt())
    band = memory.GetRasterBand(1)
    band.SetNoDataValue(_NODATA)
    band.WriteArray(data)
    memory.SetMetadata({str(k): json.dumps(v, separators=(",", ":"), ensure_ascii=False) for k, v in meta.items()})
    target = paths().layers / f"{name}.tif"
    target.parent.mkdir(parents=True, exist_ok=True)
    output = gdal.Translate(str(target), memory, format="COG", creationOptions=["COMPRESS=DEFLATE", "BLOCKSIZE=512"])
    if output is None:
        raise RuntimeError(f"GDAL could not write {target}")
    output = None
    memory = None
    return target


def read_layer(name: str) -> np.ndarray:
    gdal = _gdal()
    src = paths().layers / f"{name}.tif"
    ds = gdal.Open(str(src), gdal.GA_ReadOnly)
    if ds is None:
        raise FileNotFoundError(src)
    arr = ds.GetRasterBand(1).ReadAsArray().astype(np.float32, copy=False)
    nodata = ds.GetRasterBand(1).GetNoDataValue()
    if nodata is not None:
        if np.isnan(nodata):
            arr[np.isnan(arr)] = np.nan
        else:
            arr[arr == nodata] = np.nan
    ds = None
    return arr


def _warp_part(src_ds, bounds: tuple[float, float, float, float], width: int, xoff: int = 0, xsize: int | None = None, shift: float = 0.0, resampling: str = "average", src_nodata: list[float] | None = None):
    gdal = _gdal()
    source = src_ds
    if xsize is not None:
        driver = gdal.GetDriverByName("MEM")
        band = src_ds.GetRasterBand(1)
        subset = band.ReadAsArray(xoff, 0, xsize, src_ds.RasterYSize)
        part = driver.Create("", xsize, src_ds.RasterYSize, 1, band.DataType)
        gt = list(src_ds.GetGeoTransform())
        gt[0] += gt[1] * xoff + shift
        part.SetGeoTransform(gt)
        part.SetProjection(src_ds.GetProjection())
        out_band = part.GetRasterBand(1)
        out_band.WriteArray(subset)
        nd = band.GetNoDataValue()
        if nd is not None:
            out_band.SetNoDataValue(nd)
        source = part
    nodata_arg = None if src_nodata is None else " ".join(str(v) for v in src_nodata)
    warped = gdal.Warp("", source, format="MEM", outputBounds=bounds, width=width, height=GRID.rows,
                       dstSRS="IAU_2015:49900", dstNodata=np.nan, outputType=gdal.GDT_Float32,
                       resampleAlg=resampling, srcNodata=nodata_arg)
    result = warped.ReadAsArray().astype(np.float32)
    warped = None
    if source is not src_ds:
        source = None
    return result


def warp_to_grid(src: str, resampling: str, src_nodata: list[float] | None = None) -> np.ndarray:
    gdal = _gdal()
    ds = gdal.Open(str(src), gdal.GA_ReadOnly)
    if ds is None:
        raise RuntimeError(f"GDAL cannot open {src}")
    gt = ds.GetGeoTransform()
    width = ds.RasterXSize
    left = gt[0]
    right = left + gt[1] * width
    from osgeo import osr

    source_srs = osr.SpatialReference()
    source_srs.ImportFromWkt(ds.GetProjection())
    projected_global = source_srs.IsProjected() and right - left > 6_000_000 and left < 0 < right
    geographic_global = not source_srs.IsProjected() and gt[1] > 0 and left <= -179 and right >= 179
    is_global_negative = gt[1] > 0 and (projected_global or geographic_global)
    if is_global_negative:
        split = int(round((-left) / gt[1]))
        world_shift = gt[1] * width if projected_global else 360.0
        result = np.full((GRID.rows, GRID.cols), np.nan, dtype=np.float32)
        # Native eastern longitudes [0, 180) occupy the first half.
        east_width = width - split
        result[:, :GRID.cols // 2] = _warp_part(ds, (0, -60, 180, 60), GRID.cols // 2,
                                                xoff=split, xsize=east_width, resampling=resampling,
                                                src_nodata=src_nodata)
        # For geographic sources shift longitude; projected sources are wrapped by placing
        # the -180..0 warp in the 180..360 half (PROJ normalises shifted projected longitudes).
        west_bounds = (-180, -60, 0, 60) if projected_global else (180, -60, 360, 60)
        west_shift = 0.0 if projected_global else world_shift
        result[:, GRID.cols // 2:] = _warp_part(ds, west_bounds, GRID.cols // 2,
                                                 xoff=0, xsize=split, shift=west_shift,
                                                 resampling=resampling, src_nodata=src_nodata)
    else:
        result = _warp_part(ds, (0, -60, 360, 60), GRID.cols, resampling=resampling, src_nodata=src_nodata)
    ds = None
    return result
