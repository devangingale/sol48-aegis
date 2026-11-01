import json

import pytest
from types import SimpleNamespace
import numpy as np

from engine.sites.write import write_sites_json
from engine.sites.known import KnownSite
import engine.sites.build as site_build
import data.prep.grid as grid_io
from engine.config.settings import load_settings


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


def _build_inputs(monkeypatch, known, passed, candidate_rows):
    grid = SimpleNamespace(rows=2, cols=2, res=1.0, lat_top=1.0, lon_left=0.0)
    monkeypatch.setattr(site_build, "GRID", grid)
    monkeypatch.setattr(site_build, "centre_of", lambda r, c: (0.5 - r, c + 0.5))
    monkeypatch.setattr(grid_io, "cell_of", lambda lat, lon: (int(np.floor(0.5 - lat)), int(np.floor(lon))))
    arrays = {name: np.ones((2, 2), dtype=np.float32) for name in site_build.RAW_META}
    arrays.update({"elevation_m": np.zeros((2, 2), dtype=np.float32),
                   "slope_p90_deg": np.zeros((2, 2), dtype=np.float32),
                   "roughness_m": np.zeros((2, 2), dtype=np.float32),
                   "dose_out_of_envelope": np.zeros((2, 2), dtype=np.float32),
                   "dust_p95": np.ones((2, 2), dtype=np.float32)})
    monkeypatch.setattr(site_build, "read_layer", lambda name: arrays.get(name, np.ones((2, 2), dtype=np.float32)))
    monkeypatch.setattr(site_build, "reachable_share", lambda *args: 0.5)
    return arrays


def test_vetoed_site_has_reason_and_zero(monkeypatch):
    known = [KnownSite("ez-veto", "Veto EZ", "ez", -0.5, 1.5, "planetocentric", 0.1, "", "cited")]
    passed = np.ones((2, 2), dtype=bool)
    passed[1, 1] = False
    arrays = _build_inputs(monkeypatch, known, passed, [])
    arrays["slope_p90_deg"][1, 1] = 20.0
    result = site_build.build_sites({}, passed, None, None, settings=load_settings(), known_sites=known,
                                   candidate_rows=[])
    row = result[0]
    assert row["vetoed"] is True
    assert row["score"] == 0.0
    assert "slope_p90_463m" in row["veto_reason"]


def test_science_key_excludes_water_shelter(monkeypatch):
    passed = np.ones((2, 2), dtype=bool)
    arrays = _build_inputs(monkeypatch, [], passed, [(0, 0)])
    arrays["ice_dist_km"][0, 0] = 12.0
    arrays["cave_count_zone"][0, 0] = 3.0
    grid_pct = {name: np.full((2, 2), 0.5, dtype=np.float32) for name in
                ("slope_p90_deg", "roughness_m", "elevation_m", "ti_dev", "dust_mean", "storm_frac",
                 "insolation_wm2", "dose_ugy_day", "crustal_b_nt")}
    grid_result = SimpleNamespace(mean_pct_rank=np.array([72.0]), p_top_k=np.array([0.2]),
                                  median_rank=np.array([1]), rank_p5=np.array([1]), rank_p95=np.array([1]))
    science_result = SimpleNamespace(mean_pct_rank=np.array([44.0]))
    result = site_build.build_sites(grid_pct, passed, grid_result, science_result, settings=load_settings(),
                                   known_sites=[], candidate_rows=[(0, 0)], passable=passed)
    row = result[0]
    assert set(row) == {"site_id", "score", "layers", "vetoed", "veto_reason", "evidence"}
    assert set(row["layers"]) == {"terrain", "climate", "science", "solar", "protection"}
    assert row["evidence"]["ice_dist_km"] == 12.0
    assert row["evidence"]["cave_count_zone"] == 3.0
    assert row["layers"]["science"] == 44.0
