"""docs/API.md must mention every field the API returns (so the contract never silently drifts)."""
import dataclasses
import re

import pytest
from fastapi.testclient import TestClient

from backend.api import create_app
from backend.io_utils import ROOT
from tests.conftest import ll
from tests.test_api import _calendar

DOC = (ROOT / "docs" / "API.md").read_text(encoding="utf-8")


def _documented(key):
    return re.search(rf"`{re.escape(key)}(\[\])?`", DOC) is not None or f'"{key}"' in DOC


def _keys(obj, skip=("coordinates", "geometry", "properties", "features")):
    """All dict keys in a response, recursively (GeoJSON internals and numeric map keys skipped)."""
    out = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            if not k.isdigit():
                out.add(k)
            if k not in skip:
                out |= _keys(v)
    elif isinstance(obj, list):
        for v in obj[:3]:
            out |= _keys(v)
    return out


@pytest.fixture(scope="module")
def responses(syn):
    data = dataclasses.replace(syn, dust=_calendar(), _cache={})
    with TestClient(create_app(data)) as c:
        a, b = ll(syn, 100, 100), ll(syn, 100, 200)
        wall = ll(syn, 80, 150)
        return {
            "info": c.get("/api/info").json(),
            "point": c.get("/api/point", params={"lon": wall[0], "lat": wall[1],
                                                 "base_lon": a[0], "base_lat": a[1]}).json(),
            "route": c.post("/api/route", json={"start": {"lon": a[0], "lat": a[1]},
                                                "goal": {"lon": b[0], "lat": b[1]}, "refine_hirise": True}).json(),
            "explore": c.post("/api/explore", json={"start": {"lon": a[0], "lat": a[1]}, "eva_limit_h": 2}).json(),
        }


@pytest.mark.parametrize("name", ["info", "point", "route", "explore"])
def test_every_response_field_is_documented(responses, name):
    missing = sorted(k for k in _keys(responses[name]) if not _documented(k))
    assert not missing, f"/api/{name}: add to docs/API.md: {missing}"


def test_route_feature_properties_documented(responses):
    o = responses["route"]["options"]["fastest"]
    props = set(o["route"]["properties"]) | set(o["science"]["candidates"]["features"][0]["properties"])
    missing = sorted(k for k in props if not _documented(k))
    assert not missing, missing
