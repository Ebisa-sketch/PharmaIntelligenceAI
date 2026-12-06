"""Intermittent and lumpy demand models: Croston-SBA and Teunter-Syntetos-Babai (TSB)."""

from __future__ import annotations

from pathlib import Path
import sys
from typing import List
import numpy as np

_BACKEND_DIR = str(Path(__file__).resolve().parent.parent.parent.parent / "backend")
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from app.ml.forecasting import DemandForecaster


class CrostonSBAForecaster:
    """Croston's method with Syntetos-Boylan bias correction."""

    def __init__(self, alpha: float = 0.2):
        self._forecaster = DemandForecaster(alpha=alpha)

    def predict(self, series: List[float], horizon: int = 3) -> List[float]:
        return self._forecaster.croston_sba(series, horizon=horizon)


class TSBForecaster:
    """Teunter-Syntetos-Babai (TSB) probability-updated intermittent demand estimator."""

    def __init__(self, alpha_demand: float = 0.2, alpha_prob: float = 0.2):
        self.alpha_demand = alpha_demand
        self.alpha_prob = alpha_prob

    def predict(self, series: List[float], horizon: int = 3) -> List[float]:
        arr = np.asarray(series, dtype=float)
        if len(arr) == 0 or np.all(arr <= 0):
            return [0.0] * horizon

        nz = arr[arr > 0]
        d_hat = float(nz[0])
        p_hat = float(np.mean(arr > 0))
        for val in arr:
            if val > 0:
                p_hat = p_hat + self.alpha_prob * (1.0 - p_hat)
                d_hat = d_hat + self.alpha_demand * (float(val) - d_hat)
            else:
                p_hat = p_hat + self.alpha_prob * (0.0 - p_hat)
        forecast = max(0.0, round(p_hat * d_hat, 2))
        return [forecast] * horizon
