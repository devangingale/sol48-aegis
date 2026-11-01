"""Montabone dust climatology preparation for the global screening grid."""
from __future__ import annotations

import tarfile
from pathlib import Path

import numpy as np
import xarray as xr

from engine.config.settings import load_settings, paths, require, value
from data.prep.grid import GRID, GRID_TRANSFORM, _gdal, write_layer, warp_to_grid


def _settings() -> dict:
    s = load_settings()
    require(s, "storm_tau_ir")
    return s


def thermal_inertia_deviation(values: np.ndarray, optimum: float = 300.0) -> np.ndarray:
    """Absolute log distance from the trafficability proxy optimum; PDS codes become NaN."""
    if optimum <= 0:
        raise ValueError("optimum must be positive")
    out = np.asarray(values, dtype=np.float64).copy()
    out[(out == 0) | (out == -32768)] = np.nan
    valid = np.isfinite(out) & (out > 0)
    result = np.full(out.shape, np.nan, dtype=np.float32)
    result[valid] = np.abs(np.log(out[valid]) - np.log(float(optimum)))
    return result


def storm_fraction(values: np.ndarray, threshold: float = 0.5, axis: int = 0) -> np.ndarray:
    """Fraction of finite sols strictly above threshold, with missing sols omitted."""
    data = np.asarray(values)
    valid = np.isfinite(data)
    n = valid.sum(axis=axis)
    count = (valid & (data > threshold)).sum(axis=axis)
    result = np.full(np.shape(n), np.nan, dtype=np.float32)
    np.divide(count, n, out=result, where=n > 0)
    return result


