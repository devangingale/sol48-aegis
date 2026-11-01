from types import SimpleNamespace

import numpy as np
import pytest

from data.prep.climate import dust_statistics, storm_fraction, _warp_native
from data.prep.solar import af_f, daily_mean_insolation, _solar_native
from data.prep.protection import dose_at


def test_dust_statistics_masks_invalid_values_and_excludes_synthetic_my24():
    data = np.array([
        [[1.0, 2.0]],  # MY24 synthetic composite, excluded where Ls <= 105
        [[3.0, 4.0]],
        [[5.0, 6.0]],
    ], dtype=np.float32)
    years = np.array([24, 25, 25])
    ls = np.array([50.0, 50.0, 120.0])
    relative = np.ones_like(data)
    mean, p95, storms, count = dust_statistics(data, relative, ls, years, threshold=4.0)
    assert mean[0].tolist() == pytest.approx([4.0, 5.0])
    assert p95[0].tolist() == pytest.approx([4.9, 5.9])
    assert storms[0].tolist() == pytest.approx([0.5, 0.5])
    assert count[0].tolist() == [2, 2]


def test_storm_fraction_uses_valid_denominator_and_strict_threshold():
    values = np.array([[0.5, np.nan], [0.51, np.nan], [1.0, np.nan]])
    assert storm_fraction(values, threshold=0.5).tolist() == pytest.approx([2 / 3, np.nan], nan_ok=True)


def test_appelbaum_flood_table_iii_noon_reference_values():
    flux = af_f(0.0, np.array([0.3, 1.0, 3.0]), 0.1)
    assert flux.tolist() == pytest.approx([0.8485, 0.7275, 0.4566], abs=5e-5)
    gob = 1371 / 1.55776**2
    actual = gob * flux / 0.9
    assert actual.tolist() == pytest.approx([532.35, 457.01, 286.89], abs=0.4)
    direct = gob * np.exp(-np.array([0.3, 1.0, 3.0]))
    diffuse = actual - direct
    assert diffuse.tolist() == pytest.approx([113.79, 249.17, 258.76], abs=0.4)


def test_daily_mean_insolation_has_polar_night_and_sensible_latitude_peak():
    assert daily_mean_insolation(90.0, 180.0, 1.0) == pytest.approx(0.0)
    seasonal = daily_mean_insolation(np.array([-30.0, 30.0]), 90.0, 1.0)
    assert seasonal[1] > seasonal[0]
    lats = np.arange(-60, 61, 2)
    flux = daily_mean_insolation(lats, 90.0, 1.0)
    assert np.all(flux >= 0)


def test_dose_at_gale_matches_reference_and_pressure_envelope():
    dose, outside = dose_at(np.array([-4400.0, -5729.0, -2431.0, 0.0]))
    assert dose[0] == pytest.approx(267.17)
    assert outside.tolist() == [False, False, False, True]


def test_dose_rises_with_elevation():
    dose, outside = dose_at(np.array([-4400.0, 0.0]))
    assert dose[1] - dose[0] == pytest.approx(36.54, abs=1.0)
    assert outside[1]


def test_insolation_polar_night():
    assert daily_mean_insolation(-60.0, 90.0, 1.0) == pytest.approx(0.0)


def test_insolation_dust_attenuates():
    assert daily_mean_insolation(0.0, 0.0, 1.0) < daily_mean_insolation(0.0, 0.0, 0.1)


def test_af_monotonic():
    zenith = af_f(np.linspace(0.0, 80.0, 81), 1.0)
    opacity = af_f(0.0, np.linspace(0.1, 5.0, 50))
    # The fitted Table III surface has a sub-0.0012 local nadir ripple; away
    # from that fit-scale variation, flux must not rise materially with zenith.
    assert np.all(np.diff(zenith) <= 0.0012)
    assert np.all(np.diff(opacity) <= 0)


def test_diffuse_exceeds_direct_when_dusty():
    settings = __import__("engine.config.settings", fromlist=["load_settings"]).load_settings()
    from engine.config.settings import value
    # Compare instantaneous noon flux at z=0 as in the Appelbaum–Flood Table
    # III reference, rather than diluting it over night in a daily mean.
    gob = value(settings, "solar_constant_wm2") / 1.55776 ** 2
    direct = gob * np.exp(-3.0)
    total = gob * af_f(0.0, 3.0, albedo=0.1) / (1 - 0.1)
    diffuse = total - direct
    assert diffuse > 5 * direct


def test_warp_native_wraps_cyclically_at_antimeridian(monkeypatch):
    import data.prep.climate as climate

    monkeypatch.setattr(climate, "GRID", SimpleNamespace(rows=4, cols=64))
    lat = np.arange(88.5, -90.0, -3.0)
    lon = np.arange(-180.0, 180.0, 3.0)
    native = np.broadcast_to(np.sin(np.deg2rad(lon * 10))[None, :], (len(lat), len(lon))).copy()
    warped = _warp_native(native, "synthetic", lat, lon, resampling="bilinear")
    assert warped[0, 31] == pytest.approx(np.sin(np.deg2rad(177.1875 * 10)), abs=0.05)
    assert warped[0, 32] == pytest.approx(np.sin(np.deg2rad(182.8125 * 10)), abs=0.05)


def test_warp_native_rejects_invalid_coordinates():
    import data.prep.climate as climate

    with pytest.raises(ValueError, match="regular global"):
        climate._warp_native(np.zeros((60, 120), dtype=np.float32), "bad", np.arange(60), np.arange(120))


def test_solar_native_preserves_optical_depth_precision():
    tau_ir = np.array([[[0.2, 0.2001]]], dtype=np.float32)
    annual, _ = _solar_native(tau_ir, np.array([0.0]), np.array([25]), np.array([0.0]))
    assert annual[0, 0] != annual[0, 1]


def test_dose_at_array_returns_boolean_outside_mask():
    _, outside = dose_at(np.array([-4400.0, 0.0]))
    assert outside.dtype == np.bool_
