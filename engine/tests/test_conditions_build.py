from datetime import datetime, timezone
import math
import tarfile

from engine.conditions.build import daylight_hours, mars_ls, mars_sol_date


def test_mars24_worked_example_jan_6_2000():
    # NASA GISS Mars24 Algorithm and Worked Examples, §II: Ls 277.18758°.
    assert abs(mars_ls(datetime(2000, 1, 6, tzinfo=timezone.utc)) - 277.18758) < .002
    assert abs(mars_sol_date(datetime(2000, 1, 6, tzinfo=timezone.utc)) - 44796.0) < .001


def test_daylight_equator_equinox_and_polar_night():
    assert abs(daylight_hours(0, 0) - 12) < 1e-9
    assert daylight_hours(80, 270) == 0


def test_daylight_declination_does_not_exceed_martian_obliquity():
    # At northern summer solstice, geometric daylight is set by Mars's 25.1919 deg obliquity.
    expected = 24 * math.acos(-math.tan(math.radians(45)) * math.tan(math.radians(25.1919))) / math.pi
    assert abs(daylight_hours(45, 90) - expected) < 1e-6


def test_dust_by_ls_uses_15_degree_bins_and_percentiles(tmp_path):
    import numpy as np
    import xarray as xr
    from engine.conditions.build import dust_by_ls

    nc = tmp_path / "dustscenario_MY25_v2.nc"
    ds = xr.Dataset({"Ls": ("Time", np.array([5., 20.])),
                     "cdodtot": (("Time", "latitude", "longitude"), np.array([[[2.]], [[4.]]]))},
                    coords={"Time": [0, 1], "latitude": [0.], "longitude": [0.]})
    ds.to_netcdf(nc)
    archive = tmp_path / "dust.tar.gz"
    with tarfile.open(archive, "w:gz") as tf:
        tf.add(nc, arcname=nc.name)
    result = dust_by_ls(0, 0, 10, archive)
    assert result["mean"] == 2 and result["p10"] == 2 and result["p90"] == 2


def test_rdr_context_reads_latest_dosimetry_total_dose_e(tmp_path):
    from engine.conditions.build import _read_rdr_context

    (tmp_path / "dose.txt").write_text("267.123\n", encoding="ascii")
    (tmp_path / "rdr.lbl").write_text('START_TIME = 2025-001T00:00:00\n^OBS000_TOT_DOSE_E_ELEMENT = ("dose.txt",1 <BYTES>)\n', encoding="ascii")
    result = _read_rdr_context(tmp_path)
    assert result["value_ugy_h"] == 267.123
    assert result["label"] == "RAD detector E absorbed dose rate"


def test_rdr_context_chooses_highest_observation_index_within_product(tmp_path):
    from engine.conditions.build import _read_rdr_context

    (tmp_path / "dose.txt").write_text("111.000\n222.000\n", encoding="ascii")
    (tmp_path / "rdr.lbl").write_text(
        'START_TIME = 2025-001T00:00:00\n'
        '^OBS000_TOT_DOSE_E_ELEMENT = ("dose.txt",1 <BYTES>)\n'
        '^OBS001_TOT_DOSE_E_ELEMENT = ("dose.txt",9 <BYTES>)\n', encoding="ascii")
    result = _read_rdr_context(tmp_path)
    assert result["value_ugy_h"] == 222.
    assert result["observation_index"] == 1


def test_dust_longitude_selection_wraps_across_seam():
    from engine.conditions.build import _nearest_longitude_index

    assert _nearest_longitude_index([-180., -177., 0., 177.], 179.5) == 0


def test_dust_archive_is_extracted_once_for_multiple_site_cache_misses(tmp_path, monkeypatch):
    import numpy as np
    import xarray as xr
    import engine.conditions.build as build
    from types import SimpleNamespace

    monkeypatch.setattr(build.settings, "paths", lambda: SimpleNamespace(out=tmp_path))

    nc = tmp_path / "dust_MY25.nc"
    xr.Dataset({"Ls": ("Time", np.array([5.])),
                "cdodtot": (("Time", "latitude", "longitude"), np.ones((1, 1, 2)))},
               coords={"Time": [0], "latitude": [0.], "longitude": [-180., 177.]}).to_netcdf(nc)
    archive_path = tmp_path / "dust.tar.gz"
    with tarfile.open(archive_path, "w:gz") as tf:
        tf.add(nc, arcname="dust_MY25.nc")
    build._dust_bins.cache_clear()
    calls = 0
    original_open = build.tarfile.open
    def counted_open(*args, **kwargs):
        nonlocal calls
        calls += 1
        return original_open(*args, **kwargs)
    monkeypatch.setattr(build.tarfile, "open", counted_open)
    build.dust_by_ls(0, -179.5, 5, archive_path)
    build.dust_by_ls(0, 179.5, 5, archive_path)
    assert calls == 1


