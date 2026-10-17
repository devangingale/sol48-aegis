"""Sun calculations checked against known facts."""
import datetime as dt

import marstime as mt
import numpy as np

from backend.sun import date_of_ls, j2000_ott, sol_curve, window

JEZERO = (77.4509, 18.4447)


def test_perseverance_landing_local_time():
    # Landing 2021-02-18 ~20:44 UTC at Mars (20:55 Earth-received minus ~11 min light time);
    # NASA reported ~15:53 LMST. marstime takes WEST longitude.
    t = dt.datetime(2021, 2, 18, 20, 44, tzinfo=dt.timezone.utc)
    lmst = mt.Local_Mean_Solar_Time(360 - JEZERO[0], j2000_ott(t))
    assert abs(lmst - (15 + 53 / 60)) < 0.1


def test_noon_elevation_matches_geometry():
    t = date_of_ls(90, 39)
    c = sol_curve(t, *JEZERO, step_min=2.0)
    dec = mt.solar_declination(c["ls"])
    assert abs(c["elev"].max() - (90 - abs(JEZERO[1] - dec))) < 0.2


def test_date_of_ls_is_in_right_year():
    t = date_of_ls(90, 39)
    o = j2000_ott(t)
    assert int(mt.Mars_Year(o)) == 39 and abs(mt.Mars_Ls(o) - 90) < 0.05


def test_window_picks_longest_run():
    e = np.array([-5, 10, 25, 30, 25, 10, 22, 21, -1])
    assert window(e, 20) == (2, 4)
    assert window(e, 50) is None
