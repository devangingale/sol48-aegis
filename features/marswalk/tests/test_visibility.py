import numpy as np

from backend.visibility import blind_stretches, los_visible

R = 3396190.0


def test_flat_ground_visible_at_short_range():
    z = np.zeros((10, 200))
    assert los_visible(z, 1.0, 1.0, (5, 0), (5, 199), 3, 2, R)


def test_ridge_blocks_and_tall_mast_clears_it():
    z = np.zeros((10, 200)); z[:, 100] = 10.0  # 10 m ridge halfway
    assert not los_visible(z, 1.0, 1.0, (5, 0), (5, 199), 3, 2, R)
    assert los_visible(z, 1.0, 1.0, (5, 0), (5, 199), 20, 2, R)


def test_curvature_hides_far_target_on_flat_ground():
    # 20 km of flat ground, 2 m antennas: the bulge (~15 m mid-way on Mars) blocks the view
    z = np.zeros((3, 2001))
    assert not los_visible(z, 10.0, 10.0, (1, 0), (1, 2000), 2, 2, R)
    assert los_visible(z, 10.0, 10.0, (1, 0), (1, 2000), 2, 2, 1e12)  # "flat planet": visible


def test_blind_stretches():
    km = np.array([0, 0.1, 0.2, 0.3, 0.4, 0.5])
    v = np.array([True, False, False, True, False, True])
    assert blind_stretches(v, km) == [{"from_km": 0.1, "to_km": 0.2, "length_m": 100},
                                      {"from_km": 0.4, "to_km": 0.4, "length_m": 0}]


def test_relay_chain_links_over_two_ridges():
    from backend.visibility import relay_chain
    S = {"visibility": {k: {"value": v} for k, v in
                        {"base_antenna_height": 3, "relay_antenna_height": 3, "walker_antenna_height": 2,
                         "mars_radius": R}.items()}}
    z = np.zeros((3, 300)); z[:, 100] = 8.0; z[:, 200] = 8.0   # two 8 m ridges
    rows = np.ones(300, dtype=int); cols = np.arange(300)
    vis = np.array([los_visible(z, 1, 1, (1, 0), (1, c), 3, 2, R) for c in cols])
    relays, broken = relay_chain(S, (z, None, 1.0, 1.0, rows, cols), vis)
    assert broken is None and len(relays) >= 1
    assert all(r < 300 for r in relays)