def test_conditions_uses_lag_history_settings_and_predict_uncertainty(tmp_path, monkeypatch):
    from datetime import date, timedelta
    from types import SimpleNamespace
    import numpy as np
    import engine.conditions.build as build

    cfg = {"dose_kappa": 0.25, "dose_p0_pa": 900., "dose_d0": 300., "z_gale_m": -4000.,
           "scale_height_m": 12000., "dose_p_valid": [650., 960.], "dose_cycle_years": 11}
    monkeypatch.setattr(build.settings, "load_settings", lambda: cfg)
    monkeypatch.setattr(build.settings, "require", lambda *_: None)
    monkeypatch.setattr(build.settings, "value", lambda _cfg, key: cfg[key])
    monkeypatch.setattr(build.settings, "paths", lambda: SimpleNamespace(raw=tmp_path))
    observed_dates = np.asarray([date(2026, 8, 1) + timedelta(days=i) for i in range(106)], dtype=object)
    observed_solar = np.linspace(30., 80., len(observed_dates))
    monkeypatch.setattr(build, "load_rad", lambda _p: (np.array([date(2020, 1, 1)]), np.array([200.])))
    monkeypatch.setattr(build, "load_omni", lambda _p: (observed_dates, observed_solar, observed_solar))
    seen = {}
    class Model:
        lag_days = 2
        slope = -1.
        residual_sd = 2.
        record_min = 120.
        record_max = 300.
        def predict(self, dates, solar, solar_bounds=None):
            seen["dates"], seen["solar"], seen["bounds"] = dates, solar, solar_bounds
            def lagged_value(d):
                prior = [j for j, source_date in enumerate(dates)
                         if source_date <= d - timedelta(days=self.lag_days)]
                return solar[max(prior)] if prior else solar[0]
            means = np.asarray([300. - lagged_value(d) for d in dates])
            return means, means - 4., means + 4.
    monkeypatch.setattr(build, "fit_dose", lambda *_: Model())
    monkeypatch.setattr(build, "compare_msfc", lambda *_: {})
    monkeypatch.setattr(build, "forecast_for_dates", lambda dates, *_args, **_kwargs:
                        [{"date": d.isoformat(), "solar_index": 80., "low": 70., "high": 90., "label": "forecast"} for d in dates])
    monkeypatch.setattr(build, "dust_by_ls", lambda *_: {"mean": 0., "p10": 0., "p90": 0.})
    scaled = {}
    def fake_dose_at(z, d0, kappa, p0, z0, height, p_valid):
        scaled["args"] = (d0, kappa, p0, z0, height, p_valid)
        return d0, False
    monkeypatch.setattr(build, "dose_at", fake_dose_at)
    monkeypatch.setattr(build, "_read_rdr_context", lambda *_: None)
    (tmp_path / "solar_forecast").mkdir()
    (tmp_path / "solar_forecast" / "predicted-solar-cycle.json").write_text("[]", encoding="utf-8")
    (tmp_path / "solar_forecast" / "msfc_oct2026ssn-prd.txt").write_text("", encoding="ascii")
    (tmp_path / "solar_forecast" / "msfc_oct2026f10-prd.txt").write_text("", encoding="ascii")
    result = build.conditions("Gale", 0., 0., -3900., date(2026, 11, 14), 3)
    assert seen["dates"][0] < datetime(2026, 11, 14, tzinfo=timezone.utc)
    assert seen["solar"][0] == observed_solar[90]
    assert seen["solar"][1] != seen["solar"][-1]
    assert result["per_sol"][0]["dose_ugy_day"]["mean"] != result["per_sol"][2]["dose_ugy_day"]["mean"]
    assert scaled["args"] == (300., 0.25, 900., -4000., 12000., [650., 960.])
    assert seen["bounds"] is not None
