"""Build contract-shaped sites from grid and shortlist scoring results."""
from __future__ import annotations

import numpy as np

from data.prep.grid import GRID, centre_of, read_layer
from engine.config.settings import load_settings, value
from engine.score.normalise import VARIABLES
from engine.sites.candidates import extract_candidates
from engine.sites.known import KnownSite, load_known_sites
from engine.sites.reach import reachable_share
from engine.screen.vetoes import apply_vetoes, reason_at

LAYER_KEYS = ("terrain", "climate", "science", "solar", "protection")
GROUP_VARS = {
    "terrain": ("slope_p90_deg", "roughness_m", "elevation_m", "ti_dev"),
    "climate": ("dust_mean", "storm_frac"),
    "solar": ("insolation_wm2",),
    "protection": ("dose_ugy_day", "crustal_b_nt"),
    "water_shelter": ("ice_dist_km", "cave_count_zone"),
}
RAW_META = {
    "elevation_m": ("m", "MOLA"), "slope_p90_deg": ("deg", "MOLA"),
    "roughness_m": ("m", "MOLA"), "ti_tiu": ("tiu", "TES"),
    "ti_dev": ("log ratio", "TES"), "dust_mean": ("tau_IR", "Montabone cdodtot"),
    "dust_p95": ("tau_IR", "Montabone cdodtot"), "storm_frac": ("fraction", "Montabone cdod610"),
    "insolation_wm2": ("W/m2", "Appelbaum-Flood 1990"), "dose_ugy_day": ("uGy/day", "RAD/MOLA"),
    "crustal_b_nt": ("nT", "Langlais 2019"), "ice_dist_km": ("km", "SWIM 0-1 m"),
    "cave_count_zone": ("count", "MGC3"), "unit_diversity_zone": ("count", "Tanaka 2014"),
}


def _lon180(lon: float) -> float:
    return ((float(lon) + 180.0) % 360.0) - 180.0


def _site_grid_values(r: int, c: int, passed: np.ndarray, bits: np.ndarray,
                      layers: dict[str, np.ndarray], settings: dict) -> tuple[bool, str]:
    if not passed[r, c]:
        vals = {k: float(v[r, c]) for k, v in layers.items() if k != "latitude"}
        vals["latitude"] = float(layers["latitude"][r, c])
        return False, reason_at(int(bits[r, c]), vals, settings)
    return True, ""


def _pareto(scores: np.ndarray, science: np.ndarray) -> np.ndarray:
    result = np.ones(scores.size, dtype=bool)
    for i in range(scores.size):
        result[i] = not np.any((scores >= scores[i]) & (science >= science[i]) &
                               ((scores > scores[i]) | (science > science[i])))
    return result


