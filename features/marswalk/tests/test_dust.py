import numpy as np

from backend.dust import CAUTION, GO, NOGO, bin_stats, classify, episodes, ls_bins, storm_extent


def test_classify_boundaries():
    assert classify(0.29, 0.3, 0.6) == GO
    assert classify(0.3, 0.3, 0.6) == CAUTION
    assert classify(0.6, 0.3, 0.6) == NOGO
    assert classify(np.nan, 0.3, 0.6) is None


def test_twelve_bins_cover_the_year():
    b = ls_bins(30)
    assert len(b) == 12 and b[0] == (0, 30) and b[-1] == (330, 360)


def test_bin_status_uses_p90_not_single_spike():
    ls = np.arange(0, 30, 0.5)               # 60 sols in one bin
    v = np.full(60, 0.1); v[0] = 2.0          # one dusty sol
    st = bin_stats(ls, v, 0, 30, 0.3, 0.6)
    assert st["status"] == GO and st["max"] == 2.0 and st["percent_sols"][NOGO] > 0


def test_storm_extent_area_weighted():
    w = np.array([[0.25, 0.25], [0.25, 0.25]])
    field = np.array([[[1.0, 1.0], [0.1, 0.1]]])  # half the area stormy
    assert storm_extent(field, w, 0.5)[0] == 0.5


def test_episodes():
    assert episodes([0, 1, 1, 0, 0, 1, 1, 1]) == [(1, 2), (5, 7)]
    assert episodes([1, 1]) == [(0, 1)] and episodes([0, 0]) == []
