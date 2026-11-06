"""Elkan-Noto positive-unlabelled learning (Elkan & Noto 2008, key #50)."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.tree import DecisionTreeClassifier
from sklearn.model_selection import KFold


def corrected_probability(p_s1: np.ndarray, c: float) -> np.ndarray:
    """Apply P(y=1|x)=P(s=1|x)/c and clip to [0, 1]."""
    if not np.isfinite(c) or c <= 0 or c > 1:
        raise ValueError("c must be finite and in (0, 1]")
    return np.clip(np.asarray(p_s1, dtype=np.float64) / c, 0.0, 1.0).astype(np.float32)


@dataclass
class PUModel:
    estimator: RandomForestClassifier
    c: float
    feature_names: tuple[str, ...]
    calibration_mean: float
    calibration_count: int
    unlabelled_count: int
    calibration_features: np.ndarray
    training_features: np.ndarray
    training_labels: np.ndarray

    def predict(self, X: np.ndarray) -> np.ndarray:
        return corrected_probability(self.estimator.predict_proba(X)[:, 1], self.c)


def fit_pu(positives: np.ndarray, unlabelled: np.ndarray, feature_names: tuple[str, ...],
           max_unlabelled: int = 300_000, random_state: int = 42,
           n_estimators: int = 300) -> PUModel:
    """Fit labelled-vs-unlabelled RF and estimate c on held-out labelled positives."""
    positives = np.asarray(positives, dtype=np.float32)
    unlabelled = np.asarray(unlabelled, dtype=np.float32)
    if positives.ndim != 2 or unlabelled.ndim != 2 or positives.shape[1] != unlabelled.shape[1]:
        raise ValueError("positives and unlabelled must be 2-D arrays with equal feature widths")
    if positives.shape[0] < 3 or unlabelled.shape[0] == 0:
        raise ValueError("PU fitting requires at least 3 positives and one unlabelled cell")
    if positives.shape[1] != len(feature_names):
        raise ValueError("feature_names length must match the feature width")
    if max_unlabelled < 1:
        raise ValueError("max_unlabelled must be positive")
    rng = np.random.default_rng(random_state)
    if unlabelled.shape[0] > max_unlabelled:
        idx = np.sort(rng.choice(unlabelled.shape[0], size=max_unlabelled, replace=False))
        unlabelled = unlabelled[idx]
    X_train = np.concatenate((positives, unlabelled), axis=0)
    y_train = np.concatenate((np.ones(len(positives), dtype=np.uint8),
                              np.zeros(len(unlabelled), dtype=np.uint8)))
    # Cross-fit across every labelled positive; no class weighting is applied because
    # the classifier must estimate the observed-label probability P(s=1|x).
    fold_count = min(5, len(positives))
    oof = np.full(len(positives), np.nan, dtype=np.float64)
    splitter = KFold(n_splits=fold_count, shuffle=True, random_state=random_state)
    for fold, (train_idx, held_idx) in enumerate(splitter.split(positives)):
        fold_x = np.concatenate((positives[train_idx], unlabelled), axis=0)
        fold_y = np.concatenate((np.ones(len(train_idx), dtype=np.uint8),
                                 np.zeros(len(unlabelled), dtype=np.uint8)))
        fold_model = RandomForestClassifier(n_estimators=n_estimators, min_samples_leaf=2,
                                            class_weight=None, n_jobs=-1,
                                            random_state=random_state + fold)
        fold_model.fit(fold_x, fold_y)
        oof[held_idx] = fold_model.predict_proba(positives[held_idx])[:, 1]
    estimator = RandomForestClassifier(n_estimators=n_estimators, min_samples_leaf=2,
                                       class_weight=None, n_jobs=-1,
                                       random_state=random_state)
    estimator.fit(X_train, y_train)
    c_hat = float(np.mean(oof))
    c = float(np.clip(c_hat, 1e-6, 1.0))
    return PUModel(estimator, c, tuple(feature_names), c_hat, len(positives), len(unlabelled),
                   positives.copy(), X_train, y_train)


def fallback_to_convertible_tree(model: PUModel) -> PUModel:
    """Replace the RF with a compact ONNX-friendly tree and recalibrate c."""
    positives = model.calibration_features
    unlabelled = model.training_features[len(positives):]
    splitter = KFold(n_splits=min(5, len(positives)), shuffle=True, random_state=42)
    oof = np.full(len(positives), np.nan, dtype=np.float64)
    for fold, (train_idx, held_idx) in enumerate(splitter.split(positives)):
        fold_x = np.concatenate((positives[train_idx], unlabelled), axis=0)
        fold_y = np.concatenate((np.ones(len(train_idx), dtype=np.uint8),
                                 np.zeros(len(unlabelled), dtype=np.uint8)))
        fold_model = DecisionTreeClassifier(max_depth=12, min_samples_leaf=2,
                                            class_weight=None, random_state=42 + fold)
        fold_model.fit(fold_x, fold_y)
        oof[held_idx] = fold_model.predict_proba(positives[held_idx])[:, 1]
    estimator = DecisionTreeClassifier(max_depth=12, min_samples_leaf=2,
                                       class_weight=None, random_state=42)
    estimator.fit(model.training_features, model.training_labels)
    c_hat = float(np.mean(oof))
    model.estimator = estimator
    model.calibration_mean = c_hat
    model.c = float(np.clip(c_hat, 1e-6, 1.0))
    return model
