"""Tree-ensemble demand regressor using lag and rolling window features."""

from __future__ import annotations

from typing import List, Sequence
import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor

from ml.forecasting.feature_engineering.lag_features import build_series_lag_features


class GradientBoostingDemandForecaster:
    """Histogram Gradient Boosted Trees forecaster for tabular and univariate series."""

    def __init__(self, lags: int = 6, random_state: int = 42):
        self.lags = lags
        self.model = HistGradientBoostingRegressor(max_iter=150, max_depth=5, random_state=random_state)
        self.is_fitted = False

    def fit_series(self, series: Sequence[float]) -> "GradientBoostingDemandForecaster":
        X, y = build_series_lag_features(series, lags=self.lags)
        if len(X) >= 3:
            self.model.fit(X, y)
            self.is_fitted = True
        return self

    def predict_recursive(self, history: Sequence[float], horizon: int = 3) -> List[float]:
        buf = [float(v) for v in history]
        if not self.is_fitted or len(buf) < self.lags:
            fallback = float(np.mean(buf[-min(3, len(buf)) :])) if buf else 0.0
            return [round(max(0.0, fallback), 2)] * horizon

        preds: List[float] = []
        for _ in range(horizon):
            window = np.asarray(buf[-self.lags :], dtype=float)
            x = np.asarray([list(window) + [float(np.mean(window)), float(np.std(window))]], dtype=float)
            y_hat = max(0.0, float(self.model.predict(x)[0]))
            preds.append(round(y_hat, 2))
            buf.append(y_hat)
        return preds
