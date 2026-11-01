import numpy as np
from typing import get_type_hints

import data.prep.terrain as terrain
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


def test_slope_of_north_south_plane_uses_scalar_pixel_size():
    dem = np.repeat((np.arange(16, dtype=np.float32) * 100.0)[:, None], 16, axis=1)
    slope = slope_deg(dem, 100.0)
    assert np.allclose(slope[1:-1, 1:-1], 45.0, atol=0.1)


def test_slope_of_diagonal_plane_uses_scalar_pixel_size():
    y, x = np.mgrid[:16, :16]
    dem = ((x + y) * (100.0 / np.sqrt(2))).astype(np.float32)
    slope = slope_deg(dem, 100.0)
    assert np.allclose(slope[1:-1, 1:-1], 45.0, atol=0.1)


def test_block_p90():
    block = np.arange(64, dtype=np.float32).reshape(8, 8)
    assert np.isclose(block_p90(block)[0, 0], 56.7, atol=0.1)


def test_block_p90_ignores_nan_and_returns_nan_for_empty_block():
    blocks = np.full((8, 16), np.nan, dtype=np.float32)
    blocks[:, :8] = np.arange(64, dtype=np.float32).reshape(8, 8)
    blocks[0, 0] = np.nan
    result = block_p90(blocks)
    assert np.isclose(result[0, 0], np.nanpercentile(blocks[:, :8], 90), atol=1e-5)
    assert np.isnan(result[0, 1])


def test_detrended_std_plane_is_zero():
    y, x = np.mgrid[:16, :16]
    plane = (10.0 + 3.25 * x - 1.75 * y).astype(np.float32)
    assert np.nanmax(block_detrended_std(plane)) < 1e-6


def test_detrended_std_partial_nan_plane_is_zero_and_sparse_block_is_nan():
    y, x = np.mgrid[:8, :16]
    plane = (10.0 + 3.25 * x - 1.75 * y).astype(np.float32)
    plane[:3, :3] = np.nan
    plane[:, 8:] = np.nan
    plane[0, 8:10] = (1.0, 2.0)
    result = block_detrended_std(plane)
    assert result[0, 0] < 1e-6
    assert np.isnan(result[0, 1])


def test_ti_zero_is_nan():
    ti, _ = thermal_inertia_layers(np.array([[0.0, -32768.0, 300.0]], dtype=np.float32))
    assert np.isnan(ti[0, 0])
    assert np.isnan(ti[0, 1])
    assert ti[0, 2] == 300.0


def test_ti_dev():
    ti, ti_dev = thermal_inertia_layers(np.array([[300.0]], dtype=np.float32))
    assert ti[0, 0] == 300.0
    assert ti_dev[0, 0] == 0.0


def test_explicit_ti_optimum_does_not_load_settings(monkeypatch):
    def fail_load_settings():
        raise AssertionError("settings should not be loaded when optimum_tiu is explicit")

    monkeypatch.setattr(terrain, "load_settings", fail_load_settings)
    ti, ti_dev = thermal_inertia_layers(np.array([[300.0]], dtype=np.float32), optimum_tiu=300.0)
    assert ti[0, 0] == 300.0
    assert ti_dev[0, 0] == 0.0


def test_process_tes_return_annotation_matches_metadata_dict():
    assert get_type_hints(terrain.process_tes)["return"] == tuple[np.ndarray, np.ndarray, dict]


def test_main_uses_configured_screening_thresholds(monkeypatch, capsys):
    slope = np.array([[6.0, 4.0], [8.0, np.nan], [10.0, 1.0]], dtype=np.float32)
    roughness = np.array([[20.0, 20.0], [30.0, 30.0], [40.0, np.nan]], dtype=np.float32)
    settings = {
        "lat_max_deg": type("Setting", (), {"value": 0.6})(),
        "slope_p90_max_deg": type("Setting", (), {"value": 5.0})(),
        "roughness_max_m": type("Setting", (), {"value": 25.0})(),
    }
    monkeypatch.setattr(terrain, "process_mola", lambda: (None, slope, roughness, {}))
    monkeypatch.setattr(terrain, "process_tes", lambda: (None, None, {}))
    monkeypatch.setattr(terrain, "lat_of_rows", lambda: np.array([0.5, 0.0, -0.5]))
    monkeypatch.setattr(terrain, "load_settings", lambda: settings)
    monkeypatch.setattr(terrain, "paths", lambda: type("Paths", (), {"layers": "layers"})())

    terrain.main()
    import json
    summary = json.loads(capsys.readouterr().out.removeprefix("TERRAIN SUMMARY "))
    assert summary["screening_thresholds"] == {
        "lat_max_deg": 0.6,
        "slope_p90_max_deg": 5.0,
        "roughness_max_m": 25.0,
    }
    assert summary["within_lat_band"]["slope_exceedance_share"] == 3 / 5
    assert summary["within_lat_band"]["roughness_exceedance_share"] == 3 / 5