def dust_statistics(cdodtot: np.ndarray, cdodrel: np.ndarray, ls_deg: np.ndarray,
                    years: np.ndarray, threshold: float = 0.5,
                    cdod610: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Return total-opacity mean/p95 and storm frequency from cdod610.

    MY24 Ls <= 105 is the synthetic MY25/MY26 composite and is excluded.
    ``cdodrel`` finite values define valid observations as in the source processing.
    """
    total = np.asarray(cdodtot, dtype=np.float32).copy()
    reliability = np.asarray(cdodrel)
    ls = np.asarray(ls_deg)
    my = np.asarray(years)
    if total.shape != reliability.shape or total.ndim != 3:
        raise ValueError("cdodtot and cdodrel must have identical (sol, latitude, longitude) shapes")
    if total.shape[0] != ls.size or ls.size != my.size:
        raise ValueError("Ls and year arrays must have one value per sol")
    storm = total if cdod610 is None else np.asarray(cdod610, dtype=np.float32).copy()
    if storm.shape != total.shape:
        raise ValueError("cdod610 must match cdodtot shape")
    mask_valid = np.isfinite(reliability)
    total[~mask_valid] = np.nan
    storm[~mask_valid] = np.nan
    synthetic = (my == 24) & (ls <= 105.0)
    total[synthetic] = np.nan
    storm[synthetic] = np.nan
    count = np.isfinite(total).sum(axis=0, dtype=np.uint16)
    mean = np.nanmean(total, axis=0).astype(np.float32)
    with np.errstate(invalid="ignore"):
        p95 = np.nanpercentile(total, 95, axis=0, method="linear").astype(np.float32)
    storms = storm_fraction(storm, threshold, axis=0)
    empty = count == 0
    mean[empty] = p95[empty] = storms[empty] = np.nan
    return mean, p95, storms, count


def _montabone_files() -> list[Path]:
    source = paths().raw / "montabone_dust" / "krigedcdod_v2.tar.gz"
    target_dir = paths().out / "tmp" / "montabone"
    target_dir.mkdir(parents=True, exist_ok=True)
    existing = sorted(target_dir.glob("dustscenario_MY*.nc"))
    if existing:
        return existing
    if not source.is_file():
        raise FileNotFoundError(source)
    out = []
    with tarfile.open(source, "r:gz") as archive:
        members = archive.getmembers()
        for member in members:
            if not member.isfile() or Path(member.name).name != member.name or not member.name.endswith(".nc"):
                raise ValueError(f"Unexpected member in Montabone archive: {member.name}")
        for member in members:
            stream = archive.extractfile(member)
            if stream is None:
                raise OSError(f"Could not read archive member {member.name}")
            target = target_dir / member.name
            with target.open("wb") as dst:
                while block := stream.read(1024 * 1024):
                    dst.write(block)
            out.append(target)
    return sorted(out)


def _load_montabone(files: list[Path]) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    totals, opacities, reliabilities, lses, years = [], [], [], [], []
    lat = lon = None
    for fn in files:
        year = int(fn.stem.split("_MY")[-1][:2])
        with xr.open_dataset(fn) as ds:
            if lat is None:
                lat = np.asarray(ds.latitude.values, dtype=np.float32)
                lon = np.asarray(ds.longitude.values, dtype=np.float32)
            total = np.asarray(ds["cdodtot"].values, dtype=np.float32)
            rel = np.asarray(ds["cdodrel"].values, dtype=np.float32)
            opacity = np.asarray(ds["cdod610"].values, dtype=np.float32)
            ls = np.asarray(ds["Ls"].values, dtype=np.float32)
        if total.ndim != 3 or total.shape != rel.shape or total.shape != opacity.shape:
            raise ValueError(f"Unexpected Montabone array dimensions in {fn}: {total.shape}, {rel.shape}, {opacity.shape}")
        totals.append(total)
        opacities.append(opacity)
        reliabilities.append(rel)
        lses.append(ls)
        years.append(np.full(ls.size, year, dtype=np.uint8))
    if not totals or lat is None or lon is None:
        raise ValueError("No Montabone MY24–MY36 netCDF files found")
    return lat, lon, np.concatenate(totals), np.concatenate(opacities), (
        np.concatenate(reliabilities), np.concatenate(lses), np.concatenate(years))


def _warp_native(native: np.ndarray, name: str, lat: np.ndarray, lon: np.ndarray, *, resampling: str = "bilinear") -> np.ndarray:
    if native.shape != (len(lat), len(lon)):
        raise ValueError(f"Expected native data shape {(len(lat), len(lon))}, got {native.shape}")
    gdal = _gdal()
    mem = gdal.GetDriverByName("MEM").Create("", len(lon), len(lat), 1, gdal.GDT_Float32)
    mem.SetGeoTransform((-181.5, 3.0, 0.0, 90.0, 0.0, -3.0))
    from osgeo import osr
    srs = osr.SpatialReference()
    srs.SetFromUserInput("IAU_2015:49900")
    srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    mem.SetProjection(srs.ExportToWkt())
    band = mem.GetRasterBand(1)
    band.SetNoDataValue(float("nan"))
    band.WriteArray(np.asarray(native, dtype=np.float32))
    halves = []
    options = {"format": "MEM", "width": GRID.cols // 2, "height": GRID.rows,
               "dstSRS": "IAU_2015:49900", "dstNodata": np.nan,
               "outputType": gdal.GDT_Float32, "resampleAlg": resampling,
               "multithread": True, "warpOptions": ["SOURCE_EXTRA=8"],
               "srcNodata": float("nan")}
    for bounds in ((0, -60, 180, 60), (180, -60, 360, 60)):
        warped = gdal.Warp("", mem, outputBounds=bounds, **options)
        halves.append(warped.ReadAsArray())
        warped = None
    mem = None
    return np.concatenate(halves, axis=1).astype(np.float32)


def run() -> dict[str, Path]:
    """Build dust_mean, dust_p95 and storm_frac COGs from the real climatology."""
    s = _settings()
    files = _montabone_files()
    lat, lon, total, storm_opacity, extras = _load_montabone(files)
    reliability, ls, years = extras
    mean, p95, storms, count = dust_statistics(total, reliability, ls, years,
                                                threshold=value(s, "storm_tau_ir"), cdod610=storm_opacity)
    meta = {"source": "Montabone et al. 2015, MY24-MY36", "licence": "CC BY-SA 3.0",
            "my24_policy": "exclude MY24 Ls <= 105 synthetic MY25/MY26 composite",
            "aggregation": "per finite sol; cdodrel finite mask", "source_grid": "3 degree native"}
    layers = {}
    for name, arr, unit, note in (
        ("dust_mean", mean, "tau_IR", "cdodtot temporal mean"),
        ("dust_p95", p95, "tau_IR", "cdodtot temporal p95; evidence only"),
        ("storm_frac", storms, "fraction", "share of sols with cdod610 > 0.5"),
    ):
        warped = _warp_native(arr, name, lat, lon)
        layers[name] = write_layer(warped, name, {**meta, "unit": unit, "definition": note,
                                                  "valid_observation_count_min": int(count.min()),
                                                  "valid_observation_count_max": int(count.max())})
    return layers


if __name__ == "__main__":
    for name, path in run().items():
        print(f"{name}: {path}")
