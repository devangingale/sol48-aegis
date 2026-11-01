"""RAD dose-by-place and Langlais crustal-field preparation."""
from __future__ import annotations

import argparse
import gzip
from pathlib import Path

import numpy as np
import pyshtools

from engine.config.settings import load_settings, paths, require, value
from data.prep.grid import GRID, centre_of, read_layer, write_layer, warp_to_grid, _gdal


def _settings() -> dict:
    s = load_settings()
    require(s, "dose_kappa", "dose_p0_pa", "dose_d0", "z_gale_m", "scale_height_m", "dose_p_valid",
            "langlais_lmax", "langlais_radius_m")
    return s


def surface_pressure_pa(elevation_m: np.ndarray | float, s: dict | None = None) -> np.ndarray:
    """Barometric pressure estimate anchored to Gale (Pa)."""
    settings = _settings() if s is None else s
    z = np.asarray(elevation_m, dtype=np.float64)
    return value(settings, "dose_p0_pa") * np.exp(-(z - value(settings, "z_gale_m")) / value(settings, "scale_height_m"))


def dose_at(elevation_m: np.ndarray | float, s: dict | float | None = None, kappa: float | None = None,
            p0: float | None = None, z0: float | None = None, H: float | None = None,
            p_valid: tuple[float, float] | None = None) -> tuple[np.ndarray | float, np.ndarray | bool]:
    """Estimate dose and envelope using the canonical prep implementation.

    ``s`` accepts settings for prep callers. The legacy scalar argument form is
    retained for the conditions builder: ``dose_at(z, d0, kappa, p0, z0, H, p_valid)``.
    """
    if isinstance(s, dict) or s is None:
        settings = _settings() if s is None else s
        d0 = value(settings, "dose_d0")
        kappa = value(settings, "dose_kappa")
        p0 = value(settings, "dose_p0_pa")
        z0 = value(settings, "z_gale_m")
        H = value(settings, "scale_height_m")
        p_valid = value(settings, "dose_p_valid")
    else:
        d0 = float(s)
        if None in (kappa, p0, z0, H, p_valid):
            raise TypeError("legacy dose_at call requires d0, kappa, p0, z0, H and p_valid")
    z = np.asarray(elevation_m, dtype=np.float64)
    pressure = p0 * np.exp(-(z - z0) / H)
    dose = d0 + kappa * (pressure - p0)
    low, high = p_valid
    outside = (pressure < low) | (pressure > high)
    if z.ndim == 0:
        return float(dose), bool(outside)
    return dose.astype(np.float32), outside


def _read_elevation(path: str | Path | None) -> np.ndarray:
    if path is None:
        return read_layer("elevation_m")
    gdal = _gdal()
    ds = gdal.Open(str(path), gdal.GA_ReadOnly)
    if ds is None:
        raise FileNotFoundError(f"Cannot read elevation raster: {path}")
    arr = ds.GetRasterBand(1).ReadAsArray().astype(np.float32)
    nodata = ds.GetRasterBand(1).GetNoDataValue()
    if nodata is not None:
        arr[arr == nodata] = np.nan
    ds = None
    if arr.shape != (GRID.rows, GRID.cols):
        raise ValueError(f"Elevation raster must have grid shape {(GRID.rows, GRID.cols)}, got {arr.shape}")
    return arr


def read_langlais_coefficients(path: str | Path, lmax: int = 134) -> np.ndarray:
    """Read Langlais Schmidt semi-normalized g/h coefficients into pyshtools layout."""
    coeff = np.zeros((2, lmax + 1, lmax + 1), dtype=np.float64)
    count = 0
    with gzip.open(path, "rt", encoding="ascii") as src:
        for _ in range(4):
            next(src, None)
        for lineno, line in enumerate(src, start=5):
            fields = line.split()
            if not fields:
                continue
            if len(fields) < 3:
                raise ValueError(f"Malformed Langlais coefficient line {lineno}")
            degree, order = int(fields[0]), int(fields[1])
            if not 0 <= order <= degree <= lmax:
                raise ValueError(f"Langlais degree/order outside 0..{lmax} at line {lineno}")
            coeff[0, degree, order] = float(fields[2])
            coeff[1, degree, order] = float(fields[3]) if len(fields) > 3 else 0.0
            count += 1
    if count != 9179:
        raise ValueError(f"Expected 9179 Langlais terms for degrees 1..{lmax}; found {count}")
    return coeff


