"""Run the full-grid expert-likeness second opinion."""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

import numpy as np

from data.prep.grid import GRID, cell_of, read_layer, write_layer
from engine.config.settings import load_settings, paths, value
from engine.score.normalise import VARIABLES
from engine.screen.vetoes import apply_vetoes
from engine.sites.known import load_known_sites
from .cv import evaluate_spatial_cv
from .export import export_onnx
from .features import build_feature_matrix
from .pu import fit_pu


def _positive_indices(known, passed: np.ndarray, score: np.ndarray, radius: int = 3) -> np.ndarray:
    """Choose each EZ's best passing cell within circular grid radius r=3."""
    rows, cols = passed.shape
    chosen = []
    for site in known:
        if site.kind != "ez" or not -60 <= site.lat < 60:
            continue
        r0, c0 = cell_of(site.lat, site.lon_east)
        candidates = []
        for dr in range(-radius, radius + 1):
            rr = r0 + dr
            if rr < 0 or rr >= rows:
                continue
            for dc in range(-radius, radius + 1):
                if dr * dr + dc * dc > radius * radius:
                    continue
                cc = (c0 + dc) % cols
                if passed[rr, cc] and np.isfinite(score[rr, cc]):
                    candidates.append((float(score[rr, cc]), rr * cols + cc))
        if candidates:
            chosen.append(max(candidates)[1])
    return np.unique(np.asarray(chosen, dtype=np.int64))


def _ez_neighbor_indices(centers: list[tuple[int, int]], shape: tuple[int, int], radius: int = 3) -> np.ndarray:
    """Flat indices in the circular r-neighbour buffers around known EZ centres."""
    rows, cols = shape
    if radius < 0:
        raise ValueError("radius must be non-negative")
    cells = set()
    for r0, c0 in centers:
        for dr in range(-radius, radius + 1):
            rr = r0 + dr
            if rr < 0 or rr >= rows:
                continue
            for dc in range(-radius, radius + 1):
                if dr * dr + dc * dc <= radius * radius:
                    cells.add(rr * cols + ((c0 + dc) % cols))
    return np.asarray(sorted(cells), dtype=np.int64)


def parity_sample(values: np.ndarray, positive_rows: np.ndarray, sample_count: int = 1000,
                  seed: int = 42) -> np.ndarray:
    """Select a seeded sample spanning the grid and force known positives into parity rows."""
    values = np.asarray(values)
    positive_rows = np.unique(np.asarray(positive_rows, dtype=np.int64))
    if sample_count < positive_rows.size or sample_count > values.shape[0]:
        raise ValueError("sample_count must fit all positives and not exceed the row count")
    remaining = np.setdiff1d(np.arange(values.shape[0]), positive_rows, assume_unique=True)
    rng = np.random.default_rng(seed)
    sampled = rng.choice(remaining, size=sample_count - positive_rows.size, replace=False)
    return np.sort(np.concatenate((positive_rows, sampled)))


def _read_score(root: Path, passed: np.ndarray) -> np.ndarray:
    score_path = root / ".screen-cache" / "survivability_pct.npy"
    if not score_path.exists():
        raise FileNotFoundError(f"Missing survivability grid cache: {score_path}")
    score = np.load(score_path, mmap_mode="r")
    if score.shape != passed.shape:
        raise ValueError("survivability cache shape does not match grid")
    return score


def _site_expert_value(site: dict, full: np.ndarray, passed: np.ndarray) -> float:
    """Use the centre cell or nearest passing cell within landed-site precision."""
    lat = float(site["evidence"]["lat"])
    lon = float(site["evidence"]["lon_east"])
    r0, c0 = cell_of(lat, lon)
    if np.isfinite(full[r0, c0]):
        return float(full[r0, c0])
    precision = float(site["evidence"].get("precision_deg", 0.0))
    k = int(math.ceil((precision + GRID.res) / GRID.res)) + 1
    rows, cols = passed.shape
    best = None
    for r in range(max(0, r0 - k), min(rows, r0 + k + 1)):
        cell_lat = GRID.lat_top - (r + 0.5) * GRID.res
        dlat = max(abs(cell_lat - lat) - GRID.res / 2, 0.0)
        for c_unwrapped in range(c0 - k, c0 + k + 1):
            c = c_unwrapped % cols
            if not passed[r, c]:
                continue
            cell_lon = (c_unwrapped + 0.5) * GRID.res
            dlon = max(abs((cell_lon - lon + 180.0) % 360.0 - 180.0) - GRID.res / 2, 0.0)
            dlon *= math.cos(math.radians(lat))
            edge_distance = math.hypot(dlat, dlon)
            if edge_distance <= precision and (best is None or edge_distance < best[0]):
                best = (edge_distance, float(full[r, c]))
    if best is None:
        raise ValueError(f"Non-vetoed site {site['site_id']} has no passing cell within its precision")
    return best[1]


