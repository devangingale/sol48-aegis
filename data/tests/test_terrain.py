import numpy as np

from data.prep.terrain import (
    block_detrended_std,
    block_p90,
    slope_deg,
    thermal_inertia_layers,
)


def test_slope_of_plane():
    dem = np.tile(np.arange(16, dtype=np.float32) * 463.0, (16, 1))
    slope = slope_deg(dem, 463.0)
    assert np.allclose(slope[1:-1, 1:-1], 45.0, atol=0.1)


def test_block_p90():
    block = np.arange(64, dtype=np.float32).reshape(8, 8)
    assert np.isclose(block_p90(block)[0, 0], 56.7, atol=0.1)


def test_detrended_std_plane_is_zero():
    y, x = np.mgrid[:16, :16]
    plane = (10.0 + 3.25 * x - 1.75 * y).astype(np.float32)
    assert np.nanmax(block_detrended_std(plane)) < 1e-6


def test_ti_zero_is_nan():
    ti, _ = thermal_inertia_layers(np.array([[0.0, -32768.0, 300.0]], dtype=np.float32))
    assert np.isnan(ti[0, 0])
    assert np.isnan(ti[0, 1])
    assert ti[0, 2] == 300.0


def test_ti_dev():
    ti, ti_dev = thermal_inertia_layers(np.array([[300.0]], dtype=np.float32))
    assert ti[0, 0] == 300.0
    assert ti_dev[0, 0] == 0.0
