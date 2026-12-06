"""Statistical forecasting baselines: Naive, Moving Average, and Exponential Smoothing."""

from __future__ import annotations

from pathlib import Path
import sys
from typing import List

_BACKEND_DIR = str(Path(__file__).resolve().parent.parent.parent.parent / "backend")
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from app.ml.forecasting import DemandForecaster


class BaselineForecaster:
    """Provides naive, moving-average, and exponential-smoothing benchmarks."""

    def __init__(self, alpha: float = 0.25):
        self._forecaster = DemandForecaster(alpha=alpha)

    def naive(self, series: List[float], horizon: int = 3) -> List[float]:
        last_val = max(0.0, float(series[-1])) if series else 0.0
        return [round(last_val, 2)] * horizon

    def moving_average(self, series: List[float], horizon: int = 3, window: int = 3) -> List[float]:
        return self._forecaster.moving_average(series, horizon=horizon, window=window)

    def exponential_smoothing(self, series: List[float], horizon: int = 3) -> List[float]:
        return self._forecaster.exponential_smoothing(series, horizon=horizon)
