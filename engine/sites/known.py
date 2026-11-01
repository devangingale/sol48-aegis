"""Load the cited exploration-zone and landed-site register."""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class KnownSite:
    site_id: str
    name: str
    kind: str
    lat: float
    lon_east: float
    frame: str
    precision_deg: float
    source_url: str
    status: str


def _slug(name: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", name.lower())).strip("-")


def load_known_sites(path: Path) -> list[KnownSite]:
    result: list[KnownSite] = []
    with Path(path).open(newline="", encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            kind = row["type"]
            if kind not in {"ez", "landed"}:
                raise ValueError(f"Unknown known-site type {kind!r}")
            name = row["name"].strip()
            result.append(KnownSite(
                site_id=f"{kind}-" + _slug(name), name=name, kind=kind,
                lat=float(row["lat"]), lon_east=float(row["lon_east"]),
                frame=row["frame"], precision_deg=float(row["precision_deg"]),
                source_url=row["source_url"].strip(), status=row["status"].strip(),
            ))
    return result
