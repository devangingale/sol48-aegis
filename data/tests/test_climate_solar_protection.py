import numpy as np
import pytest

from data.prep.climate import dust_statistics, storm_fraction, thermal_inertia_deviation
from data.prep.solar import af_f, daily_mean_insolation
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


def test_thermal_inertia_deviation_masks_pds_invalid_codes():
    actual = thermal_inertia_deviation(np.array([300.0, 0.0, -32768.0, 600.0]))
    assert actual[0] == pytest.approx(0)
    assert np.isnan(actual[1:3]).all()
    assert actual[3] == pytest.approx(np.log(2))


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
