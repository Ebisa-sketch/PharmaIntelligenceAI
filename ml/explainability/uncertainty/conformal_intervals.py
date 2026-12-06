"""Split-conformal prediction interval calibrator for demand uncertainty bounds."""

from __future__ import annotations

from typing import Dict, Sequence, Tuple
import numpy as np

from ml.common.metrics import calculate_picp


class ConformalIntervalEstimator:
    """Calibrates non-parametric prediction intervals achieving finite-sample coverage guarantees."""

    def __init__(self, alpha: float = 0.10):
        self.alpha = alpha
        self.quantile_radius: float = 0.0

    def calibrate(self, y_cal: Sequence[float], y_pred_cal: Sequence[float]) -> float:
        residuals = np.abs(np.asarray(y_cal, dtype=float) - np.asarray(y_pred_cal, dtype=float))
        if len(residuals) == 0:
            self.quantile_radius = 0.0
            return 0.0
        n = len(residuals)
        q_level = min(1.0, np.ceil((n + 1) * (1.0 - self.alpha)) / n)
        self.quantile_radius = float(np.quantile(residuals, q_level))
        return round(self.quantile_radius, 4)

    def predict_intervals(self, y_pred: Sequence[float]) -> Tuple[np.ndarray, np.ndarray]:
        preds = np.asarray(y_pred, dtype=float)
        lower = np.maximum(0.0, np.round(preds - self.quantile_radius, 2))
        upper = np.round(preds + self.quantile_radius, 2)
        return lower, upper

    def evaluate_coverage(self, y_true: Sequence[float], y_pred: Sequence[float]) -> Dict[str, float]:
        lower, upper = self.predict_intervals(y_pred)
        return {
            "target_coverage": round(1.0 - self.alpha, 4),
            "empirical_picp": calculate_picp(y_true, lower, upper),
            "interval_radius": round(self.quantile_radius, 4),
        }
