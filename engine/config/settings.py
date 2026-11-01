"""Validated settings and shared data/output paths."""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


_ENV = Path(sys.executable).resolve().parent
os.environ.setdefault("GDAL_DATA", str(_ENV / "Library" / "share" / "gdal"))
os.environ.setdefault("PROJ_DATA", str(_ENV / "Library" / "share" / "proj"))
os.environ.setdefault("GDAL_VRT_RAWRASTERBAND_ALLOWED_SOURCE", str(Path(os.environ.get("AEGIS_ROOT", "D:/NASA - P11")) / "raw-data"))


REQUIRED_KEYS = (
    "lat_max_deg", "elev_max_m", "slope_p90_max_deg", "roughness_max_m",
    "pad_slope_max_deg", "pad_rock_max_pct", "zone_radius_km", "min_separation_km",
    "candidate_cap", "mc_runs_grid", "mc_runs_shortlist", "mc_tolerance",
    "mc_tolerance_grid", "validation_match_bins", "validation_zone_radius_cells",
    "validation_auc_min", "validation_auc_matched_min", "top_k", "rover_slope_max_deg",
    "walk_back_km", "ti_optimum_tiu", "storm_tau_ir", "ir_to_vis",
    "solar_constant_wm2", "surface_albedo", "ice_ci_min", "dose_kappa", "dose_p0_pa",
    "dose_d0", "z_gale_m", "scale_height_m", "dose_p_valid", "stay_duration_sols",
    "crism_abs_max", "crism_mad_k", "crism_min_pixels", "ice_depth",
)


class SettingsError(ValueError):
    """Invalid or incomplete settings."""


@dataclass(frozen=True)
class Setting:
    key: str
    value: Any
    unit: str
    baseline: str
    source: str
    status: str
    note: str | None = None


@dataclass(frozen=True)
class Paths:
    raw: Path
    out: Path
    layers: Path
    zones: Path
    web: Path


def paths() -> Paths:
    root = Path(os.environ.get("AEGIS_ROOT", "D:/NASA - P11"))
    out = root / "out"
    return Paths(root / "raw-data", out, out / "layers", out / "zones", out / "web")


def require(s: dict, *keys: str) -> None:
    missing = [key for key in keys if key not in s]
    if missing:
        raise SettingsError("Missing required settings: " + ", ".join(missing))


def value(s: dict, key: str) -> Any:
    return s[key].value


def _setting(key: str, raw: Any, path: Path) -> Setting:
    if not isinstance(raw, dict):
        raise SettingsError(f"{key} in {path} must be a mapping")
    missing = [field for field in ("value", "unit", "baseline", "source", "status") if field not in raw]
    if missing:
        raise SettingsError(f"{key} in {path} missing fields: {', '.join(missing)}")
    status = raw["status"]
    if status not in {"cited", "team_assumption"}:
        raise SettingsError(f"{key} in {path} has unknown status {status!r}")
    if status == "cited" and not raw["source"]:
        raise SettingsError(f"{key} in {path} is cited but has no source")
    return Setting(key, raw["value"], str(raw["unit"]), str(raw["baseline"]), str(raw["source"]), status, raw.get("note"))


def load_settings(path: Path | None = None) -> dict[str, Setting]:
    base = Path(path) if path is not None else Path(__file__).with_name("settings.yaml")
    files = [base]
    fragments_dir = base.parent / "settings.d"
    if fragments_dir.is_dir():
        files.extend(sorted(fragments_dir.glob("*.yaml")))
    result: dict[str, Setting] = {}
    origins: dict[str, Path] = {}
    for file in files:
        try:
            content = yaml.safe_load(file.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError) as exc:
            raise SettingsError(f"Could not load {file}: {exc}") from exc
        if not isinstance(content, dict):
            raise SettingsError(f"Settings file {file} must contain a mapping")
        for key, raw in content.items():
            if key in result:
                raise SettingsError(f"Duplicate setting {key!r} in {origins[key]} and {file}")
            result[key] = _setting(key, raw, file)
            origins[key] = file
    # Partial ad-hoc files containing project keys are validated as project settings.
    if path is None or set(result) & set(REQUIRED_KEYS):
        require(result, *REQUIRED_KEYS)
    return result
