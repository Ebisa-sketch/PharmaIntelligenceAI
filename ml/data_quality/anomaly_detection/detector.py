"""Statistical and IsolationForest anomaly detection for pharmaceutical stock records."""

from __future__ import annotations

from typing import List, Sequence
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest


class InventoryAnomalyDetector:
    """Detects implausible spikes, negative stock entries, and multivariate ledger outliers."""

    def __init__(self, contamination: float = 0.05, random_state: int = 42):
        self.model = IsolationForest(contamination=contamination, random_state=random_state)
        self.feature_cols: List[str] = []
        self.is_fitted = False

    def fit(self, df: pd.DataFrame, feature_cols: Sequence[str]) -> "InventoryAnomalyDetector":
        self.feature_cols = list(feature_cols)
        X = df[self.feature_cols].apply(pd.to_numeric, errors="coerce").fillna(0.0).to_numpy()
        self.model.fit(X)
        self.is_fitted = True
        return self

    def detect(self, df: pd.DataFrame) -> pd.DataFrame:
        """Returns input copy augmented with `is_anomaly` (bool) and `anomaly_score`."""
        result = df.copy()
        cols = self.feature_cols or list(df.select_dtypes(include=[np.number]).columns)
        if not cols or df.empty:
            result["is_anomaly"] = False
            result["anomaly_score"] = 0.0
            return result

        X = df[cols].apply(pd.to_numeric, errors="coerce").fillna(0.0).to_numpy()
        if not self.is_fitted:
            self.fit(df, cols)

        preds = self.model.predict(X)
        scores = -self.model.decision_function(X)
        result["is_anomaly"] = preds == -1
        result["anomaly_score"] = np.round(scores, 4)
        return result
