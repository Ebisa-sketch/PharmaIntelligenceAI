"""Multi-layer perceptron (MLP) neural sequence forecaster over lagged demand windows."""

from __future__ import annotations

from typing import List, Sequence
import numpy as np
from sklearn.neural_network import MLPRegressor
from sklearn.preprocessing import StandardScaler

from ml.forecasting.feature_engineering.lag_features import build_series_lag_features


class SequenceMLPForecaster:
    """Lightweight scaled MLPRegressor capturing non-linear temporal demand sequences."""

    def __init__(self, lags: int = 6, random_state: int = 42):
        self.lags = lags
        self.scaler = StandardScaler()
        self.model = MLPRegressor(
            hidden_layer_sizes=(32, 16),
            solver="lbfgs",
            max_iter=500,
            random_state=random_state,
        )
        self.is_fitted = False

    def fit_series(self, series: Sequence[float]) -> "SequenceMLPForecaster":
        X, y = build_series_lag_features(series, lags=self.lags)
        if len(X) >= 6:
            X_scaled = self.scaler.fit_transform(X)
            self.model.fit(X_scaled, y)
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
            y_hat = max(0.0, float(self.model.predict(self.scaler.transform(x))[0]))
            preds.append(round(y_hat, 2))
            buf.append(y_hat)
        return preds
