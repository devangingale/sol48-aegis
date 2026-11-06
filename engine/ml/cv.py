"""Spatial-block cross-validation for held-out expert exploration zones."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from sklearn.metrics import roc_auc_score

from .pu import fit_pu


def predict_in_batches(model, X: np.ndarray, batch_size: int = 500_000,
                       rank_score: bool = False) -> np.ndarray:
    """Predict a population in bounded chunks to cap estimator working memory."""
    X = np.asarray(X)
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    result = np.empty(X.shape[0], dtype=np.float32)
    for start in range(0, X.shape[0], batch_size):
        stop = min(start + batch_size, X.shape[0])
        predictor = model.predict_rank if rank_score else model.predict
        result[start:stop] = predictor(X[start:stop])
    return result


def top_k_recall(scores: np.ndarray, positive_mask: np.ndarray, k: int, seed: int = 42) -> float:
    """Recall among exactly the top k percent, resolving boundary ties by seeded random order."""
    scores = np.asarray(scores, dtype=float)
    positive_mask = np.asarray(positive_mask, dtype=bool)
    if scores.ndim != 1 or positive_mask.shape != scores.shape or not 1 <= k <= 100:
        raise ValueError("scores and positive_mask must be equal 1-D arrays and k in [1, 100]")
    positive_count = int(positive_mask.sum())
    if not positive_count or not scores.size:
        return float("nan")
    target = max(1, int(np.ceil(scores.size * k / 100)))
    order = np.lexsort((np.random.default_rng(seed).random(scores.size), -scores))
    return float(positive_mask[order[:target]].sum() / positive_count)


def cv_training_rows(lat: np.ndarray, lon: np.ndarray, positive_rows: np.ndarray,
                     test_block: int, exclusion_mask: np.ndarray | None = None,
                     block_degrees: int = 20) -> np.ndarray:
    """Return rows outside the held-out and one-block coordinate buffer, excluding EZ buffers."""
    lat, lon = np.asarray(lat), np.asarray(lon)
    blocks = spatial_block_ids(lat, lon, block_degrees)
    n = len(blocks)
    allowed = blocks != test_block
    nlon = int(np.ceil(360 / block_degrees))
    lat_bin = np.floor((lat + 90.0) / block_degrees).astype(int)
    lon_bin = np.floor((lon % 360.0) / block_degrees).astype(int)
    p_lat, p_lon = divmod(int(test_block), nlon)
    dlon = np.minimum((lon_bin - p_lon) % nlon, (p_lon - lon_bin) % nlon)
    allowed &= ~((np.abs(lat_bin - p_lat) <= 1) & (dlon <= 1))
    if exclusion_mask is not None:
        exclusion_mask = np.asarray(exclusion_mask, dtype=bool)
        if exclusion_mask.shape != (n,):
            raise ValueError("exclusion_mask must match the coordinate rows")
        allowed &= ~exclusion_mask
    return np.flatnonzero(allowed)


def spatial_block_ids(lat: np.ndarray, lon: np.ndarray, block_degrees: int = 20) -> np.ndarray:
    """Assign deterministic 20-degree latitude/longitude block labels."""
    if block_degrees <= 0:
        raise ValueError("block_degrees must be positive")
    lat = np.asarray(lat, dtype=float)
    lon = np.asarray(lon, dtype=float)
    if lat.shape != lon.shape:
        raise ValueError("lat and lon must have equal shapes")
    lat_bin = np.floor((lat + 90.0) / block_degrees).astype(np.int32)
    lon_bin = np.floor((lon % 360.0) / block_degrees).astype(np.int32)
    return lat_bin * int(np.ceil(360 / block_degrees)) + lon_bin


@dataclass(frozen=True)
class SpatialCVResult:
    recall_top_k: dict[int, float]
    auc: float
    fold_count: int
    held_out_ez_count: int
    block_degrees: int
    seed: int
    evaluated_cell_count: int
    population_cell_count: int
    positive_oof_rank: np.ndarray
    positive_oof_display: np.ndarray
    positive_oof_unclipped: np.ndarray


def evaluate_spatial_cv(X: np.ndarray, lat: np.ndarray, lon: np.ndarray,
                        positive_rows: np.ndarray, block_degrees: int = 20,
                        seed: int = 42, max_unlabelled: int = 300_000,
                        exclusion_mask: np.ndarray | None = None,
                        k_list: tuple[int, ...] = (5, 10, 20),
                        n_estimators: int = 80, sub_ratio: float = 2.0,
                        max_depth: int = 6, min_samples_leaf: int = 3,
                        pos_sample_frac: float = 0.8) -> SpatialCVResult:
    """Hold out whole blocks and aggregate cell-level top-k recall and AUC."""
    X = np.asarray(X, dtype=np.float32)
    positive_rows = np.unique(np.asarray(positive_rows, dtype=np.int64))
    if X.ndim != 2 or X.shape[0] != len(lat) or X.shape[0] != len(lon):
        raise ValueError("X, lat, and lon must have the same row count")
    if positive_rows.size < 2 or np.any(positive_rows < 0) or np.any(positive_rows >= X.shape[0]):
        raise ValueError("positive_rows must contain at least two valid row indices")
    blocks = spatial_block_ids(lat, lon, block_degrees)
    positive_blocks = np.unique(blocks[positive_rows])
    positive_mask = np.zeros(X.shape[0], dtype=bool)
    positive_mask[positive_rows] = True
    prediction_sum = np.zeros(X.shape[0], dtype=np.float64)
    positive_oof = np.full(positive_rows.size, np.nan, dtype=np.float32)
    positive_oof_display = np.full(positive_rows.size, np.nan, dtype=np.float32)
    positive_oof_unclipped = np.full(positive_rows.size, np.nan, dtype=np.float32)
    folds = 0
    for fold, block in enumerate(positive_blocks):
        test_positives = positive_rows[blocks[positive_rows] == block]
        allowed_rows = cv_training_rows(lat, lon, positive_rows, int(block), None, block_degrees)
        allowed_mask = np.zeros(X.shape[0], dtype=bool)
        allowed_mask[allowed_rows] = True
        train_positive = positive_rows[allowed_mask[positive_rows]]
        if len(train_positive) < 3:
            continue
        unlabelled_allowed = allowed_mask & ~positive_mask
        if exclusion_mask is not None:
            unlabelled_allowed &= ~np.asarray(exclusion_mask, dtype=bool)
        train_unlabelled_rows = np.flatnonzero(unlabelled_allowed)
        if train_unlabelled_rows.size == 0:
            continue
        model = fit_pu(X[train_positive], X[train_unlabelled_rows],
                       tuple(f"feature_{i}" for i in range(X.shape[1])),
                       max_unlabelled=max_unlabelled, random_state=seed + fold,
                       n_estimators=n_estimators, sub_ratio=sub_ratio,
                       max_depth=max_depth, min_samples_leaf=min_samples_leaf,
                       pos_sample_frac=pos_sample_frac)
        prediction_sum += predict_in_batches(model, X, rank_score=True)
        held_mask = np.isin(positive_rows, test_positives)
        positive_oof[held_mask] = model.predict_rank(X[test_positives])
        positive_oof_display[held_mask] = model.predict(X[test_positives])
        positive_oof_unclipped[held_mask] = model.predict_unclipped(X[test_positives])
        folds += 1
    scores = (prediction_sum / folds).astype(np.float32) if folds else np.full(X.shape[0], np.nan, dtype=np.float32)
    scores[positive_rows] = positive_oof
    valid = np.isfinite(scores)
    labels = positive_mask[valid]
    prediction = scores[valid]
    if not np.any(labels) or np.all(labels):
        auc = float("nan")
    else:
        auc = float(roc_auc_score(labels, prediction))
    recalls = {}
    for k in k_list:
        recalls[k] = top_k_recall(prediction, labels, k, seed + k)
    return SpatialCVResult(recalls, auc, folds, int(positive_rows.size), block_degrees, seed,
                           int(valid.sum()), int(X.shape[0]), positive_oof,
                           positive_oof_display, positive_oof_unclipped)
