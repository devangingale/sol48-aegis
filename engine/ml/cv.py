"""Spatial-block cross-validation for held-out expert exploration zones."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from sklearn.metrics import roc_auc_score

from .pu import fit_pu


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


def evaluate_spatial_cv(X: np.ndarray, lat: np.ndarray, lon: np.ndarray,
                        positive_rows: np.ndarray, block_degrees: int = 20,
                        seed: int = 42, max_unlabelled: int = 300_000) -> SpatialCVResult:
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
    scores = np.full(X.shape[0], np.nan, dtype=np.float32)
    folds = 0
    for fold, block in enumerate(positive_blocks):
        test_mask = blocks == block
        test_positives = positive_rows[blocks[positive_rows] == block]
        train_positive = positive_rows[blocks[positive_rows] != block]
        if len(test_positives) == 0 or len(train_positive) < 3:
            continue
        train_unlabelled_rows = np.flatnonzero(~positive_mask & ~test_mask)
        if train_unlabelled_rows.size == 0:
            continue
        model = fit_pu(X[train_positive], X[train_unlabelled_rows],
                       tuple(f"feature_{i}" for i in range(X.shape[1])),
                       max_unlabelled=max_unlabelled, random_state=seed + fold,
                       n_estimators=100)
        rows = np.flatnonzero(test_mask)
        scores[rows] = model.predict(X[rows])
        folds += 1
    valid = np.isfinite(scores)
    labels = positive_mask[valid]
    prediction = scores[valid]
    if not np.any(labels) or np.all(labels):
        auc = float("nan")
    else:
        auc = float(roc_auc_score(labels, prediction))
    recalls = {}
    for k in (5, 10, 20):
        cutoff = np.percentile(prediction, 100 - k) if prediction.size else np.nan
        recalls[k] = float(np.mean(scores[positive_rows] >= cutoff)) if np.isfinite(cutoff) else float("nan")
    return SpatialCVResult(recalls, auc, folds, int(positive_rows.size), block_degrees, seed)
