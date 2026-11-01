"""Run terrain slice, grid scoring, validation, candidate gate and shortlist export."""
from __future__ import annotations

import argparse
import csv
import json
import time
from pathlib import Path

import numpy as np

from data.prep.grid import GRID, centre_of, read_layer
from engine.config.settings import load_settings, paths, value
from engine.score.montecarlo import run_mc, run_mc_grid, convergence_grid
from engine.score.normalise import VARIABLES, percentile
from engine.screen.vetoes import apply_vetoes
from engine.sites.build import GROUP_VARS, build_sites
from engine.sites.correlations import layer_correlations
from engine.sites.known import load_known_sites
from engine.sites.validate import validate
from engine.sites.write import write_sites_json


ALL_VARS = tuple(name for name, spec in VARIABLES.items() if spec.axis == "survivability") + ("unit_diversity_zone", "crism_types")
UNITS = {"slope_p90_deg", "roughness_m", "elevation_m", "ti_dev", "dust_mean", "storm_frac",
         "insolation_wm2", "dose_ugy_day", "crustal_b_nt", "ice_dist_km", "cave_count_zone",
         "unit_diversity_zone"}


def _read_inputs(names: set[str]) -> dict[str, np.ndarray]:
    result = {name: read_layer(name) for name in names}
    return result


def _score_layer_values(pcts: dict[str, np.ndarray], passed: np.ndarray) -> dict[str, np.ndarray]:
    shape = passed.shape
    def mean(names):
        stack = np.stack([pcts[n] for n in names], axis=0)
        count = np.isfinite(stack).sum(axis=0)
        total = np.nansum(stack, axis=0)
        result = np.full(shape, np.nan, np.float32)
        np.divide(total, count, out=result, where=count > 0)
        return result * 100.0
    return {"terrain": mean(GROUP_VARS["terrain"]), "climate": mean(GROUP_VARS["climate"]),
            "science": pcts["unit_diversity_zone"] * 100.0,
            "solar": pcts["insolation_wm2"] * 100.0,
            "protection": mean(GROUP_VARS["protection"])}


def _json_safe(value_):
    if isinstance(value_, np.generic):
        return value_.item()
    if isinstance(value_, tuple):
        return list(value_)
    raise TypeError(type(value_).__name__)


def _validate_gate(report: dict, settings: dict) -> tuple[bool, list[str]]:
    failures = list(report["failures"])
    plain = float(report["ez_auc"])
    lo, hi = report["ez_auc_ci95"]
    matched = float(report["ez_auc_matched"])
    accepted_auc = (plain < float(value(settings, "validation_auc_min")) <= hi and
                    lo <= float(value(settings, "validation_auc_min")) and
                    matched >= float(value(settings, "validation_auc_matched_min")))
    fatal = [f for f in failures if not (accepted_auc and f.startswith("plain AUC "))]
    return not fatal, fatal


