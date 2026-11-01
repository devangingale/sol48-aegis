from pathlib import Path

import pytest

from engine.config.settings import (
    REQUIRED_KEYS,
    Setting,
    SettingsError,
    load_settings,
    paths,
    require,
    value,
)


def test_loads_all_keys():
    settings = load_settings()
    assert set(REQUIRED_KEYS) <= settings.keys()
    assert all(s.status in {"cited", "team_assumption"} for s in settings.values())


def test_cited_requires_source(tmp_path):
    path = tmp_path / "settings.yaml"
    path.write_text("lat_max_deg:\n  value: 50\n  unit: deg\n  baseline: grid\n  source: ''\n  status: cited\n")
    with pytest.raises(SettingsError, match="lat_max_deg"):
        load_settings(path)


def test_unknown_status_rejected(tmp_path):
    path = tmp_path / "settings.yaml"
    path.write_text("lat_max_deg:\n  value: 50\n  unit: deg\n  baseline: grid\n  source: ''\n  status: maybe\n")
    with pytest.raises(SettingsError, match="lat_max_deg"):
        load_settings(path)


def test_missing_required_key(tmp_path):
    path = tmp_path / "settings.yaml"
    path.write_text("elev_max_m:\n  value: 2000\n  unit: m\n  baseline: grid\n  source: test\n  status: team_assumption\n")
    with pytest.raises(SettingsError, match="lat_max_deg"):
        load_settings(path)


def test_paths_default(monkeypatch):
    monkeypatch.delenv("AEGIS_ROOT", raising=False)
    result = paths()
    assert result.raw == Path("D:/NASA - P11/raw-data")
    assert result.layers == result.out / "layers"
    assert result.zones == result.out / "zones"
    assert result.web == result.out / "web"


def test_fragment_merged(tmp_path):
    (tmp_path / "settings.yaml").write_text("first:\n  value: 1\n  unit: x\n  baseline: b\n  source: test\n  status: team_assumption\n")
    fragments = tmp_path / "settings.d"
    fragments.mkdir()
    (fragments / "b.yaml").write_text("second:\n  value: 2\n  unit: x\n  baseline: b\n  source: test\n  status: team_assumption\n")
    result = load_settings(tmp_path / "settings.yaml")
    assert result["first"].value == 1
    assert result["second"].value == 2


def test_duplicate_key_across_fragments(tmp_path):
    (tmp_path / "settings.yaml").write_text("same:\n  value: 1\n  unit: x\n  baseline: b\n  source: test\n  status: team_assumption\n")
    fragments = tmp_path / "settings.d"
    fragments.mkdir()
    (fragments / "other.yaml").write_text("same:\n  value: 2\n  unit: x\n  baseline: b\n  source: test\n  status: team_assumption\n")
    with pytest.raises(SettingsError) as error:
        load_settings(tmp_path / "settings.yaml")
    assert "same" in str(error.value)
    assert "settings.yaml" in str(error.value)
    assert "other.yaml" in str(error.value)


def test_require_names_missing():
    with pytest.raises(SettingsError) as error:
        require({}, "alpha", "beta")
    assert "alpha" in str(error.value) and "beta" in str(error.value)


def test_value_returns_setting_value():
    assert value({"x": Setting("x", 4, "u", "b", "test", "team_assumption")}, "x") == 4
