"""Chunked Monte Carlo scoring with group and variable Dirichlet weights."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.stats import rankdata

from engine.config.settings import load_settings, require, value
from .normalise import VARIABLES


@dataclass(frozen=True)
class McResult:
    mean_pct_rank: np.ndarray
    p_top_k: np.ndarray
    median_rank: np.ndarray
    rank_p5: np.ndarray
    rank_p95: np.ndarray
    mean_score: np.ndarray


def _groups(pcts: dict[str, np.ndarray], axis: str):
    if axis not in {"survivability", "science"}:
        raise ValueError(f"Unknown scoring axis {axis!r}")
    vars_for_axis = [name for name, spec in VARIABLES.items() if spec.axis == axis and name in pcts]
    if not vars_for_axis:
        raise ValueError(f"No variables found for axis {axis!r} in provided pcts")
    arrays: dict[str, np.ndarray] = {}
    shape = None
    for name in vars_for_axis:
        array = np.asarray(pcts[name])
        if array.ndim != 1:
            raise ValueError(f"Percentile array {name!r} must be one-dimensional")
        if shape is None:
            shape = array.shape
        elif array.shape != shape:
            raise ValueError("All percentile arrays must have the same shape")
        arrays[name] = array.astype(np.float32, copy=False)
    grouped: dict[str, list[str]] = {}
    for name in vars_for_axis:
        grouped.setdefault(VARIABLES[name].group, []).append(name)
    return arrays, grouped, int(shape[0])


def _rank_pct(scores: np.ndarray, track_ranks: bool = True) -> tuple[np.ndarray, np.ndarray | None]:
    """Return percentile rank (higher score is better) and rank (1 is best)."""
    pct = np.full(scores.size, np.nan, dtype=np.float32)
    ranks = np.full(scores.size, np.nan, dtype=np.float32) if track_ranks else None
    valid = np.flatnonzero(np.isfinite(scores))
    m = valid.size
    if not m:
        return pct, ranks
    if m == 1:
        pct[valid[0]] = 100.0
        if ranks is not None:
            ranks[valid[0]] = 1.0
        return pct, ranks
    order = valid[np.argsort(scores[valid], kind="quicksort")]
    sorted_scores = scores[order]
    if np.any(sorted_scores[1:] == sorted_scores[:-1]):
        ascending_ranks = rankdata(sorted_scores, method="average")
        if ranks is not None:
            ranks[order] = (m + 1.0 - ascending_ranks).astype(np.float32)
        pct[order] = (100.0 * (ascending_ranks - 1.0) / (m - 1)).astype(np.float32)
    else:
        ascending = np.arange(m, dtype=np.float32)
        if ranks is not None:
            ranks[order] = m - ascending
        pct[order] = 100.0 * ascending / (m - 1)
    return pct, ranks


def _draw_weights(rng: np.random.Generator, groups: dict[str, list[str]]):
    group_names = list(groups)
    group_weights = rng.dirichlet(np.ones(len(group_names))).astype(np.float32) if len(group_names) > 1 else np.ones(1, dtype=np.float32)
    variable_weights = {}
    for group in group_names:
        count = len(groups[group])
        variable_weights[group] = rng.dirichlet(np.ones(count)).astype(np.float32) if count > 1 else np.ones(1, dtype=np.float32)
    return group_names, group_weights, variable_weights


def _score_one(arrays, groups, group_names, group_weights, variable_weights, start, stop):
    width = stop - start
    group_scores = np.empty((len(group_names), width), dtype=np.float32)
    group_available = np.empty((len(group_names), width), dtype=bool)
    for group_idx, group in enumerate(group_names):
        names = groups[group]
        numerator = np.zeros(width, dtype=np.float32)
        denominator = np.zeros(width, dtype=np.float32)
        for var_idx, name in enumerate(names):
            values = arrays[name][start:stop]
            weight = variable_weights[group][var_idx]
            valid = np.isfinite(values)
            numerator += np.where(valid, values, 0.0) * weight
            denominator += valid * weight
        available = denominator > 0
        group_available[group_idx] = available
        np.divide(numerator, denominator, out=group_scores[group_idx], where=available)
        group_scores[group_idx, ~available] = 0.0
    weighted = np.zeros(width, dtype=np.float32)
    denominator = np.zeros(width, dtype=np.float32)
    for group_idx, group in enumerate(group_names):
        available = group_available[group_idx]
        weight = group_weights[group_idx]
        weighted += group_scores[group_idx] * (available * weight)
        denominator += available * weight
    result = np.full(width, np.nan, dtype=np.float32)
    np.divide(weighted, denominator, out=result, where=denominator > 0)
    result *= 100.0
    return result


def run_mc(
    pcts: dict[str, np.ndarray], axis: str, n_runs: int, top_k: int = 10, seed: int = 42,
    track_full_ranks: bool = False,
) -> McResult:
    """Score items under group and within-group Dirichlet weights.

    Missing variables are removed and their weights renormalised within each group;
    groups with no data are then removed and group weights renormalised per item.
    ``track_full_ranks`` stores per-run ranks and should be enabled for shortlists only.
    """
    if n_runs <= 0:
        raise ValueError("n_runs must be positive")
    if top_k <= 0:
        raise ValueError("top_k must be positive")
    arrays, groups, n_items = _groups(pcts, axis)
    settings = load_settings()
    require(settings, "mc_chunk_items")
    chunk_items = int(value(settings, "mc_chunk_items"))
    if chunk_items <= 0:
        raise ValueError("mc_chunk_items must be positive")
    nan = np.full(n_items, np.nan, dtype=np.float32)
    if n_items == 0:
        return McResult(nan, nan, nan, nan, nan, nan)

    mean_pct_sum = np.zeros(n_items, dtype=np.float64)
    score_sum = np.zeros(n_items, dtype=np.float64)
    top_count = np.zeros(n_items, dtype=np.uint32)
    full_ranks = np.empty((n_runs, n_items), dtype=np.float32) if track_full_ranks else None
    rng = np.random.default_rng(seed)
    actual_k = min(top_k, n_items)
    for run_idx in range(n_runs):
        group_names, group_weights, variable_weights = _draw_weights(rng, groups)
        scores = np.empty(n_items, dtype=np.float32)
        for start in range(0, n_items, chunk_items):
            stop = min(start + chunk_items, n_items)
            scores[start:stop] = _score_one(arrays, groups, group_names, group_weights, variable_weights, start, stop)
        pct, ranks = _rank_pct(scores, track_ranks=full_ranks is not None)
        mean_pct_sum += np.nan_to_num(pct, nan=0.0)
        score_sum += np.nan_to_num(scores, nan=0.0)
        valid_ids = np.flatnonzero(np.isfinite(scores))
        if valid_ids.size:
            valid_scores = scores[valid_ids]
            k = min(actual_k, valid_ids.size)
            best_local = np.argpartition(valid_scores, -k)[-k:]
            best = valid_ids[best_local]
            top_count[best] += 1
        if full_ranks is not None:
            full_ranks[run_idx] = ranks

    valid_any = np.zeros(n_items, dtype=bool)
    if full_ranks is None:
        # NaN input locations are detected once without materialising a group matrix.
        for array in arrays.values():
            valid_any |= np.isfinite(array)
        median_rank = np.full(n_items, np.nan, dtype=np.float32)
        rank_p5 = median_rank.copy()
        rank_p95 = median_rank.copy()
    else:
        valid_any = np.any(np.isfinite(full_ranks), axis=0)
        median_rank = np.nanmedian(full_ranks, axis=0).astype(np.float32)
        rank_p5 = np.nanpercentile(full_ranks, 5, axis=0).astype(np.float32)
        rank_p95 = np.nanpercentile(full_ranks, 95, axis=0).astype(np.float32)
    means = (mean_pct_sum / n_runs).astype(np.float32)
    means[~valid_any] = np.nan
    mean_score = (score_sum / n_runs).astype(np.float32)
    mean_score[~valid_any] = np.nan
    p_top_k = (top_count / n_runs).astype(np.float32)
    p_top_k[~valid_any] = 0.0
    return McResult(means, p_top_k, median_rank, rank_p5, rank_p95, mean_score)


def run_mc_grid(pcts: dict[str, np.ndarray], axis: str, n_runs: int, seed: int) -> np.ndarray:
    """Return only each item's mean percentile rank for the large global grid."""
    return run_mc(pcts, axis, n_runs, seed=seed, track_full_ranks=False).mean_pct_rank


