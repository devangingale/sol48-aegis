import numpy as np
from types import SimpleNamespace

import engine.sites.validate as validation
import data.prep.grid as grid_io
from engine.sites.validate import _auc_one, _zone_scores, _edge_distance_deg
from engine.sites.known import KnownSite
from data.prep.grid import GRID


def test_auc_perfect_and_random_order():
    controls = np.array([0.1, 0.2, 0.3, 0.4])
    assert _auc_one(0.5, controls) == 1.0
    assert _auc_one(0.25, controls) == 0.5


def test_zone_stat_uses_passing_neighbor_and_wraps_longitude():
    score = np.full((7, 12), np.nan, np.float32)
    passed = np.zeros(score.shape, bool)
    score[3, 0] = 91
    passed[3, 0] = True
    zone = _zone_scores(score, passed, 2)
    assert zone[3, 11] == 91
    assert zone[3, 6] == 0.0


def test_landed_edge_distance_is_zero_inside_own_cell():
    site = KnownSite("landed-x", "X", "landed", 0.0, 10.0, "planetocentric", 0.0001, "", "cited")
    centre_lat = GRID.lat_top - (int((GRID.lat_top - site.lat) / GRID.res) + 0.5) * GRID.res
    centre_lon = (int(site.lon_east / GRID.res) + 0.5) * GRID.res
    assert _edge_distance_deg(site, centre_lat, centre_lon) == 0.0


def _validation_inputs(monkeypatch, ez_sites, rows=12, cols=12, res=5.0, lat_top=30.0):
    grid = SimpleNamespace(rows=rows, cols=cols, res=res, lat_top=lat_top, lon_left=0.0)
    monkeypatch.setattr(validation, "GRID", grid)
    monkeypatch.setattr(validation, "cell_of", lambda lat, lon: (
        int(np.floor((lat_top - lat) / res)), int(np.floor((lon % (cols * res)) / res))))
    settings = {
        "validation_zone_radius_cells": SimpleNamespace(value=0),
        "validation_match_bins": SimpleNamespace(value={"lat_deg": res, "elev_m": 500}),
        "lat_max_deg": SimpleNamespace(value=50),
        "validation_auc_min": SimpleNamespace(value=0.70),
        "validation_auc_matched_min": SimpleNamespace(value=0.60),
    }
    known = list(ez_sites)
    return grid, settings, known


def test_validation_flags_low_ez(monkeypatch):
    ez = KnownSite("ez-low", "EZ Low", "ez", -27.5, 2.5, "planetocentric", 0.1, "", "cited")
    _, settings, known = _validation_inputs(monkeypatch, [ez])
    score = np.full((12, 12), 80.0, dtype=np.float32)
    score[11, :] = 1.0
    passed = np.ones(score.shape, dtype=bool)
    elev = np.zeros(score.shape, dtype=np.float32)
    monkeypatch.setattr(grid_io, "read_layer", lambda _: elev)
    report = validation.validate([], score, passed, settings=settings, known_sites=known, bootstrap_draws=50)
    assert not report.ez_above_median
    assert any("ez_above_median failed" in message for message in report.failures)


def test_auc_matched_removes_filter_effect(monkeypatch):
    ez = KnownSite("ez-north", "EZ North", "ez", 27.5, 2.5, "planetocentric", 0.1, "", "cited")
    _, settings, known = _validation_inputs(monkeypatch, [ez])
    score = np.repeat(np.arange(12, 0, -1, dtype=np.float32)[:, None], 12, axis=1)
    passed = np.ones(score.shape, dtype=bool)
    elev = np.zeros(score.shape, dtype=np.float32)
    monkeypatch.setattr(grid_io, "read_layer", lambda _: elev)
    report = validation.validate([], score, passed, settings=settings, known_sites=known, bootstrap_draws=50)
    assert report.ez_auc > 0.9
    assert report.ez_auc_matched == 0.5


def test_zone_unit_keeps_vetoed_ez():
    score = np.zeros((9, 9), dtype=np.float32)
    passed = np.zeros(score.shape, dtype=bool)
    score[4, 6] = 73.0
    passed[4, 6] = True
    zone = _zone_scores(score, passed, radius=3)
    assert zone[4, 4] == 73.0


def test_landed_checked_within_precision():
    site = KnownSite("landed-x", "X", "landed", 0.0, 10.0, "planetocentric", 0.02, "", "cited")
    passed = np.zeros((GRID.rows, GRID.cols), dtype=bool)
    r, c = __import__("data.prep.grid", fromlist=["cell_of"]).cell_of(site.lat, site.lon_east)
    passed[r, c] = True
    result = validation.landed_check(passed, [site])
    assert result[0].startswith("X: pass (")


def test_outside_grid_skipped():
    phoenix = KnownSite("landed-phoenix", "Phoenix Lander", "landed", 68.22, 234.25,
                        "planetocentric", 0.1, "", "cited")
    result = validation.landed_check(np.zeros((GRID.rows, GRID.cols), dtype=bool), [phoenix])
    assert result == ["Phoenix Lander: outside_grid"]


def test_elevation_override_guard_accepts_list_input(monkeypatch):
    ez = KnownSite("ez-north", "EZ North", "ez", 27.5, 2.5, "planetocentric", 0.1, "", "cited")
    _, settings, known = _validation_inputs(monkeypatch, [ez])
    score = np.ones((12, 12), dtype=np.float32)
    passed = np.ones(score.shape, dtype=bool)
    elev = np.zeros(score.shape, dtype=np.float32)
    monkeypatch.setattr(grid_io, "read_layer", lambda _: elev)
    # A list containing this string exposed the old list-as-mapping type guard.
    report = validation.validate(["elevation_m"], score, passed, settings=settings,
                                 known_sites=known, bootstrap_draws=10)
    assert np.isfinite(report.ez_auc_matched)
