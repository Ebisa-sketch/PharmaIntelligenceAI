"""Calibrated stockout classification wrapper aligning ml/ with backend StockoutRiskClassifier."""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Any, Dict, Optional
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier

_BACKEND_DIR = str(Path(__file__).resolve().parent.parent.parent.parent / "backend")
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from app.ml.stockout_classifier import StockoutRiskClassifier
from ml.stockout.feature_engineering.risk_features import STOCKOUT_FEATURES


class StockoutClassifierModel:
    """Thin wrapper over StockoutRiskClassifier supporting tabular batch training and scoring."""

    def __init__(self, artifact_path: Optional[Path] = None):
        self.backend_clf = StockoutRiskClassifier(artifact_path=artifact_path)

    def fit(self, X: pd.DataFrame, y: pd.Series) -> "StockoutClassifierModel":
        clf = RandomForestClassifier(n_estimators=100, max_depth=5, random_state=42)
        clf.fit(X[STOCKOUT_FEATURES].fillna(0.0).to_numpy(), np.asarray(y, dtype=int))
        self.backend_clf.model = clf
        self.backend_clf._is_trained = True
        return self

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        return self.backend_clf.model.predict_proba(X[STOCKOUT_FEATURES].fillna(0.0).to_numpy())[:, 1]

    def predict_single(self, **kwargs: Any) -> Dict[str, Any]:
        return self.backend_clf.predict_risk(**kwargs)