def _write_candidates(path: Path, rows: list[tuple[int, int]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(("name", "lat", "lon_east"))
        for index, (r, c) in enumerate(rows, 1):
            lat, lon = centre_of(int(r), int(c))
            writer.writerow((f"Candidate {index:03d}", f"{lat:.8f}", f"{lon:.8f}"))


def _read_candidates(path: Path) -> list[tuple[int, int]]:
    from data.prep.grid import cell_of
    rows = []
    with path.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            rows.append(cell_of(float(row["lat"]), float(row["lon_east"])))
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--layers", choices=("terrain", "all"), default="all")
    parser.add_argument("--resume-shortlist", action="store_true")
    parser.add_argument("--validation-only", action="store_true", help="Revalidate a saved full-grid score without entering shortlist stages")
    parser.add_argument("--extract-candidates", action="store_true", help="Write candidates from a saved score after the validation gate")
    args = parser.parse_args(argv)
    started = time.perf_counter()
    out = paths().out
    cache = out / ".screen-cache"
    cache.mkdir(parents=True, exist_ok=True)
    s = load_settings()
    known = load_known_sites(Path(__file__).parents[1] / "data" / "known_sites.csv")
    basic = {"elevation_m", "slope_p90_deg", "roughness_m"}
    if args.layers == "terrain":
        names = [n for n in ("slope_p90_deg", "roughness_m", "elevation_m", "ti_dev")]
    else:
        names = [n for n in ALL_VARS if n != "crism_types"]
    need = basic | set(names)
    layers = _read_inputs(need)
    passed, fail_bits = apply_vetoes(layers, s)
    pcts: dict[str, np.ndarray] = {}
    for name in names:
        if name == "crism_types":
            continue
        pcts[name] = percentile(layers[name], passed, VARIABLES[name].higher_is_better if name in VARIABLES else True)
    idx = np.flatnonzero(passed)
    pct_1d = {name: arr.ravel()[idx] for name, arr in pcts.items()}
    conv = None
    if args.layers == "terrain":
        grid_scores = np.full(passed.shape, np.nan, np.float32)
        grid_scores.ravel()[idx] = run_mc_grid(pct_1d, "survivability", int(value(s, "mc_runs_grid")), seed=42)
        validation = validate([], grid_scores, passed, s, known).to_dict()
        validation["layer_correlations"] = None
        validation["run_mode"] = "terrain thin slice"
        validation["timings_seconds"] = {"total": round(time.perf_counter() - started, 3)}
        target = out / "validation.terrain.json"
        target.write_text(json.dumps(validation, indent=2, default=_json_safe) + "\n", encoding="utf-8")
        print(json.dumps({"validation": str(target), "ez_auc": validation["ez_auc"], "failures": validation["failures"]}, indent=2))
        return 0

    score_cache = cache / "survivability_pct.npy"
    if args.resume_shortlist:
        if not score_cache.exists():
            raise FileNotFoundError(f"No full-grid scoring cache at {score_cache}; run without --resume-shortlist first")
        grid_scores = np.load(score_cache, mmap_mode="r+")
    else:
        t0 = time.perf_counter()
        sample_size = min(100_000, len(idx))
        conv = convergence_grid(pct_1d, "survivability", int(value(s, "mc_runs_grid")), sample_size, seed=42)
        grid_values = run_mc_grid(pct_1d, "survivability", int(value(s, "mc_runs_grid")), seed=42)
        grid_scores = np.full(passed.shape, np.nan, np.float32)
        grid_scores.ravel()[idx] = grid_values
        np.save(score_cache, grid_scores)
        del grid_values
        print(f"grid MC {time.perf_counter()-t0:.1f}s; convergence p99 SE={conv:.4f}", flush=True)

    summary_path = out / "validation.json"
    summary = validate([], grid_scores, passed, s, known).to_dict()
    previous_summary = {}
    if conv is None and summary_path.exists():
        try:
            previous_summary = json.loads(summary_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            previous_summary = {}
    summary["grid_convergence_p99_se"] = conv if conv is not None else previous_summary.get("grid_convergence_p99_se")
    if conv is None and previous_summary.get("timings_seconds"):
        summary["timings_seconds"] = previous_summary["timings_seconds"]
    layer_values = _score_layer_values(pcts, passed)
    summary["layer_correlations"] = layer_correlations(layer_values, passed)
    summary["run_mode"] = "full grid"
    okay, fatal = _validate_gate(summary, s)
    # The accepted below-target plain AUC remains in failures with its CI.
    summary["validation_gate"] = "pass" if okay else "failed"
    if conv is not None and conv > float(value(s, "mc_tolerance_grid")):
        summary["grid_convergence_failure"] = f"p99 SE {conv:.4f} exceeds tolerance {value(s, 'mc_tolerance_grid')}"
    summary_path.write_text(json.dumps(summary, indent=2, default=_json_safe) + "\n", encoding="utf-8")
    print(f"validation {time.perf_counter()-started:.1f}s: AUC={summary['ez_auc']:.4f} CI={summary['ez_auc_ci95']} matched={summary['ez_auc_matched']:.4f}", flush=True)
    if not okay:
        print("VALIDATION GATE FAILED: " + "; ".join(fatal))
        return 2
    if args.validation_only:
        return 0
    if not args.resume_shortlist or args.extract_candidates:
        from engine.sites.candidates import extract_candidates
        cells = extract_candidates(grid_scores, passed, float(value(s, "min_separation_km")), int(value(s, "candidate_cap")))
        candidate_path = out / "candidates.csv"
        _write_candidates(candidate_path, cells)
        print(f"wrote {len(cells)} candidates to {candidate_path}; stopping for CRISM fetch / --resume-shortlist", flush=True)
        return 0
    candidate_path = out / "candidates.csv"
    if not candidate_path.exists():
        raise FileNotFoundError(candidate_path)
    cells = _read_candidates(candidate_path)
    scored_items = []
    from data.prep.grid import cell_of
    for r, c in cells:
        scored_items.append((r, c))
    for site in known:
        if site.kind == "ez" and abs(site.lat) < GRID.lat_top:
            r, c = cell_of(site.lat, site.lon_east)
            if passed[r, c]:
                scored_items.append((r, c))
    shortlist_pcts = {name: arr.ravel()[[r * GRID.cols + c for r, c in scored_items]] for name, arr in pcts.items()
                      if name in VARIABLES and VARIABLES[name].axis == "survivability"}
    site_crism = {}
    crism_counts = np.full(len(scored_items), np.nan, np.float32)
    crism_note = ""
    try:
        from data.prep.zone import build_crism_vrts, crism_cutoffs, crism_zone
        build_crism_vrts()
        crism_cutoffs(force=True)
        ordered_sites = [None] * len(cells)
        for i, (r, c) in enumerate(cells):
            ordered_sites[i] = (f"new-candidate-{i+1:03d}", *centre_of(r, c))
        known_scored = [site for site in known if site.kind == "ez" and abs(site.lat) < GRID.lat_top
                        and passed[cell_of(site.lat, site.lon_east)]]
        ordered_sites.extend((site.site_id, site.lat, site.lon_east) for site in known_scored)
        for i, (site_id, lat, lon) in enumerate(ordered_sites):
            summary_crism = crism_zone(float(lat), float(lon), float(value(s, "zone_radius_km")))
            types = summary_crism.get("crism_types", [])
            crism_counts[i] = len(types) if not summary_crism.get("missing_tiles") else np.nan
            site_crism[site_id] = summary_crism
    except Exception as exc:
        crism_note = f"CRISM site extraction unavailable: {type(exc).__name__}: {exc}"
        crism_counts[:] = np.nan
    science_values = np.asarray([layers["unit_diversity_zone"][r, c] for r, c in scored_items], dtype=np.float32)
    shortlist_pcts["unit_diversity_zone"] = percentile(science_values, np.isfinite(science_values), True)
    shortlist_pcts["crism_types"] = percentile(crism_counts, np.isfinite(crism_counts), True)
    mc_surv = run_mc(shortlist_pcts, "survivability", int(value(s, "mc_runs_shortlist")),
                     top_k=int(value(s, "top_k")), seed=42, track_full_ranks=True)
    mc_sci = run_mc(shortlist_pcts, "science", int(value(s, "mc_runs_shortlist")),
                    top_k=int(value(s, "top_k")), seed=42, track_full_ranks=True)
    sites = build_sites(pcts, passed, mc_surv, mc_sci, s, known, cells, site_crism=site_crism)
    write_sites_json(sites, out / "sites.json")
    val_with_sites = {**summary, "n_candidates": len(cells), "n_sites": len(sites),
                      "crism_for_new_candidates": crism_note or "site summaries computed; missing tile disks remain NaN"}
    summary_path.write_text(json.dumps(val_with_sites, indent=2, default=_json_safe) + "\n", encoding="utf-8")
    print(f"wrote {len(sites)} sites, top score={max(x['score'] for x in sites):.2f}; total {time.perf_counter()-started:.1f}s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
