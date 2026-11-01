from pathlib import Path

from engine.sites.known import load_known_sites


def test_counts():
    sites = load_known_sites(Path(__file__).parents[2] / "data" / "known_sites.csv")
    assert sum(s.kind == "ez" for s in sites) == 49
    assert sum(s.kind == "landed" for s in sites) == 11


def test_lon_range():
    sites = load_known_sites(Path(__file__).parents[2] / "data" / "known_sites.csv")
    assert all(0 <= s.lon_east <= 360 for s in sites)


def test_every_row_has_source():
    sites = load_known_sites(Path(__file__).parents[2] / "data" / "known_sites.csv")
    assert all(s.source_url for s in sites)


def test_ids_unique():
    sites = load_known_sites(Path(__file__).parents[2] / "data" / "known_sites.csv")
    assert len({s.site_id for s in sites}) == len(sites)


def test_rev_51_landed_coordinates():
    sites = load_known_sites(Path(__file__).parents[2] / "data" / "known_sites.csv")
    by_prefix = {name: next(s for s in sites if s.name.startswith(name)) for name in ("Perseverance", "Curiosity", "Mars Pathfinder")}
    assert (by_prefix["Perseverance"].lat, by_prefix["Perseverance"].lon_east) == (18.444627, 77.450886)
    assert (by_prefix["Curiosity"].lat, by_prefix["Curiosity"].lon_east) == (-4.5896, 137.4417)
    assert (by_prefix["Mars Pathfinder"].lat, by_prefix["Mars Pathfinder"].lon_east) == (19.17, 326.79)
