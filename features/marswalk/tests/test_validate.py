import math

import numpy as np

from backend.validate import _plane_slope, compare


def test_plane_slope_recovers_known_tilt_with_unequal_pixels():
    dx, dy = 0.95, 1.0
    yy, xx = np.mgrid[-10:11, -10:11]
    z = xx * dx * math.tan(math.radians(8)) + 5.0
    assert abs(_plane_slope(z, dx, dy) - 8) < 1e-9


def test_plane_slope_refuses_patch_with_many_holes():
    z = np.zeros((3, 3)); z[:2, :] = np.nan
    assert np.isnan(_plane_slope(z, 1, 1))


def test_compare_perfect_agreement():
    t = np.array([1.0, 3, 6, 9, 12, 16])
    r = compare(t.copy(), t, (5, 15, 20))
    assert r["pearson_r"] == 1 and r["bias_deg_dem_minus_rover"] == 0 and r["stops_called_nogo"] == 0
    assert r["class_agreement_percent"] == 100


def test_compare_counts_false_nogo_and_skips_nan():
    t = np.array([2.0, 4, 6, 8])
    d = np.array([2.0, 25, np.nan, 8])
    r = compare(d, t, (5, 15, 20))
    assert r["n"] == 3 and r["n_no_data"] == 1 and r["stops_called_nogo"] == 1
