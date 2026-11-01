"""Layer-level Spearman correlations over cells that pass the regional screen."""
from __future__ import annotations

import numpy as np
from scipy.stats import spearmanr


def layer_correlations(layer_values: dict[str, np.ndarray], passed: np.ndarray,
                       sample_size: int = 200_000, seed: int = 42) -> dict[str, dict[str, float]]:
    names = ("terrain", "climate", "science", "solar", "protection")
    missing = [name for name in names if name not in layer_values]
    if missing:
        raise ValueError("Missing layer values: " + ", ".join(missing))
    arrays = [np.asarray(layer_values[name], dtype=np.float32) for name in names]
    if any(a.shape != passed.shape for a in arrays):
        raise ValueError("Layer values must match passed grid shape")
    valid = np.asarray(passed, dtype=bool).copy()
    for array in arrays:
        valid &= np.isfinite(array)
    ids = np.flatnonzero(valid)
    if ids.size < 2:
        return {a: {b: float("nan") for b in names} for a in names}
    rng = np.random.default_rng(seed)
    if ids.size > sample_size:
        ids = np.sort(rng.choice(ids, sample_size, replace=False))
    matrix = np.column_stack([a.ravel()[ids] for a in arrays])
    corr, _ = spearmanr(matrix, axis=0)
    return {name: {other: float(corr[i, j]) for j, other in enumerate(names)} for i, name in enumerate(names)}
