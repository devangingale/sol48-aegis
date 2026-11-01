import json

import pytest

from engine.sites.write import write_sites_json


def _site():
    return {"site_id": "new-1", "score": 77.2,
            "layers": {"terrain": 1, "climate": 2, "science": 3, "solar": 4, "protection": 5},
            "vetoed": False, "veto_reason": "",
            "evidence": {"name": "New 1", "lat": 0.0, "lon": -1.0, "lon_east": 359.0,
                         "kind": "new", "ranked": True}}


def test_schema_exact_and_coordinate_evidence(tmp_path):
    path = tmp_path / "sites.json"
    site = _site()
    write_sites_json([site], path)
    loaded = json.loads(path.read_text(encoding="utf-8"))
    assert len(loaded[0]) == 6
    assert loaded[0]["evidence"]["lon"] == -1.0
    assert loaded[0]["evidence"]["lon_east"] == 359.0


def test_schema_extra_key_rejected(tmp_path):
    site = _site()
    site["extra"] = True
    with pytest.raises(ValueError, match="exactly"):
        write_sites_json([site], tmp_path / "sites.json")


def test_ranked_must_be_explicit_for_validation_only(tmp_path):
    site = _site()
    site["evidence"]["ranked"] = False
    site["evidence"]["crism"] = {"D2300": float("nan"), "crism_types": []}
    write_sites_json([site], tmp_path / "sites.json")
    assert json.loads((tmp_path / "sites.json").read_text())[0]["evidence"]["crism"]["D2300"] is None
