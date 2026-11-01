from datetime import date, timedelta

import numpy as np
import pytest

from engine.dose.model import fit_dose


def test_fit_dose_recovers_known_ninety_day_lag():
    dates = np.array([date(2000, 1, 1) + timedelta(days=i) for i in range(1500)], dtype=object)
    solar = 50 + 20 * np.sin(np.arange(1500) * 2 * np.pi / 420) + 5 * np.sin(np.arange(1500) * 2 * np.pi / 130)
    smooth = np.convolve(solar, np.ones(27) / 27, mode="same")
    dose = 250 - 0.4 * np.roll(smooth, 90) + np.random.default_rng(4).normal(0, .03, len(solar))
    result = fit_dose((dates, dose), (dates, solar), lags_days=range(0, 181, 30))
    assert result.lag_days == 90
    assert result.heldout_rmse < result.constant_rmse


def test_loaders_parse_known_small_files(tmp_path):
    from engine.dose.model import load_omni, load_rad

    rad = tmp_path / "rad.txt"
    rad.write_text("Datetime\tDOY\tSol\tDoseE\tFiltered\n2020-01-01 00:00:00\t1\t1\t4\t5\t6\n", encoding="utf-8")
    dates, dose = load_rad(rad)
    assert dates[0].isoformat() == "2020-01-01"
    assert dose.tolist() == [6.0]
    omni = tmp_path / "omni.dat"
    words = ["2000", "1"] + ["0"] * 49 + ["75.0"]
    words[39] = "42"
    words[50] = "120.0"
    omni.write_text(" ".join(words) + "\n", encoding="utf-8")
    odates, ssn, f107 = load_omni(omni)
    assert odates[0].isoformat() == "2000-01-01"
    assert ssn[0] == 42 and f107[0] == 120


def test_dose_at_reference_and_elevation():
    from engine.dose.place import dose_at

    gale, out = dose_at(-4400, 267.17, -.13, 840, -4400, 10800, (700, 950))
    sea, _ = dose_at(0, 267.17, -.13, 840, -4400, 10800, (700, 950))
    assert abs(gale - 267.17) < 1e-6 and not out
    assert abs((sea - gale) - 36.5) <= 1.0


def test_predict_lag_uses_calendar_days_for_mars_sols():
    from engine.dose.model import DoseModel

    model = DoseModel(intercept=0, slope=1, lag_days=2, residual_sd=0, heldout_rmse=0,
                      constant_rmse=0, mean_dose=0, record_min=0, record_max=0)
    dates = [date(2020, 1, 1) + timedelta(days=round(i * 1.02749125)) for i in range(90)]
    solar = [float((d - dates[0]).days * 10) for d in dates]
    means, _, _ = model.predict(dates, solar)
    target = 60
    expected = (dates[target] - dates[0]).days * 10 - 20
    assert means[target] == pytest.approx(expected, abs=.1)


def test_predict_includes_supplied_forecast_spread():
    from engine.dose.model import DoseModel

    model = DoseModel(intercept=100, slope=-2, lag_days=0, residual_sd=3, heldout_rmse=0,
                      constant_rmse=0, mean_dose=100, record_min=1, record_max=200)
    mean, lo, hi = model.predict([date(2020, 1, 1)], [50], solar_bounds=([40], [60]))
    assert mean[0] == pytest.approx(0)
    assert hi[0] - mean[0] > 1.96 * model.residual_sd
    assert mean[0] - lo[0] == pytest.approx(hi[0] - mean[0])


def test_earth_day_dose_rate_converts_to_mars_sol_accumulation():
    from engine.dose.model import ugy_day_to_mgy_sol

    assert ugy_day_to_mgy_sol(266.527) == pytest.approx(0.27385, abs=0.00001)
