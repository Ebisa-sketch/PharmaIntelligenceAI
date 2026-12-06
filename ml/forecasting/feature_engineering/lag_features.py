"""Causal lag and rolling window feature construction for time-series forecasting."""

from __future__ import annotations

from typing import List, Sequence, Tuple
import numpy as np


def build_series_lag_features(
    series: Sequence[float],
    lags: int = 6,
) -> Tuple[np.ndarray, np.ndarray]:
    """Constructs supervised causal X, y pairs from a univariate demand sequence."""
    arr = np.asarray(series, dtype=float)
    if len(arr) <= lags:
        return np.empty((0, lags + 2), dtype=float), np.empty((0,), dtype=float)

    rows: List[List[float]] = []
    targets: List[float] = []
    for idx in range(lags, len(arr)):
        window = arr[idx - lags : idx]
        row = list(window) + [float(np.mean(window)), float(np.std(window))]
        rows.append(row)
        targets.append(float(arr[idx]))

    return np.asarray(rows, dtype=float), np.asarray(targets, dtype=float)
