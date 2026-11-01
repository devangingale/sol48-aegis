from datetime import date
import pytest

from engine.dose.forecast import forecast_for_dates


def test_after_2030_is_cycle_analogue_with_solar_index_band():
    result = forecast_for_dates([date(2031, 1, 1)], [{"time-tag": "2030-12", "predicted_ssn": 5}],
                               rad_dates=[date(2020, 1, 1)], rad_solar=[23.], record_min=1., record_max=200.)
    assert result[0]["solar_index"] == 23.
    assert result[0]["low"] == 23. and result[0]["high"] == 23.
    assert result[0]["label"] == "cycle analogue, not a forecast"


def test_cycle_analogue_bounds_remain_in_solar_index_units():
    result = forecast_for_dates([date(2031, 1, 1)], [{"time-tag": "2030-12", "predicted_ssn": 5}],
                               rad_dates=[date(2020, 1, 1), date(2020, 2, 1)],
                               rad_solar=[23., 45.], record_min=1., record_max=200.)
    assert result[0]["low"] == 23.
    assert result[0]["high"] == 45.


def test_swpc_msfc_crosscheck_reports_median_difference(tmp_path):
    from engine.dose.forecast import compare_msfc

    ssn = tmp_path / "ssn.txt"
    f107 = tmp_path / "f107.txt"
    ssn.write_text("2026.2503 APR 99.4 92.8 89.2 13.9 13.1 12.1\n", encoding="ascii")
    f107.write_text("2026.2503 APR 135.0 133.9 131.3 13.9 13.1 12.1\n", encoding="ascii")
    result = compare_msfc([{"time-tag": "2026-04", "predicted_ssn": 100., "predicted_f10.7": 136.}], ssn, f107)
    assert result["sunspot"]["mean_difference"] == pytest.approx(7.2)
    assert result["f10.7"]["mean_difference"] == pytest.approx(2.1)
