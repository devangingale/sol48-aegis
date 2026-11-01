import numpy as np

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
