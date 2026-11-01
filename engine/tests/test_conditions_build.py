from datetime import datetime, timezone
import tarfile

from engine.conditions.build import daylight_hours, mars_ls, mars_sol_date


def test_mars24_worked_example_jan_6_2000():
    # NASA GISS Mars24 Algorithm and Worked Examples, §II: Ls 277.18758°.
    assert abs(mars_ls(datetime(2000, 1, 6, tzinfo=timezone.utc)) - 277.18758) < .002
    assert abs(mars_sol_date(datetime(2000, 1, 6, tzinfo=timezone.utc)) - 44796.0) < .001


def test_daylight_equator_equinox_and_polar_night():
    assert abs(daylight_hours(0, 0) - 12) < 1e-9
    assert daylight_hours(80, 270) == 0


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
