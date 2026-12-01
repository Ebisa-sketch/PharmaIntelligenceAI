"""Inference pipeline module for batch and real-time predictions."""

import sys
from pathlib import Path
from typing import Dict, Any, Optional
import pandas as pd
import numpy as np

# Ensure backend root is on sys.path
backend_path = str(Path(__file__).resolve().parent.parent.parent / "backend")
if backend_path not in sys.path:
    sys.path.insert(0, backend_path)

from app.ml.forecasting import DemandForecaster
from app.ml.stockout_classifier import StockoutRiskClassifier
from ml.common.config import MLConfig
from ml.common.logging import setup_logger

logger = setup_logger(__name__)


class InferencePipeline:
    """Orchestrates predictions from trained forecasting and risk models."""

    def __init__(self, config: Optional[MLConfig] = None):
        self.config = config or MLConfig()
        self.forecaster = DemandForecaster()
        self.stockout_classifier = StockoutRiskClassifier()

    def predict_demand(self, features: pd.DataFrame, model_artifact: Optional[Any] = None) -> pd.Series:
        """Generates future demand forecasts.

        Args:
            features: Input feature dataframe.
            model_artifact: Serialized forecasting model.

        Returns:
            pd.Series containing predicted demand values.
        """
        logger.info("Generating demand forecasts for %d records.", len(features))
        forecaster = model_artifact if isinstance(model_artifact, DemandForecaster) else self.forecaster

        predictions = []
        for _, row in features.iterrows():
            if "historical_demand" in row and isinstance(row["historical_demand"], (list, np.ndarray)) and len(row["historical_demand"]) > 0:
                fc = forecaster.croston_sba(list(row["historical_demand"]), horizon=1)
                predictions.append(fc[0] if fc else 0.0)
            elif "average_monthly_consumption" in row:
                predictions.append(round(float(row["average_monthly_consumption"]), 2))
            elif "demand" in row:
                predictions.append(round(float(row["demand"]), 2))
            else:
                predictions.append(25.0)

        return pd.Series(predictions, index=features.index, name="forecast_demand")

    def predict_stockout_risk(self, features: pd.DataFrame, model_artifact: Optional[Any] = None) -> pd.Series:
        """Predicts probability of stockout occurrence over lead time.

        Args:
            features: Input feature dataframe.
            model_artifact: Serialized stockout classification model.

        Returns:
            pd.Series with stockout probability scores.
        """
        logger.info("Calculating stockout probabilities for %d records.", len(features))
        classifier = model_artifact if isinstance(model_artifact, StockoutRiskClassifier) else self.stockout_classifier

        probs = []
        for idx, row in features.iterrows():
            usable_stock = float(row.get("usable_stock", row.get("current_stock", 50.0)))
            daily_cons = float(row.get("daily_consumption", row.get("average_monthly_consumption", 30.0) / 30.0))
            lead_time = float(row.get("lead_time_days", 30.0))
            safety_stock = float(row.get("minimum_stock_level", row.get("safety_stock", 15.0)))

            risk = classifier.predict_risk(
                facility_id=int(row.get("facility_id", 1)),
                facility_name=str(row.get("facility_name", f"Facility-{idx}")),
                medicine_id=int(row.get("medicine_id", 1)),
                medicine_name=str(row.get("medicine_name", f"Medicine-{idx}")),
                usable_stock=usable_stock,
                daily_consumption=daily_cons,
                lead_time_days=lead_time,
                safety_stock=safety_stock,
            )
            probs.append(round(risk["stockout_risk_score"], 4))

        return pd.Series(probs, index=features.index, name="stockout_probability")

    def run(self, features: pd.DataFrame) -> pd.DataFrame:
        """Executes full inference pipeline across models.

        Args:
            features: Dataframe containing operational features.

        Returns:
            Dataframe enriched with predictions.
        """
        result = features.copy()
        result["forecast_demand"] = self.predict_demand(features)
        result["stockout_probability"] = self.predict_stockout_risk(features)
        logger.info("Inference pipeline completed successfully.")
        return result

