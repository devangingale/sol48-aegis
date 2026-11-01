"""Dose response to solar activity from the MSL RAD record."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np


def _as_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def load_rad(path):
    """Load RAD filtered detector-E dose, averaged by UTC day, in µGy/day."""
    daily = {}
    with Path(path).open(encoding="utf-8-sig") as f:
        next(f, None)
        for line in f:
            cols = line.rstrip("\r\n").split("\t")
            if len(cols) < 6:
                continue
            try:
                d = _as_date(cols[0])
                y = float(cols[5])
            except ValueError:
                continue
            if np.isfinite(y) and y > 0:
                daily.setdefault(d, []).append(y)
    dates = sorted(daily)
    return np.asarray(dates, dtype=object), np.asarray([np.mean(daily[d]) for d in dates], dtype=float)


def load_omni(path):
    """Load daily OMNI dates, sunspot word 40, and F10.7 word 51."""
    dates, ssn, f107 = [], [], []
    with Path(path).open(encoding="ascii", errors="replace") as f:
        for line in f:
            w = line.split()
            if len(w) < 51:
                continue
            try:
                d = date(int(w[0]), 1, 1) + timedelta(days=int(w[1]) - 1)
                a, b = float(w[39]), float(w[50])
            except (ValueError, OverflowError):
                continue
            dates.append(d)
            ssn.append(np.nan if not np.isfinite(a) or a >= 999 else a)
            f107.append(np.nan if not np.isfinite(b) or b >= 999 else b)
    return np.asarray(dates, dtype=object), np.asarray(ssn), np.asarray(f107)


def _smooth(values):
    values = np.asarray(values, dtype=float)
    padded = np.pad(values, (13, 13), mode="edge")
    return np.convolve(padded, np.ones(27) / 27, mode="valid")


@dataclass
class DoseModel:
    intercept: float
    slope: float
    lag_days: int
    residual_sd: float
    heldout_rmse: float
    constant_rmse: float
    mean_dose: float
    record_min: float
    record_max: float
    index_name: str = "sunspot"

    def predict(self, dates, solar_index):
        dates = np.asarray([_as_date(d) for d in dates], dtype=object)
        x = np.asarray(solar_index, dtype=float)
        if len(x) != len(dates):
            raise ValueError("dates and solar_index must have equal lengths")
        order = np.argsort(dates)
        inv = np.argsort(order)
        xs = _smooth(x[order])
        # Shift the index later: dose at t responds to solar activity at t-lag.
        xs = np.interp(np.arange(len(xs)) - self.lag_days, np.arange(len(xs)), xs, left=xs[0], right=xs[-1])
        mean = self.intercept + self.slope * xs[inv]
        return mean, mean - 1.96 * self.residual_sd, mean + 1.96 * self.residual_sd


def fit_dose(rad, omni, lags_days=range(0, 361, 30), solar_index="sunspot") -> DoseModel:
    """Fit dose on 27-day solar activity; select lag by chronological holdout RMSE."""
    rd, dose = rad
    od, solar = (omni[0], omni[1] if solar_index == "sunspot" else omni[2])
    rmap = {_as_date(d): float(v) for d, v in zip(rd, dose) if np.isfinite(v)}
    omap = {_as_date(d): float(v) for d, v in zip(od, solar) if np.isfinite(v) and v < 999}
    dates = sorted(set(rmap) & set(omap))
    if len(dates) < 100:
        raise ValueError("at least 100 overlapping valid RAD and OMNI dates are required")
    x = _smooth(np.asarray([omap[d] for d in dates]))
    y = np.asarray([rmap[d] for d in dates])
    split = int(len(y) * .8)
    candidates = []
    for lag in lags_days:
        lag = int(lag)
        xx = np.interp(np.arange(len(x)) - lag, np.arange(len(x)), x, left=np.nan, right=np.nan)
        good_train = np.isfinite(xx[:split])
        good_test = np.isfinite(xx[split:])
        coef = np.polyfit(xx[:split][good_train], y[:split][good_train], 1)
        pred = np.polyval(coef, xx[split:][good_test])
        rmse = float(np.sqrt(np.mean((y[split:][good_test] - pred) ** 2)))
        candidates.append((rmse, lag, coef, xx, good_test))
    rmse, lag, train_coef, xx, good_test = min(candidates, key=lambda v: v[0])
    pred = np.polyval(train_coef, xx[split:][good_test])
    test_y = y[split:][good_test]
    baseline = float(np.sqrt(np.mean((test_y - np.mean(y[:split])) ** 2)))
    good_all = np.isfinite(xx)
    coef = np.polyfit(xx[good_all], y[good_all], 1)
    all_pred = np.polyval(coef, xx[good_all])
    residual = y[np.isfinite(xx)] - all_pred
    return DoseModel(float(coef[1]), float(coef[0]), lag, float(np.std(residual, ddof=1)), rmse,
                     baseline, float(np.mean(y)), float(np.min(y)), float(np.max(y)), solar_index)
