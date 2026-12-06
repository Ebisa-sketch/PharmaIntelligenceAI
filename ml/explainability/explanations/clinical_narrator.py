"""Clinical natural-language explanation wrapper delegating to backend ExplainabilityEngine."""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Any, Dict

_BACKEND_DIR = str(Path(__file__).resolve().parent.parent.parent.parent / "backend")
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from app.ml.explainability import ExplainabilityEngine


class ClinicalExplanationNarrator:
    """Generates plain-language clinical explanations for forecast and stockout outputs."""

    @staticmethod
    def narrate_forecast(
        medicine_name: str,
        facility_name: str,
        forecast_result: Dict[str, Any],
        historical_mean: float,
    ) -> Dict[str, Any]:
        return ExplainabilityEngine.explain_forecast(
            medicine_name=medicine_name,
            facility_name=facility_name,
            forecast_result=forecast_result,
            historical_mean=historical_mean,
        )

    @staticmethod
    def narrate_stockout(
        facility_name: str,
        medicine_name: str,
        stockout_data: Dict[str, Any],
        safety_stock: float,
        lead_time_days: float,
    ) -> Dict[str, Any]:
        return ExplainabilityEngine.explain_stockout_risk(
            facility_name=facility_name,
            medicine_name=medicine_name,
            stockout_data=stockout_data,
            safety_stock=safety_stock,
            lead_time_days=lead_time_days,
        )