def build_sites(
    grid_pct: dict[str, np.ndarray], passed: np.ndarray,
    grid_result, science_result, settings: dict | None = None,
    known_sites: list[KnownSite] | None = None, candidate_rows: list[tuple[int, int]] | None = None,
    passable: np.ndarray | None = None, site_crism: dict[str, dict] | None = None,
) -> list[dict]:
    """Return new candidates and known EZ/landed sites in the six-key contract shape."""
    s = load_settings() if settings is None else settings
    known = known_sites if known_sites is not None else load_known_sites(__import__("pathlib").Path(__file__).parents[2] / "data" / "known_sites.csv")
    shape = passed.shape
    rows, cols = shape
    if candidate_rows is None:
        score = np.full(shape, np.nan, np.float32)
        score[passed] = grid_pct["survivability"]
        candidate_rows = extract_candidates(score, passed, float(value(s, "min_separation_km")), int(value(s, "candidate_cap")))
    elev = read_layer("elevation_m")
    slope = read_layer("slope_p90_deg")
    rough = read_layer("roughness_m")
    tier_raw = {name: read_layer(name) for name in RAW_META if name not in {"unit_diversity_zone", "ti_dev"}}
    tier_raw["ti_dev"] = read_layer("ti_dev")
    tier_raw["ice_dist_km"] = tier_raw.get("ice_dist_km") if "ice_dist_km" in tier_raw else read_layer("ice_dist_km")
    tier_raw["unit_diversity_zone"] = read_layer("unit_diversity_zone")
    dose_env = read_layer("dose_out_of_envelope")
    dust_p95 = read_layer("dust_p95")
    fail_layers = {"elevation_m": elev, "slope_p90_deg": slope, "roughness_m": rough,
                   "latitude": np.broadcast_to((GRID.lat_top - (np.arange(rows) + 0.5) * GRID.res)[:, None], shape)}
    _, bits = apply_vetoes(fail_layers, s)

    items = []
    for index, (r, c) in enumerate(candidate_rows, 1):
        lat, lon = centre_of(int(r), int(c))
        items.append({"site_id": f"new-candidate-{index:03d}", "name": f"Candidate {index:03d}",
                      "kind": "new", "lat": lat, "lon_east": lon, "r": int(r), "c": int(c),
                      "frame": "planetocentric", "precision_deg": GRID.res, "validation_only": False})
    for site in known:
        if abs(site.lat) >= GRID.lat_top:
            items.append({"site_id": site.site_id, "name": site.name, "kind": site.kind, "lat": site.lat,
                          "lon_east": site.lon_east, "r": -1, "c": -1, "frame": site.frame,
                          "precision_deg": site.precision_deg, "validation_only": site.kind == "landed",
                          "vetoed": True, "veto_reason": "outside_grid"})
            continue
        from data.prep.grid import cell_of
        r, c = cell_of(site.lat, site.lon_east)
        is_pass, why = _site_grid_values(r, c, passed, bits, fail_layers, s)
        if site.kind == "landed":
            from engine.sites.validate import landed_check
            check = landed_check(passed, [site])[0]
            is_pass = ": pass (" in check
            why = "" if is_pass else check
        items.append({"site_id": site.site_id, "name": site.name, "kind": site.kind, "lat": site.lat,
                      "lon_east": site.lon_east, "r": r, "c": c, "frame": site.frame,
                      "precision_deg": site.precision_deg, "validation_only": site.kind == "landed",
                      "vetoed": not is_pass, "veto_reason": why})

    scored = []
    for item in items:
        r, c = item["r"], item["c"]
        if r < 0 or not passed[r, c] or item["kind"] == "landed":
            continue
        scored.append(item)
    for item in items:
        if item["kind"] == "new":
            item["vetoed"] = False
            item["veto_reason"] = ""
    if scored:
        surv = np.asarray(grid_result.mean_pct_rank, np.float32)
        sci = np.asarray(science_result.mean_pct_rank, np.float32)
        pareto = _pareto(surv, sci)
        sci_order = np.argsort(-sci, kind="stable")
        sci_ranks = np.empty(len(sci_order), dtype=np.int32)
        sci_ranks[sci_order] = np.arange(1, len(sci_order) + 1)
        cost_grid = passable if passable is not None else np.isfinite(slope) & (slope <= float(value(s, "rover_slope_max_deg")))
        for i, item in enumerate(scored):
            item.update(score=float(surv[i]), p_top_k=float(grid_result.p_top_k[i]),
                        median_rank=float(grid_result.median_rank[i]), rank_p5=float(grid_result.rank_p5[i]),
                        rank_p95=float(grid_result.rank_p95[i]), science=float(sci[i]),
                        science_rank=int(sci_ranks[i]), pareto=bool(pareto[i]),
                        reachable_share=reachable_share(cost_grid, item["r"], item["c"], float(value(s, "zone_radius_km"))))

    output = []
    for item in items:
        zero_layers = dict.fromkeys(LAYER_KEYS, 0.0)
        evidence = {"name": item["name"], "lat": round(float(item["lat"]), 6),
                    "lon": round(_lon180(item["lon_east"]), 6), "lon_east": round(float(item["lon_east"]) % 360, 6),
                    "kind": item["kind"], "ranked": bool("score" in item),
                    "frame": item["frame"], "precision_deg": float(item["precision_deg"]),
                    "validation_only": bool(item["validation_only"])}
        if "score" not in item:
            output.append({"site_id": item["site_id"], "score": 0.0, "layers": zero_layers,
                           "vetoed": bool(item.get("vetoed", False)),
                           "veto_reason": str(item.get("veto_reason", "")), "evidence": evidence})
            continue
        r, c = item["r"], item["c"]
        group_vals = {}
        for group in ("terrain", "climate", "solar", "protection"):
            vals = [grid_pct[name][r, c] for name in GROUP_VARS[group] if name in grid_pct and np.isfinite(grid_pct[name][r, c])]
            group_vals[group] = round(float(np.mean(vals) * 100) if vals else 0.0, 2)
        group_vals["science"] = round(float(item["science"]), 2)
        raw = {}
        for name, (unit, source) in RAW_META.items():
            if name not in tier_raw:
                continue
            val = float(tier_raw[name][r, c])
            raw[name] = {"value": val if np.isfinite(val) else None, "unit": unit, "source": source}
        evidence.update({"p_top_k": item["p_top_k"], "median_rank": item["median_rank"],
                         "rank_p5": item["rank_p5"], "rank_p95": item["rank_p95"],
                         "science_rank": item["science_rank"], "pareto": item["pareto"],
                         "ice_dist_km": raw.get("ice_dist_km", {}).get("value"),
                         "cave_count_zone": raw.get("cave_count_zone", {}).get("value"),
                         "dust_p95": float(dust_p95[r, c]) if np.isfinite(dust_p95[r, c]) else None,
                         "dose_out_of_envelope": bool(dose_env[r, c] > 0.5),
                         "reachable_share": item["reachable_share"], "raw": raw})
        if site_crism and item["site_id"] in site_crism:
            evidence["crism"] = site_crism[item["site_id"]]
        output.append({"site_id": item["site_id"], "score": round(float(item["score"]), 2),
                       "layers": group_vals, "vetoed": False, "veto_reason": "", "evidence": evidence})
    return output
