"""Forecast accuracy & prediction-interval coverage evaluation utilities."""

from __future__ import annotations

from typing import Dict, Optional, Sequence

from ml.common.metrics import calculate_forecast_metrics, calculate_picp


def evaluate_forecast(
    y_true: Sequence[float],
    y_pred: Sequence[float],
    lower_bound: Optional[Sequence[float]] = None,
    upper_bound: Optional[Sequence[float]] = None,
) -> Dict[str, float]:
    """Computes MAE, RMSE, MAPE, WAPE, and optional PICP coverage."""
    metrics = {k: round(v, 4) for k, v in calculate_forecast_metrics(y_true, y_pred).items()}
    if lower_bound is not None and upper_bound is not None:
        metrics["picp"] = calculate_picp(y_true, lower_bound, upper_bound)
    return metrics
