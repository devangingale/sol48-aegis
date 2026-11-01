import numpy as np
import pytest

from engine.sites.reach import reachable_share


@pytest.fixture(scope="module")
def equator_center():
    return 960, 2880


def test_open_plain_is_one(equator_center):
    passable = np.ones((1920, 5760), dtype=bool)
    assert reachable_share(passable, *equator_center, radius_km=100) == pytest.approx(1.0)


def test_wall_halves_zone(equator_center):
    passable = np.ones((1920, 5760), dtype=bool)
    r, c = equator_center
    passable[:, c + 1] = False
    assert reachable_share(passable, r, c, radius_km=100) == pytest.approx(0.5, abs=0.05)


def test_window_wraps_seam():
    # The only passable component is a small patch crossing 0/360 degrees.
    passable = np.zeros((1920, 5760), dtype=bool)
    passable[954:967, 5756:] = True
    passable[954:967, :9] = True
    wrapped_share = reachable_share(passable, 960, 2, radius_km=100)

    # The same patch away from the seam gives the same result.
    ordinary = np.zeros_like(passable)
    ordinary[954:967, 96:109] = True
    ordinary_share = reachable_share(ordinary, 960, 102, radius_km=100)
    assert wrapped_share == pytest.approx(ordinary_share)
    assert wrapped_share > 0


def test_impassable_center_is_zero():
    passable = np.ones((1920, 5760), dtype=bool)
    passable[960, 2880] = False
    assert reachable_share(passable, 960, 2880, radius_km=100) == 0.0