def run() -> dict:
    started = time.perf_counter()
    p = paths()
    s = load_settings()
    names = [name for name, spec in VARIABLES.items()
             if (p.layers / f"{spec.layer}.tif").exists()]
    layers = {name: read_layer(name) for name in names}
    for name in ("elevation_m", "slope_p90_deg", "roughness_m"):
        if name not in layers:
            layers[name] = read_layer(name)
    passed, _ = apply_vetoes(layers, s)
    score = _read_score(p.out, passed)
    features = build_feature_matrix(layers, passed)
    known_path = Path(__file__).parents[2] / "data" / "known_sites.csv"
    known = load_known_sites(known_path)
    positive_flat = _positive_indices(known, passed, score)
    row_by_flat = np.searchsorted(features.flat_indices, positive_flat)
    if positive_flat.size != 48:
        raise ValueError(f"Expected 48 unique passing EZ cells, found {positive_flat.size}")
    positives = features.values[row_by_flat]
    is_positive = np.zeros(features.flat_indices.size, dtype=bool)
    is_positive[row_by_flat] = True
    ez_centers = [cell_of(site.lat, site.lon_east) for site in known
                  if site.kind == "ez" and -60 <= site.lat < 60]
    ez_buffer_flat = _ez_neighbor_indices(ez_centers, passed.shape, radius=3)
    buffer_rows = np.searchsorted(features.flat_indices, ez_buffer_flat)
    buffer_rows = buffer_rows[(buffer_rows < len(features.flat_indices)) &
                              (features.flat_indices[np.minimum(buffer_rows, len(features.flat_indices) - 1)] == ez_buffer_flat)]
    ez_buffer_mask = np.zeros(features.flat_indices.size, dtype=bool)
    ez_buffer_mask[buffer_rows] = True
    unlabelled = features.values[~ez_buffer_mask]
    seed = int(value(s, "ml_seed"))
    block = int(value(s, "ml_spatial_block_deg"))
    submodels = int(value(s, "ml_bagging_submodels"))
    sub_ratio = float(value(s, "ml_bagging_sub_ratio"))
    pos_sample_frac = float(value(s, "ml_bagging_pos_sample_frac"))
    max_depth = int(value(s, "ml_tree_max_depth"))
    min_leaf = int(value(s, "ml_tree_min_samples_leaf"))
    # CV is deliberately smaller than final training while remaining within the 300k cap.
    cols = features.flat_indices % GRID.cols
    rows = features.flat_indices // GRID.cols
    lat = GRID.lat_top - (rows + 0.5) * GRID.res
    lon = (cols + 0.5) * GRID.res
    cv = evaluate_spatial_cv(features.values, lat, lon, row_by_flat,
                             block_degrees=block, seed=seed,
                             max_unlabelled=min(75_000, int(value(s, "ml_unlabelled_cap"))),
                             exclusion_mask=ez_buffer_mask,
                             k_list=(1, 2, 5, 10, 20, 50),
                             n_estimators=submodels, sub_ratio=sub_ratio,
                             max_depth=max_depth, min_samples_leaf=min_leaf,
                             pos_sample_frac=pos_sample_frac)
    model = fit_pu(positives, unlabelled, features.names,
                   max_unlabelled=int(value(s, "ml_unlabelled_cap")), random_state=seed,
                   n_estimators=submodels, sub_ratio=sub_ratio,
                   max_depth=max_depth, min_samples_leaf=min_leaf,
                   pos_sample_frac=pos_sample_frac)

    web_dir = p.out / "web" / "ml"
    parity_rows = parity_sample(features.values, row_by_flat, sample_count=1000, seed=seed)
    parity = export_onnx(model, {"features": features.tables, "feature_names": list(features.names)},
                         web_dir / "expert_likeness.onnx", features.values[parity_rows])
    rank_flat = model.predict_rank(features.values)
    score_flat = model.predict(features.values)
    full = np.full(passed.shape, np.nan, dtype=np.float32)
    rank_full = np.full(passed.shape, np.nan, dtype=np.float32)
    full.ravel()[features.flat_indices] = score_flat
    rank_full.ravel()[features.flat_indices] = rank_flat
    layer_path = write_layer(full, "expert_likeness", {
        "method": f"Elkan-Noto positive-unlabelled learning; {type(model.estimator).__name__}",
        "reference": "Elkan & Noto 2008, key number #50",
        "positive_zone_radius_cells": 3, "positive_count": int(positive_flat.size),
        "unlabelled_training_count": model.unlabelled_count, "c": model.c,
        "seed": seed, "feature_names": list(features.names), "vetoed_cells": "NaN",
    })
    write_layer(rank_full, "expert_likeness_rank", {
        "method": "Raw P(s=1|x), equivalent ordering to P(s=1|x)/c",
        "c": model.c, "ranking_field": "expert_likeness_rank", "vetoed_cells": "NaN",
    })

    site_rows = json.loads((p.out / "sites.json").read_text(encoding="utf-8"))
    site_values = {}
    site_rank_values = {}
    scored_sites = []
    for site in site_rows:
        if site.get("vetoed"):
            continue
        evidence = site.get("evidence", {})
        if evidence.get("lat") is None or evidence.get("lon_east") is None:
            continue
        expert = _site_expert_value(site, full, passed)
        expert_rank = _site_expert_value(site, rank_full, passed)
        site_values[site["site_id"]] = expert
        site_rank_values[site["site_id"]] = expert_rank
        if "score" in site:
            scored_sites.append({"site_id": site["site_id"], "name": evidence.get("name", site["site_id"]),
                                "lat": float(evidence["lat"]), "lon": float(evidence.get("lon", evidence["lon_east"])),
                                "kind": evidence.get("kind"), "score": float(site["score"]),
                                "expert_likeness": expert, "expert_likeness_rank": expert_rank})
    (p.out / "expert_likeness.json").write_text(json.dumps(site_values, indent=2) + "\n", encoding="utf-8")
    (p.out / "expert_likeness_rank.json").write_text(json.dumps(site_rank_values, indent=2) + "\n", encoding="utf-8")
    score_cut = float(np.percentile([x["score"] for x in scored_sites], 75))
    score_mid = float(np.percentile([x["score"] for x in scored_sites], 50))
    expert_cut = float(np.percentile([x["expert_likeness_rank"] for x in scored_sites], 75))
    expert_mid = float(np.percentile([x["expert_likeness_rank"] for x in scored_sites], 50))
    overlooked = sorted((x for x in scored_sites if x["kind"] == "new" and
                         x["score"] >= score_cut and x["expert_likeness_rank"] <= expert_mid),
                        key=lambda x: (-x["score"], x["expert_likeness_rank"]))[:10]
    favourites = sorted((x for x in scored_sites if x["kind"] == "ez" and
                         x["expert_likeness_rank"] >= expert_cut and x["score"] <= score_mid),
                        key=lambda x: (-x["expert_likeness_rank"], x["score"]))[:10]
    result = {
        "method": f"Elkan & Noto 2008 PU; {type(model.estimator).__name__}; #50",
        "features": list(features.names), "veto_passing_cells": int(features.values.shape[0]),
        "positive_ez_cells": int(positive_flat.size), "unlabelled_training_count": model.unlabelled_count,
        "unlabelled_population_count": model.unlabelled_population_count, "pi_s": model.pi_s,
        "ez_buffer_cell_count": int(ez_buffer_mask.sum()),
        "c": model.c, "calibration_mean": model.calibration_mean,
        "cv": {"block_degrees": cv.block_degrees, "fold_count": cv.fold_count,
               "held_out_ez_count": cv.held_out_ez_count,
               "recall_top_k": {str(k): v for k, v in cv.recall_top_k.items()}, "auc": cv.auc, "seed": cv.seed,
               "evaluated_cell_count": cv.evaluated_cell_count,
               "population_cell_count": cv.population_cell_count,
               "oof_display": {"min": float(np.nanmin(cv.positive_oof_display)),
                               "quartiles": np.nanquantile(cv.positive_oof_display, [0.25, 0.5, 0.75]).tolist(),
                               "max": float(np.nanmax(cv.positive_oof_display)),
                               "count_clipped_at_1": int(np.sum(cv.positive_oof_display == 1.0)),
                               "count_at_0": int(np.sum(cv.positive_oof_display == 0.0))},
               "oof_max_unclipped": float(np.nanmax(cv.positive_oof_unclipped)),
               "oof_rank_distinct_count": int(np.unique(cv.positive_oof_rank[np.isfinite(cv.positive_oof_rank)]).size),
               "score_semantics": "raw P(s=1|x), equivalent in rank to P(s=1|x)/c; top-k recall and AUC use this score",
               "tie_policy": "exact top-k by score rank; seeded random tie break"},
        "cutoffs": {"score_top_quartile": score_cut, "score_median": score_mid,
                    "expert_top_quartile": expert_cut, "expert_median": expert_mid},
        "overlooked_candidates": overlooked, "proposer_favourites": favourites,
        "onnx_parity": parity, "layer": str(layer_path),
        "bias_statement": "This model learns patterns in the 2015 Exploration Zones, so its output reflects the proposers’ science-heavy priorities as well as the available global layers. It cannot represent every mission constraint or a site's full geological context. Expert-likeness is a second opinion and does not change survivability scores or veto any location.",
        "elapsed_seconds": time.perf_counter() - started,
    }
    (p.out / "expert_likeness_summary.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
