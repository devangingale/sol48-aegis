"""Elkan-Noto positive-unlabelled learning (Elkan & Noto 2008, key #50)."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.tree import DecisionTreeClassifier


def odds_corrected_probability(p_sub: np.ndarray, odds_ratio: float) -> np.ndarray:
    """Map balanced subsample probability P_sub(s=1|x) to true P(s=1|x) via Bayes odds."""
    p = np.clip(np.asarray(p_sub, dtype=np.float64), 0.0, 1.0)
    if abs(odds_ratio - 1.0) < 1e-12:
        return p.astype(np.float32)
    num = odds_ratio * p
    den = 1.0 + (odds_ratio - 1.0) * p
    return np.where(den > 0.0, num / den, 0.0).astype(np.float32)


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
    odds_ratio: float = 1.0
    pi_s: float = 0.0
    unlabelled_population_count: int = 0

    def predict_proba_s(self, X: np.ndarray) -> np.ndarray:
        p_sub = self.estimator.predict_proba(X)[:, 1]
        return odds_corrected_probability(p_sub, self.odds_ratio)

    def predict(self, X: np.ndarray) -> np.ndarray:
        return np.clip(self.predict_unclipped(X), 0.0, 1.0).astype(np.float32)

    def predict_rank(self, X: np.ndarray) -> np.ndarray:
        """Return raw P(s=1|x), equivalent in order to P(s=1|x)/c."""
        return self.predict_proba_s(X)

    def predict_unclipped(self, X: np.ndarray) -> np.ndarray:
        """Return P(s=1|x)/c for ranking; values may exceed one."""
        return (np.asarray(self.predict_proba_s(X), dtype=np.float64) / self.c).astype(np.float32)


def fit_pu(positives: np.ndarray, unlabelled: np.ndarray, feature_names: tuple[str, ...],
           max_unlabelled: int = 300_000, random_state: int = 42,
           n_estimators: int = 80, sub_ratio: float = 2.0,
           max_depth: int = 6, min_samples_leaf: int = 3,
           pos_sample_frac: float = 0.8) -> PUModel:
    """Fit a balanced bagging PU ensemble and estimate c via out-of-bag calibration."""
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
    n_pos = len(positives)
    n_unlabelled_total = len(unlabelled)
    pi_s = n_pos / (n_pos + n_unlabelled_total)
    rng = np.random.default_rng(random_state)
    if unlabelled.shape[0] > max_unlabelled:
        idx = np.sort(rng.choice(unlabelled.shape[0], size=max_unlabelled, replace=False))
        unlabelled = unlabelled[idx]

    X_train = np.concatenate((positives, unlabelled), axis=0)
    y_train = np.concatenate((np.ones(len(positives), dtype=np.uint8),
                              np.zeros(len(unlabelled), dtype=np.uint8)))

    n_pos_sub = max(2, min(n_pos - 1, int(n_pos * pos_sample_frac))) if n_pos >= 4 else n_pos
    n_neg_sub = max(1, min(len(unlabelled), int(n_pos_sub * sub_ratio)))

    pi_sub = n_pos_sub / (n_pos_sub + n_neg_sub)
    odds_ratio = float(((1.0 - pi_sub) / pi_sub) * (pi_s / (1.0 - pi_s)))

    oob_preds: list[list[float]] = [[] for _ in range(n_pos)]
    trees: list[DecisionTreeClassifier] = []

    for m in range(n_estimators):
        pos_idx = rng.choice(n_pos, size=n_pos_sub, replace=False)
        neg_idx = rng.choice(len(unlabelled), size=n_neg_sub, replace=False)

        sub_X = np.vstack([positives[pos_idx], unlabelled[neg_idx]])
        sub_y = np.hstack([np.ones(n_pos_sub, dtype=np.uint8), np.zeros(n_neg_sub, dtype=np.uint8)])

        clf = DecisionTreeClassifier(max_depth=max_depth, min_samples_leaf=min_samples_leaf,
                                     random_state=random_state + m)
        clf.fit(sub_X, sub_y)
        trees.append(clf)

        oob_pos_idx = np.setdiff1d(np.arange(n_pos), pos_idx)
        if len(oob_pos_idx) > 0:
            pred_oob = clf.predict_proba(positives[oob_pos_idx])[:, 1]
            for idx_p, p_val in zip(oob_pos_idx, pred_oob):
                oob_preds[idx_p].append(float(p_val))

    oob_p_sub = np.zeros(n_pos, dtype=np.float64)
    for idx_p, preds in enumerate(oob_preds):
        if preds:
            oob_p_sub[idx_p] = float(np.mean(preds))
        else:
            oob_p_sub[idx_p] = float(np.mean([clf.predict_proba(positives[idx_p:idx_p + 1])[0, 1] for clf in trees]))

    oob_p_s1 = odds_corrected_probability(oob_p_sub, odds_ratio)
    c_hat = float(np.mean(oob_p_s1))
    c = float(np.clip(c_hat, 1e-6, 1.0))

    estimator = RandomForestClassifier(n_estimators=n_estimators, n_jobs=-1,
                                       class_weight=None, random_state=random_state)
    dummy_X = np.vstack([positives[:1], unlabelled[:1]])
    dummy_y = np.array([1, 0], dtype=np.uint8)
    estimator.fit(dummy_X, dummy_y)
    estimator.estimators_ = trees

    return PUModel(estimator, c, tuple(feature_names), c_hat, len(positives), len(unlabelled),
                   positives.copy(), X_train, y_train, odds_ratio, pi_s, n_unlabelled_total)


def fallback_to_convertible_tree(model: PUModel) -> PUModel:
    """Fit a single DecisionTreeClassifier and calibrate c."""
    positives = model.calibration_features
    unlabelled = model.training_features[len(positives):]

    n_neg = min(len(unlabelled), len(positives) * 2)
    rng = np.random.default_rng(42)
    neg_idx = rng.choice(len(unlabelled), size=n_neg, replace=False)
    sub_x = np.vstack([positives, unlabelled[neg_idx]])
    sub_y = np.hstack([np.ones(len(positives), dtype=np.uint8), np.zeros(n_neg, dtype=np.uint8)])

    estimator = DecisionTreeClassifier(max_depth=6, min_samples_leaf=3,
                                       class_weight=None, random_state=42)
    estimator.fit(sub_x, sub_y)

    pi_s = model.pi_s or len(positives) / (len(positives) + len(unlabelled))
    pi_sub = len(positives) / (len(positives) + n_neg)
    odds_ratio = float(((1.0 - pi_sub) / pi_sub) * (pi_s / (1.0 - pi_s)))

    p_sub = estimator.predict_proba(positives)[:, 1]
    p_s1 = odds_corrected_probability(p_sub, odds_ratio)
    c_hat = float(np.mean(p_s1))
    c = float(np.clip(c_hat, 1e-6, 1.0))

    model.estimator = estimator
    model.odds_ratio = odds_ratio
    model.calibration_mean = c_hat
    model.c = c
    return model
