"""Every number in config/settings.yaml must say where it came from."""
import pytest

from backend.io_utils import load_settings, setting


def _entries(node, prefix=""):
    for key, val in node.items():
        if isinstance(val, dict) and "value" in val:
            yield f"{prefix}{key}", val
        elif isinstance(val, dict):
            yield from _entries(val, f"{prefix}{key}.")


ENTRIES = list(_entries(load_settings()))


def test_settings_not_empty():
    assert len(ENTRIES) > 10


@pytest.mark.parametrize("name,entry", ENTRIES, ids=[n for n, _ in ENTRIES])
def test_entry_has_required_fields(name, entry):
    for field in ("value", "unit", "source", "reason"):
        assert field in entry, f"{name} is missing '{field}'"
    assert str(entry["source"]).strip(), f"{name} has an empty source"
    assert str(entry["reason"]).strip(), f"{name} has an empty reason"


def test_slope_classes_increase():
    s = load_settings()
    assert setting(s, "terrain.slope_easy_max") < setting(s, "terrain.slope_medium_max") \
        < setting(s, "terrain.slope_hard_max")


def test_walking_speeds_inside_apollo_range():
    s = load_settings()
    lo, hi = setting(s, "walking.apollo_speed_min"), setting(s, "walking.apollo_speed_max")
    for k in ("speed_easy", "speed_medium", "speed_hard"):
        assert lo <= setting(s, f"walking.{k}") <= hi


def test_undecided_setting_fails_loudly():
    s = load_settings()
    with pytest.raises(ValueError):
        setting(s, "terrain.roughness_max")
