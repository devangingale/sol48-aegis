"""Write site contract JSON without adding top-level contract keys."""
from __future__ import annotations

import json
from pathlib import Path


CONTRACT_KEYS = ("site_id", "score", "layers", "vetoed", "veto_reason", "evidence")
LAYER_KEYS = ("terrain", "climate", "science", "solar", "protection")


def _clean_json(value):
    import math
    import numpy as np
    if isinstance(value, dict):
        return {str(k): _clean_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean_json(v) for v in value]
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def write_sites_json(sites: list[dict], path: str | Path) -> None:
    """Validate the stable six-key site contract and write UTF-8 JSON."""
    for i, site in enumerate(sites):
        if set(site) != set(CONTRACT_KEYS):
            raise ValueError(f"site {i} must have exactly the contract keys {CONTRACT_KEYS}")
        if set(site["layers"]) != set(LAYER_KEYS):
            raise ValueError(f"site {i} layers must have exactly {LAYER_KEYS}")
        if not isinstance(site["site_id"], str) or not isinstance(site["vetoed"], bool) or not isinstance(site["veto_reason"], str):
            raise TypeError(f"site {i} has invalid contract field types")
        if not 0 <= float(site["score"]) <= 100:
            raise ValueError(f"site {i} score must be in [0, 100]")
        if not isinstance(site["evidence"], dict):
            raise TypeError(f"site {i} evidence must be an object")
        for field in ("name", "lat", "lon", "lon_east", "kind", "ranked"):
            if field not in site["evidence"]:
                raise ValueError(f"site {i} evidence is missing {field}")
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(_clean_json(sites), indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
