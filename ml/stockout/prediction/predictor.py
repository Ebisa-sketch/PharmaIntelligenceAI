"""Batch stockout probability and tier prediction service."""

from __future__ import annotations

from pathlib import Path
from typing import Optional
import pandas as pd

from ml.stockout.classification.classifier import StockoutClassifierModel
from ml.stockout.feature_engineering.risk_features import StockoutFeatureExtractor


class StockoutPredictor:
    """Scores inventory snapshots into calibrated probabilities and operational risk tiers."""

    def __init__(self, artifact_path: Optional[Path] = None):
        self.model = StockoutClassifierModel(artifact_path=artifact_path)

    def predict(self, df: pd.DataFrame) -> pd.DataFrame:
        features = StockoutFeatureExtractor.transform(df)
        probs = self.model.predict_proba(features)
        out = df.copy()
        out["stockout_probability"] = probs.round(4)
        out["risk_level"] = [
            "Critical" if p >= 0.75 else "High" if p >= 0.50 else "Medium" if p >= 0.25 else "Low"
            for p in probs
        ]
        return out
