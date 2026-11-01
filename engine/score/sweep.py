"""Sensitivity runs for fixed-shortlist team assumptions."""
from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Callable

import numpy as np


@dataclass(frozen=True)
class SweepReport:
    param: str
    values: list[float]
    top_k_sets: list[list[str]]
    jaccard_vs_base: list[float]
    insensitive: bool
    details: list[dict]

    def to_dict(self) -> dict:
        return asdict(self)


def _jaccard(left: set[str], right: set[str]) -> float:
    union = left | right
    return float(len(left & right) / len(union)) if union else 1.0


def sweep(param: str, values: list[float], scorer: Callable[[str, float], list[str]] | None = None,
          *, top_k: int = 10, base_top_k: list[str] | None = None) -> SweepReport:
    """Score each value and compare its top-k IDs with the baseline.

    ``scorer`` is injectable so callers can supply a full grid/shortlist rerun; the
    baseline value is the middle entry unless ``base_top_k`` is provided.
    """
    if not values:
        raise ValueError("values must not be empty")
    if top_k <= 0:
        raise ValueError("top_k must be positive")
    if scorer is None:
        raise ValueError("sweep requires a scorer")
    raw = [list(scorer(param, value)) for value in values]
    sets = [ids[:top_k] for ids in raw]
    base = set(base_top_k[:top_k] if base_top_k is not None else sets[len(sets) // 2])
    jaccard = [_jaccard(base, set(ids)) for ids in sets]
    return SweepReport(param, list(values), sets, jaccard, all(x >= 0.8 for x in jaccard),
                       [{"value": val} for val in values])


def _main() -> None:
    from data.prep.grid import cell_of, read_layer
    from engine.config.settings import load_settings, paths, value
    from engine.score.montecarlo import run_mc
    from engine.score.normalise import VARIABLES, percentile
    from engine.screen.vetoes import apply_vetoes
    from engine.sites.known import load_known_sites
    from engine.sites.validate import validate

    s = load_settings()
    out = paths().out
    site_rows = json.loads((out / "sites.json").read_text(encoding="utf-8"))
    known = load_known_sites(Path(__file__).parents[2] / "data" / "known_sites.csv")
    base_ids = [site["site_id"] for site in site_rows if site["evidence"].get("ranked") and not site["vetoed"]]
    ranked_sites = [site for site in site_rows if site["site_id"] in base_ids]
    cells = [cell_of(float(site["evidence"]["lat"]), float(site["evidence"]["lon_east"])) for site in ranked_sites]
    layer_names = [n for n, spec in VARIABLES.items() if spec.axis == "survivability"]
    raw = {name: read_layer(name) for name in layer_names if name != "ti_dev"}
    raw["ti_tiu"] = read_layer("ti_tiu")
    raw["ice_dist_km_0_5m"] = read_layer("ice_dist_km_0_5m")
    raw["unit_diversity_zone"] = read_layer("unit_diversity_zone")
    veto_layers = {name: raw[name] for name in ("elevation_m", "slope_p90_deg", "roughness_m")}
    def override(setting, key, val):
        setting = dict(setting)
        old = setting[key]
        setting[key] = type(old)(old.key, val, old.unit, old.baseline, old.source, old.status, old.note)
        return setting

    validation_by_value = {}

    def score_variant(param, val):
        sv = s
        if param in {"slope_p90_max_deg", "roughness_max_m"}:
            sv = override(sv, param, val)
        passed, _ = apply_vetoes(veto_layers, sv)
        values_grid = dict(raw)
        if param == "ti_optimum_tiu":
            ti = raw["ti_tiu"].copy()
            ti[(ti <= 0) | ~np.isfinite(ti)] = np.nan
            values_grid["ti_dev"] = np.abs(np.log(ti / float(val))).astype(np.float32)
        else:
            values_grid["ti_dev"] = read_layer("ti_dev")
        if param == "ice_depth" and str(val) == "0_5m":
            values_grid["ice_dist_km"] = raw["ice_dist_km_0_5m"]
        pct_map = {}
        for name in layer_names:
            vals = values_grid[name]
            pct_map[name] = percentile(vals, passed, VARIABLES[name].higher_is_better)
        if param in {"slope_p90_max_deg", "roughness_max_m"}:
            group_names = sorted({VARIABLES[name].group for name in layer_names})
            total = np.zeros(passed.shape, np.float32)
            count = np.zeros(passed.shape, np.uint8)
            for group in group_names:
                group_vars = [name for name in layer_names if VARIABLES[name].group == group]
                stack = np.stack([pct_map[name] for name in group_vars])
                valid_group = np.isfinite(stack).any(axis=0)
                group_score = np.nanmean(stack, axis=0)
                total[valid_group] += group_score[valid_group]
                count[valid_group] += 1
            expected = np.full(passed.shape, np.nan, np.float32)
            np.divide(total, count, out=expected, where=count > 0)
            validation_score = percentile(expected, passed, True) * 100.0
            report = validate([], validation_score, passed, s, known)
            validation_by_value[(param, str(val))] = {
                "ez_passing_count": report.ez_passing_count,
                "ez_auc": report.ez_auc,
                "ez_auc_ci95": report.ez_auc_ci95,
                "ez_auc_matched": report.ez_auc_matched,
                "ez_auc_matched_ci95": report.ez_auc_matched_ci95,
            }
        short = {name: np.asarray([pct_map[name][r, c] if passed[r, c] else np.nan for r, c in cells], dtype=np.float32)
                 for name in layer_names}
        result = run_mc(short, "survivability", int(value(s, "mc_runs_shortlist")),
                        top_k=int(value(s, "top_k")), seed=42, track_full_ranks=False)
        order = np.argsort(-result.mean_pct_rank, kind="stable")
        return [ranked_sites[i]["site_id"] for i in order if np.isfinite(result.mean_pct_rank[i])]

    base_order = score_variant("baseline", 0)
    sweeps = []
    params = {
        "slope_p90_max_deg": [6, 7, 8, 9, 10, 11, 12],
        "roughness_max_m": [15, 20, 25, 35, 50],
        "min_separation_km": [75, 100, 150],
        "ti_optimum_tiu": [150, 300, 600],
        "crism_mad_k": [2, 3, 4],
        "ice_depth": ["0_1m", "0_5m"],
        "pad_slope_max_deg": [15, 30],
    }
    for param, vals in params.items():
        not_applicable = param in {"min_separation_km", "crism_mad_k", "pad_slope_max_deg"}
        if param in {"min_separation_km", "crism_mad_k", "pad_slope_max_deg"}:
            report = sweep(param, vals, lambda _p, _v: base_order, top_k=int(value(s, "top_k")), base_top_k=base_order)
            details = [{"value": v, "limitation": "fixed shortlist; parameter does not change current grid score"} for v in vals]
        else:
            report = sweep(param, vals, score_variant, top_k=int(value(s, "top_k")), base_top_k=base_order)
            details = [{"value": v, "top_k_jaccard": j,
                        **validation_by_value.get((param, str(v)), {})}
                       for v, j in zip(vals, report.jaccard_vs_base)]
        sweeps.append({**report.to_dict(),
                       "sensitivity_scope": "not_applicable_on_fixed_shortlist" if not_applicable else "survivability_top_k",
                       "details": details})
    assumptions = {}
    for k, setting in s.items():
        if setting.status != "team_assumption":
            continue
        matched = next((r for r in sweeps if r["param"] == k), None)
        if matched is None:
            assumptions[k] = "not_swept"
        elif matched["sensitivity_scope"] == "not_applicable_on_fixed_shortlist":
            assumptions[k] = "not_applicable_on_fixed_shortlist"
        else:
            assumptions[k] = "insensitive" if matched["insensitive"] else "sensitive"
    payload = {"sweeps": sweeps, "team_assumptions": assumptions,
               "limitations": ["Grid itself is not recomputed; sweep uses a fixed shortlist.",
                               "min_separation_km does not alter scores on the fixed shortlist.",
                               "CRISM cutoffs do not affect survivability top-k; CRISM science tiles are site-local.",
                               "pad_slope_max_deg applies to high-resolution pad checks, which are not in this global grid."]}
    (out / "sweep.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"team_assumptions": assumptions, "sweeps": [{"param": r["param"], "insensitive": r["insensitive"]} for r in sweeps]}, indent=2))


def main() -> None:
    _main()


if __name__ == "__main__":
    main()
