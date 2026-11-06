"""Build score-consistent percentile features from grid-backed score layers."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from engine.score.normalise import VARIABLES, percentile


@dataclass(frozen=True)
class FeatureMatrix:
    names: tuple[str, ...]
    values: np.ndarray
    flat_indices: np.ndarray
    tables: dict[str, dict]


def _percentile_table(raw: np.ndarray, higher_is_better: bool, points: int = 2049) -> dict:
    finite = np.asarray(raw)[np.isfinite(raw)]
    if finite.size == 0:
        return {"raw_values": [], "percentiles": [], "higher_is_better": higher_is_better}
    q = np.linspace(0.0, 1.0, min(points, finite.size))
    values = np.quantile(finite, q, method="linear").astype(float)
    pct = q.copy()
    if not higher_is_better:
        pct = 1.0 - pct
    return {"raw_values": values.tolist(), "percentiles": pct.tolist(),
            "higher_is_better": higher_is_better, "method": "linear quantile lookup over veto-passing cells"}


def build_feature_matrix(layers: dict[str, np.ndarray], passed: np.ndarray) -> FeatureMatrix:
    """Return rows for veto-passing cells and grid-backed score percentiles.

    Percentiles use the same direction and valid population as ``run_screen``.
    Missing values are represented by the neutral percentile 0.5, matching the
    score path's per-variable omission in its available-variable average.
    """
    passed = np.asarray(passed, dtype=bool)
    if passed.ndim != 2:
        raise ValueError("passed must be a two-dimensional mask")
    names = tuple(name for name, spec in VARIABLES.items() if name in layers and spec.layer in layers)
    if not names:
        raise ValueError("No grid-backed VARIABLES found in layers")
    for name in names:
        if np.asarray(layers[name]).shape != passed.shape:
            raise ValueError(f"Layer {name!r} must match passed mask shape")
    indices = np.flatnonzero(passed.ravel())
    values = np.empty((indices.size, len(names)), dtype=np.float32)
    tables = {}
    for col, name in enumerate(names):
        raw = np.asarray(layers[name], dtype=np.float32)
        better = VARIABLES[name].higher_is_better
        pct = percentile(raw, passed, better)
        column = pct.ravel()[indices].copy()
        column[~np.isfinite(column)] = 0.5
        values[:, col] = column
        tables[name] = _percentile_table(raw[passed], better)
    return FeatureMatrix(names, values, indices.astype(np.int64), tables)


def sample_features(matrix: FeatureMatrix, flat_indices: np.ndarray) -> np.ndarray:
    """Lookup feature rows by flattened grid-cell index."""
    positions = np.searchsorted(matrix.flat_indices, np.asarray(flat_indices, dtype=np.int64))
    if np.any(positions >= matrix.flat_indices.size) or not np.array_equal(matrix.flat_indices[positions], flat_indices):
        raise KeyError("A requested cell is vetoed or absent from the feature matrix")
    return matrix.values[positions]