def convergence_grid(pcts: dict[str, np.ndarray], axis: str, n_runs: int, sample_size: int, seed: int) -> float:
    """Return p99 SE of full-run rank means from independent half/full estimates.

    For full count N, independent N/2- and N-run estimates have difference variance
    3 times the variance of the N-run estimate, so their absolute difference is divided
    by sqrt(3). The cells are a deterministic sample and the weight streams are independent.
    """
    if n_runs <= 0 or sample_size <= 0:
        raise ValueError("n_runs and sample_size must be positive")
    arrays, _, n_items = _groups(pcts, axis)
    size = min(sample_size, n_items)
    if size == 0:
        raise ValueError("Cannot estimate convergence on an empty population")
    rng = np.random.default_rng(seed)
    selected = np.sort(rng.choice(n_items, size=size, replace=False)) if size < n_items else np.arange(n_items)
    sample = {name: values[selected] for name, values in arrays.items()}
    half_runs = max(1, n_runs // 2)
    first = run_mc_grid(sample, axis, half_runs, seed=seed + 1)
    second = run_mc_grid(sample, axis, n_runs, seed=seed + 2)
    differences = np.abs(first - second) / np.sqrt(3.0)
    finite = differences[np.isfinite(differences)]
    return float(np.percentile(finite, 99)) if finite.size else float("nan")
