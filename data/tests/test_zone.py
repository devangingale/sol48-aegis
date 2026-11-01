import math

import numpy as np
import pytest

from data.prep.zone import disk_focal, ice_dist_km
from data.prep.grid import GRID, cell_of


def test_disk_focal_wraps_longitude_seam():
    values = np.zeros((GRID.rows, GRID.cols), dtype=np.float32)
    row, _ = cell_of(0.0, 0.0)
    values[row, 0] = 1.0
    result = disk_focal(values, 100.0, "max")
    assert result[row, GRID.cols - 1] == 1.0


def test_disk_focal_true_distance_has_latitude_adjustment():
    eq_row, _ = cell_of(0.0, 0.0)
    lat_row, _ = cell_of(50.0, 0.0)
    # The row-wise footprint helper is exposed for inspection and avoids inferring from values.
    from data.prep.zone import disk_half_widths
    widths = disk_half_widths(100.0, GRID.rows, GRID.cols)
    eq_width = next(dc for dr, dc in widths[eq_row] if dr == 0)
    lat_width = next(dc for dr, dc in widths[lat_row] if dr == 0)
    assert abs(lat_width / eq_width - 1 / math.cos(math.radians(50))) < 0.05


def test_disk_focal_mean_ignores_nan():
    values = np.full((GRID.rows, GRID.cols), np.nan, dtype=np.float32)
    row, col = cell_of(0.0, 0.0)
    values[row, col] = 10
    values[row, col + 1] = 20
    result = disk_focal(values, 100.0, "mean")
    assert result[row, col] == pytest.approx(15.0)


def test_disk_focal_count_and_fraction():
    values = np.zeros((GRID.rows, GRID.cols), dtype=np.float32)
    row, col = cell_of(0.0, 0.0)
    values[row, col] = 1
    count = disk_focal(values, 0.0, "count")
    fraction = disk_focal(values, 0.0, "frac")
    assert count[row, col] == 1
    assert fraction[row, col] == 1


def test_disk_focal_nunique_counts_present_units_once():
    values = np.array([[1, 2, 2, 0], [3, 0, 3, 0]], dtype=np.int16)
    result = disk_focal(values, 0.0, "nunique")
    np.testing.assert_array_equal(result, np.array([[1, 1, 1, 0], [1, 0, 1, 0]], dtype=np.float32))


def test_ice_dist_km_one_cell_matches_spherical_distance():
    ice = np.zeros((GRID.rows, GRID.cols), dtype=bool)
    row, col = cell_of(0.0, 0.0)
    ice[row, col] = True
    result = ice_dist_km(ice)
    assert result[row, col + 10] == pytest.approx(37.0, abs=0.5)
    assert result[row, col] == pytest.approx(0.0, abs=1e-5)
