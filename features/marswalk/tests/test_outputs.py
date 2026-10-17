"""Checks on the real frontend files (run after run_all.py). Skipped if outputs do not exist yet."""
import json
import re

import pytest

from backend.export import FRONTEND_FILES
from backend.io_utils import OUTPUTS

pytestmark = pytest.mark.skipif(not (OUTPUTS / "manifest.json").exists(), reason="run run_all.py first")
SCHEMA = (OUTPUTS / "SCHEMA.md").read_text(encoding="utf-8") if (OUTPUTS / "SCHEMA.md").exists() else ""
JEZERO_BOX = (76.5, 17.0, 79.0, 20.0)  # lon/lat box all coordinates must fall in


def _json(name):
    return json.loads((OUTPUTS / name).read_text(encoding="utf-8"))


def test_every_frontend_file_exists():
    missing = [f for f in FRONTEND_FILES if not (OUTPUTS / f).exists()]
    assert not missing, missing


@pytest.mark.parametrize("name", [f for f in FRONTEND_FILES if f.endswith(".json") or f.endswith(".geojson")])
def test_provenance_present(name):
    d = _json(name)
    assert "_provenance" in d or "provenance" in d


@pytest.mark.parametrize("name", ["route_options.geojson", "science_stops.geojson"])
def test_geojson_coordinates_are_lonlat_near_jezero(name):
    w, s, e, n = JEZERO_BOX
    for f in _json(name)["features"]:
        g = f["geometry"]
        pts = g["coordinates"] if g["type"] == "LineString" else [g["coordinates"]]
        for lon, lat in pts:
            assert w < lon < e and s < lat < n, (name, lon, lat)


def _documented(word):
    return re.search(rf"`{re.escape(word)}(\[\])?`", SCHEMA) is not None  # lists are written `name[]`


@pytest.mark.parametrize("name", ["eva_plan.json", "dust_calendar.json", "sun.json", "visibility.json",
                                  "validation.json"])
def test_top_level_fields_documented(name):
    missing = [k for k in _json(name) if not k.startswith("_") and not _documented(k)]
    assert not missing, f"{name}: add to SCHEMA.md: {missing}"


@pytest.mark.parametrize("name", ["route_options.geojson", "science_stops.geojson"])
def test_geojson_properties_documented(name):
    props = set().union(*[f["properties"].keys() for f in _json(name)["features"]])
    missing = [k for k in props if not _documented(k)]
    assert not missing, f"{name}: add to SCHEMA.md: {missing}"
