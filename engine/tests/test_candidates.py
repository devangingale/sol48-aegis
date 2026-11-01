import numpy as np
import pytest

from engine.sites.candidates import extract_candidates, haversine_km


def _grid():
    return np.full((962, 5760), np.nan, dtype=np.float32), np.zeros((962, 5760), dtype=bool)


def test_haversine_mars_radius_and_longitude_wrap():
    # One degree on Mars' equator is R*pi/180; equivalent longitudes agree.
    expected = 3389.5 * np.pi / 180
    assert haversine_km(0, 0, 0, 1) == pytest.approx(expected)
    assert haversine_km(0, 359.9, 0, 0.1) == pytest.approx(0.2 * expected)


def test_separation():
    score, passed = _grid()
    # At the equator, 13 columns are about 48 km apart.
    score[960, 2000] = 0.9
    score[960, 2013] = 0.8
    passed[960, 2000] = passed[960, 2013] = True
    assert extract_candidates(score, passed, min_sep_km=100, cap=200) == [(960, 2000)]


def test_separation_across_seam():
    score, passed = _grid()
    score[960, 5758] = 0.9
    score[960, 2] = 0.8
    passed[960, 5758] = passed[960, 2] = True
    assert extract_candidates(score, passed, min_sep_km=100, cap=200) == [(960, 5758)]


def test_cap():
    score, passed = _grid()
    for i, col in enumerate((100, 600, 1100)):
        score[960, col] = 0.9 - i * 0.1
        passed[960, col] = True
    assert extract_candidates(score, passed, min_sep_km=1, cap=2) == [(960, 100), (960, 600)]


def test_only_passed_cells_and_local_maxima():
    score, passed = _grid()
    score[960, 2000] = 0.9  # not passed
    score[960, 2001] = 0.8
    score[960, 2002] = 0.7
    passed[960, 2001:2003] = True
    assert extract_candidates(score, passed, min_sep_km=1, cap=10) == [(960, 2001)]