def crustal_field_grid(coefficients: np.ndarray, lmax: int = 134,
                       radius_m: float = 3393500.0) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Expand surface magnetic intensity and warp it to the project screening grid."""
    expected = (2, lmax + 1, lmax + 1)
    if np.asarray(coefficients).shape != expected:
        raise ValueError(f"Expected coefficient array shape {expected}")
    mag = pyshtools.SHMagCoeffs.from_array(np.asarray(coefficients, dtype=np.float64), r0=radius_m,
                                           normalization="schmidt", csphase=1)
    dh = mag.expand(a=radius_m, lmax=lmax, extend=True)
    native = dh.total.data[:, :540].astype(np.float32)
    ddeg = 360.0 / 540.0
    gdal = _gdal()
    mem = gdal.GetDriverByName("MEM").Create("", 540, native.shape[0], 1, gdal.GDT_Float32)
    mem.SetGeoTransform((-ddeg / 2, ddeg, 0.0, 90.0 + ddeg / 2, 0.0, -ddeg))
    from osgeo import osr
    srs = osr.SpatialReference()
    srs.SetFromUserInput("IAU_2015:49900")
    srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    mem.SetProjection(srs.ExportToWkt())
    mem.GetRasterBand(1).WriteArray(native)
    halves = []
    options = {"format": "MEM", "width": GRID.cols // 2, "height": GRID.rows,
               "dstSRS": "IAU_2015:49900", "dstNodata": np.nan,
               "outputType": gdal.GDT_Float32, "resampleAlg": "average",
               "multithread": True, "warpOptions": ["SOURCE_EXTRA=8"]}
    for bounds in ((0, -60, 180, 60), (180, -60, 360, 60)):
        warped = gdal.Warp("", mem, outputBounds=bounds, **options)
        halves.append(warped.ReadAsArray())
        warped = None
    mem = None
    grid = np.concatenate(halves, axis=1).astype(np.float32)
    return grid, np.asarray(dh.total.lats()), np.asarray(dh.total.lons()[:540])


def run(elevation_path: str | Path | None = None) -> dict[str, Path]:
    """Write pressure, dose, envelope flag and crustal-field COGs."""
    s = _settings()
    elev = _read_elevation(elevation_path)
    pressure = surface_pressure_pa(elev, s).astype(np.float32)
    dose, outside = dose_at(elev, s)
    meta = {"source": "Mars surface pressure scaled from Gale; Guo et al. 2015",
            "pressure_formula": "P=P_Gale*exp(-(z-z_Gale)/H)", "unit": "Pa",
            "p_gale_pa": value(s, "dose_p0_pa"), "z_gale_m": value(s, "z_gale_m"),
            "scale_height_m": value(s, "scale_height_m")}
    result = {
        "surface_pressure_pa": write_layer(pressure, "surface_pressure_pa", meta),
        "dose_ugy_day": write_layer(dose, "dose_ugy_day", {
            "source": "RAD/Mars Science Laboratory dose rate; Guo et al. 2015 linear pressure model",
            "unit": "uGy/day", "formula": "D=D_Gale+kappa*(P-P_Gale)",
            "kappa_ugy_day_pa": value(s, "dose_kappa"), "gale_reference_ugy_day": value(s, "dose_d0"),
            "valid_pressure_pa": value(s, "dose_p_valid"), "outside_envelope_uncertainty_widened": True}),
        "dose_out_of_envelope": write_layer(outside.astype(np.uint8), "dose_out_of_envelope", {
            "unit": "flag_0_or_1", "valid_pressure_pa": value(s, "dose_p_valid"),
            "definition": "1 if estimated surface pressure is outside the Gale model envelope"}),
    }
    source = paths().raw / "langlais2019" / "Langlais2019.sh.gz"
    lmax, radius = int(value(s, "langlais_lmax")), float(value(s, "langlais_radius_m"))
    coefficients = read_langlais_coefficients(source, lmax)
    crustal, _, _ = crustal_field_grid(coefficients, lmax=lmax, radius_m=radius)
    result["crustal_b_nt"] = write_layer(crustal, "crustal_b_nt", {
        "source": "Langlais et al. 2019, MGS MAG + MAVEN spherical harmonics",
        "citation": "Langlais et al. 2019, DOI 10.1029/2018JE005854", "licence": "CC BY 4.0",
        "unit": "nT", "lmax": lmax, "radius_m": radius,
        "field": "total magnetic intensity at surface"})
    return result


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--elevation", type=Path, help="Optional grid-aligned elevation raster (default: layers/elevation_m.tif)")
    args = parser.parse_args(argv)
    for name, path in run(args.elevation).items():
        print(f"{name}: {path}")


if __name__ == "__main__":
    main()
