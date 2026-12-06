"""Forecast inference engine supporting saved joblib artifacts and adaptive series fallback."""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Any, Dict, List, Optional
import joblib
import pandas as pd

_BACKEND_DIR = str(Path(__file__).resolve().parent.parent.parent.parent / "backend")
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from app.ml.forecasting import DemandForecaster


class ForecastPredictor:
    """Serves demand forecasts and uncertainty bounds from saved models or DemandForecaster."""

    def __init__(self, artifact_path: Optional[Path] = None):
        self.artifact = joblib.load(artifact_path) if artifact_path and artifact_path.exists() else None
        self.fallback = DemandForecaster()

    def predict_tabular(self, features: pd.DataFrame) -> List[float]:
        if self.artifact is not None:
            preds = self.artifact.predict(features)
            return [round(max(0.0, float(v)), 2) for v in preds]
        return [round(float(v), 2) for v in features.mean(axis=1)]

    def predict_series(self, series: List[float], horizon: int = 3) -> Dict[str, Any]:
        return self.fallback.forecast(historical_series=series, horizon=horizon)
