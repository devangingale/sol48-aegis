"""Annual direct-plus-diffuse solar insolation from Appelbaum & Flood (1990)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import numpy as np
import yaml

from engine.config.settings import load_settings, require, value
from data.prep.climate import _load_montabone, _montabone_files, _warp_native
from data.prep.grid import write_layer


def _settings() -> dict:
    s = load_settings()
    require(s, "ir_to_vis", "solar_constant_wm2", "surface_albedo", "obliquity_deg",
            "semi_major_axis_au", "eccentricity", "perihelion_ls_deg", "solar_hours", "solar_tau_bin")
    return s


@lru_cache(maxsize=1)
def _coefficients() -> np.ndarray:
    path = Path(__file__).parents[2] / "engine" / "config" / "appelbaum_flood_1990.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))["coefficients"]
    coefficients = np.asarray(raw, dtype=np.float64)
    if coefficients.shape != (2, 6, 6):
        raise ValueError(f"Appelbaum & Flood coefficients must be shaped (2, 6, 6), got {coefficients.shape}")
    return coefficients


def af_f(zenith_deg: np.ndarray | float, tau_vis: np.ndarray | float,
         albedo: float = 0.2) -> np.ndarray:
    """Eq. 18 normalized net flux f(z,tau,al), broadcasting over inputs."""
    if not 0.1 <= albedo <= 0.4:
        raise ValueError("Appelbaum & Flood fit requires albedo in [0.1, 0.4]")
    z, tau = np.broadcast_arrays(np.asarray(zenith_deg, dtype=np.float64) / 100.0,
                                 np.asarray(tau_vis, dtype=np.float64))
    if np.any((tau < 0.1) | (tau > 6.0)):
        raise ValueError("tau_vis must be clamped to the fit range [0.1, 6.0]")
    coeff = _coefficients()
    result = np.zeros_like(z)
    for k in range(2):
        by_tau = np.zeros_like(z)
        for i in range(5, -1, -1):
            by_z = np.zeros_like(z)
            for j in range(5, -1, -1):
                by_z = by_z * z + coeff[k, i, j]
            by_tau = by_tau * tau + by_z
        result += by_tau * (albedo ** k)
    return result * (1.0 - albedo)


def _geometry(lat_deg: np.ndarray, ls_deg: float, s: dict) -> tuple[np.ndarray, float]:
    ls = np.deg2rad(float(ls_deg))
    dec = np.arcsin(np.sin(np.deg2rad(value(s, "obliquity_deg"))) * np.sin(ls))
    a, eccentricity = value(s, "semi_major_axis_au"), value(s, "eccentricity")
    perihelion = np.deg2rad(value(s, "perihelion_ls_deg"))
    radius = a * (1.0 - eccentricity**2) / (1.0 + eccentricity * np.cos(ls - perihelion))
    gob = value(s, "solar_constant_wm2") / radius**2
    latr = np.deg2rad(np.asarray(lat_deg, dtype=np.float64))
    hours = int(value(s, "solar_hours"))
    hour_angle = np.deg2rad((np.arange(hours, dtype=np.float64) + 0.5) * (360 / hours) - 180)
    cosz = np.sin(latr)[None, ...] * np.sin(dec) + np.cos(latr)[None, ...] * np.cos(dec) * np.cos(hour_angle.reshape((-1,) + (1,) * latr.ndim))
    cosz = np.clip(cosz, 0.0, 1.0)
    zenith = np.rad2deg(np.arccos(np.maximum(cosz, 1e-12)))
    return cosz, gob


def daily_mean_insolation(lat_deg: np.ndarray | float, ls_deg: float,
                          tau_vis: np.ndarray | float, albedo: float | None = None) -> np.ndarray:
    """Daily mean horizontal global flux in W/m²; zero at night and zenith > 85°.

    Inputs broadcast over latitude and visible optical depth. Optical depth is clipped
    to the Table III validity interval, as specified in design rev 5.
    """
    s = _settings()
    al = value(s, "surface_albedo") if albedo is None else float(albedo)
    lat, tau = np.broadcast_arrays(np.asarray(lat_deg, dtype=np.float64),
                                   np.asarray(tau_vis, dtype=np.float64))
    if np.any(np.abs(lat) > 90):
        raise ValueError("latitude must be within [-90, 90] degrees")
    cosz, gob = _geometry(lat, ls_deg, s)
    zenith = np.rad2deg(np.arccos(np.maximum(cosz, 1e-12)))
    tau_hour = np.broadcast_to(np.clip(tau, 0.1, 6.0), cosz.shape)
    flux = gob * cosz * af_f(zenith, tau_hour, al) / (1.0 - al)
    flux[zenith > 85.0] = 0.0
    return np.mean(flux, axis=0)


def _daily_native(lat_deg: np.ndarray, ls_deg: float, tau_grid: np.ndarray, s: dict) -> np.ndarray:
    """Vectorized daily flux for all native longitudes at each native latitude."""
    al = value(s, "surface_albedo")
    latr = np.deg2rad(np.asarray(lat_deg, dtype=np.float64))
    tau = np.asarray(tau_grid, dtype=np.float64)
    ls = np.deg2rad(float(ls_deg))
    dec = np.arcsin(np.sin(np.deg2rad(value(s, "obliquity_deg"))) * np.sin(ls))
    a, e = value(s, "semi_major_axis_au"), value(s, "eccentricity")
    radius = a * (1 - e**2) / (1 + e * np.cos(ls - np.deg2rad(value(s, "perihelion_ls_deg"))))
    gob = value(s, "solar_constant_wm2") / radius**2
    hours = int(value(s, "solar_hours"))
    h = np.deg2rad((np.arange(hours, dtype=np.float64) + 0.5) * (360 / hours) - 180)
    cosz = np.sin(latr)[None, :] * np.sin(dec) + np.cos(latr)[None, :] * np.cos(dec) * np.cos(h[:, None])
    cosz = np.clip(cosz, 0.0, 1.0)
    z = np.rad2deg(np.arccos(np.maximum(cosz, 1e-12)))
    zb = z / 100.0
    coefficients = _coefficients()
    zpoly = []
    for i in range(6):
        by_z = np.zeros_like(zb)
        for j in range(5, -1, -1):
            by_z = by_z * zb + coefficients[0, i, j] + al * coefficients[1, i, j]
        zpoly.append(by_z)
    f = np.broadcast_to(zpoly[5][:, :, None], (hours, len(latr), tau.shape[1])).copy()
    for i in range(4, -1, -1):
        f = f * tau[None, :, :] + zpoly[i][:, :, None]
    f *= 1.0 - al
    flux = gob * cosz[:, :, None] * f / (1.0 - al)
    flux[z > 85, :] = 0.0
    return flux.mean(axis=0)


def _solar_native(tau_ir: np.ndarray, ls: np.ndarray, years: np.ndarray,
                  lat: np.ndarray, tau_bin: float | None = None) -> tuple[np.ndarray, dict]:
    s = _settings()
    tau_ir = np.asarray(tau_ir, dtype=np.float32)
    if tau_ir.ndim != 3 or tau_ir.shape[0] != len(ls) or len(ls) != len(years):
        raise ValueError("tau_ir must be (sol, latitude, longitude), with matching Ls and year arrays")
    if tau_ir.shape[1] != len(lat):
        raise ValueError("latitude coordinate does not match tau_ir grid")
    step = value(s, "solar_tau_bin") if tau_bin is None else float(tau_bin)
    vis = tau_ir.astype(np.float64) * value(s, "ir_to_vis")
    summed = np.zeros(tau_ir.shape[1:], dtype=np.float64)
    counts = np.zeros(tau_ir.shape[1:], dtype=np.uint32)
    for idx in range(tau_ir.shape[0]):
        valid = np.isfinite(vis[idx])
        if not valid.any():
            continue
        clipped = np.clip(vis[idx], 0.1, 6.0)
        if step > 0:
            clipped = np.round(clipped / step) * step
            clipped = np.clip(clipped, 0.1, 6.0)
        daily = _daily_native(lat, float(ls[idx]), clipped, s)
        summed[valid] += daily[valid]
        counts[valid] += 1
    annual = (summed / np.maximum(counts, 1)).astype(np.float32)
    annual[counts == 0] = np.nan
    return annual, {"included_sol_count": int(tau_ir.shape[0]), "tau_bin_vis": step,
                    "tau_quantization_max_abs_vis": step / 2 if step > 0 else 0.0,
                    "hourly_samples_per_sol": int(value(s, "solar_hours"))}


def run() -> Path:
    """Build the annual mean insolation_wm2 COG from retained Montabone sols."""
    s = _settings()
    lat, lon, total, tau610, extras = _load_montabone(_montabone_files())
    reliability, ls, years = extras
    # Preserve per-sol seasonal dust; apply the identical finite-reliability and MY24 mask.
    vis_tau = total.astype(np.float32) * value(s, "ir_to_vis")
    vis_tau[~np.isfinite(reliability)] = np.nan
    synthetic = (years == 24) & (ls <= 105.0)
    vis_tau[synthetic] = np.nan
    annual, approach = _solar_native(vis_tau / value(s, "ir_to_vis"), ls, years, lat)
    grid = _warp_native(annual, "insolation_wm2", lat, lon)
    return write_layer(grid, "insolation_wm2", {
        "source": "Derived from Montabone cdodtot, Appelbaum & Flood 1990 NASA TM-103623 Table III",
        "licence": "CC BY-SA 3.0 on the Montabone-derived layer",
        "source_key_numbers": [32, 33, 34, 35, 37], "dust_conversion_key_number": 36,
        "unit": "W/m2", "model": "24-hour mean direct + diffuse horizontal flux",
        "optical_depth_conversion": "tau_vis = 2.6 * cdodtot", "fit_tau_range_vis": [0.1, 6.0],
        "zenith_cutoff_deg": 85, "albedo": value(s, "surface_albedo"), "approach": approach,
        "my24_policy": "exclude MY24 Ls <= 105 synthetic MY25/MY26 composite",
        "observation_count_min": int(np.isfinite(vis_tau).sum(axis=0).min()),
        "annual_dust_mean_native_tau_ir": float(np.nanmean(vis_tau) / value(s, "ir_to_vis")),
    })


if __name__ == "__main__":
    print(run())
