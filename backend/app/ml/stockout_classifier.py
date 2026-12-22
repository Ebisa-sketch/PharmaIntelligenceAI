"""
Stockout Risk Intelligence Classifier for PharmaIntelligence AI

Implements probabilistic classification of medicine stockouts over 30/60-day horizons.
Features:
- DSR / Lead Time coverage ratio
- Safety Stock buffer ratio: (Usable Stock - SS) / SS
- Demand volatility ratio: P90 / Mean
- Historical demand CV
- Historical stockout frequency

Reference: docs/06-ai-documentation/stockout-risk-methodology.md
"""

from datetime import date, timedelta
import json
import math
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional
import joblib
import numpy as np
from sklearn.ensemble import RandomForestClassifier

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent.parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from ml.explainability.shap.tree_attribution import TreeAttributionExplainer

STOCKOUT_FEATURE_NAMES: List[str] = [
    "dsr_lead_ratio",
    "safety_buffer_ratio",
    "dsr_days",
    "p90_mean_ratio",
    "demand_cv",
    "hist_stockout_rate",
]


DEFAULT_STOCKOUT_ARTIFACT = (
    Path(__file__).resolve().parent.parent.parent.parent
    / "models"
    / "artifacts"
    / "stockout"
    / "stockout_classifier.joblib"
)


class StockoutRiskClassifier:
    def __init__(self, artifact_path: Optional[Path] = None):
        self.artifact_path = artifact_path or DEFAULT_STOCKOUT_ARTIFACT
        self.model = RandomForestClassifier(
            n_estimators=50, max_depth=5, random_state=42
        )
        self._is_trained = False
        self.loaded_from_artifact = False
        self.artifact_metadata: Dict[str, Any] = {}
        self._background_X = np.array([
            [0.2, -0.8, 5.0, 1.8, 0.6, 0.4],
            [0.4, -0.5, 10.0, 1.5, 0.4, 0.3],
            [0.7, -0.1, 18.0, 1.3, 0.3, 0.2],
            [1.0, 0.2, 28.0, 1.2, 0.2, 0.1],
            [1.5, 0.8, 45.0, 1.1, 0.15, 0.0],
            [2.5, 1.5, 75.0, 1.05, 0.10, 0.0],
        ])
        if not self._load_artifact():
            self._bootstrap_model()
        self.explainer = TreeAttributionExplainer(
            self.model, self._background_X, STOCKOUT_FEATURE_NAMES
        )

    def _load_artifact(self) -> bool:
        """Loads persisted dataset-trained classifier artifact if compatible (6 features)."""
        if not self.artifact_path.exists():
            return False
        try:
            loaded = joblib.load(self.artifact_path)
            if getattr(loaded, "n_features_in_", None) == 6 and hasattr(loaded, "predict_proba"):
                self.model = loaded
                self._is_trained = True
                self.loaded_from_artifact = True
                meta_path = self.artifact_path.parent / "stockout_metadata.json"
                if meta_path.exists():
                    try:
                        self.artifact_metadata = json.loads(meta_path.read_text(encoding="utf-8"))
                    except Exception:
                        self.artifact_metadata = {}
                return True
        except Exception:
            return False
        return False

    def _bootstrap_model(self):
        """Pre-fits model on synthetic operational scenarios so it can predict immediately."""
        # Feature columns: [dsr_lead_ratio, safety_buffer_ratio, dsr_days, p90_mean_ratio, demand_cv, hist_stockout_rate]
        # Synthetic domain boundary patterns:
        X_train = np.array([
            [0.2, -0.8, 5.0, 1.8, 0.6, 0.4],   # Immediate stockout danger
            [0.4, -0.5, 10.0, 1.5, 0.4, 0.3],  # High danger
            [0.7, -0.1, 18.0, 1.3, 0.3, 0.2],  # Moderate danger
            [1.0, 0.2, 28.0, 1.2, 0.2, 0.1],   # Low-medium risk
            [1.5, 0.8, 45.0, 1.1, 0.15, 0.0],  # Safe
            [2.5, 1.5, 75.0, 1.05, 0.10, 0.0], # Very safe
            [0.1, -1.0, 2.0, 2.0, 0.7, 0.5],   # Critical
            [0.9, 0.0, 25.0, 1.4, 0.35, 0.1],  # Warning
            [1.8, 1.0, 50.0, 1.1, 0.12, 0.0],  # Safe
            [0.3, -0.6, 8.0, 1.6, 0.5, 0.35],  # High
        ])
        y_train = np.array([1, 1, 1, 0, 0, 0, 1, 0, 0, 1])
        self.model.fit(X_train, y_train)
        self._is_trained = True

    @staticmethod
    def _clean_float(value: Optional[float], default: float = 0.0, minimum: float = 0.0) -> float:
        try:
            numeric = float(value) if value is not None else default
        except (TypeError, ValueError):
            numeric = default
        if not math.isfinite(numeric):
            numeric = default
        return max(minimum, numeric)

    def extract_features(
        self,
        usable_stock: float,
        daily_consumption: float,
        lead_time_days: float,
        safety_stock: float,
        p90_demand: Optional[float] = None,
        demand_cv: Optional[float] = None,
        historical_stockouts: int = 0,
    ) -> np.ndarray:
        """Extracts sanitized, normalized feature vector for classification."""
        safe_stock = self._clean_float(usable_stock, default=0.0, minimum=0.0)
        daily_rate = self._clean_float(daily_consumption, default=0.01, minimum=0.01)
        lead_time = self._clean_float(lead_time_days, default=14.0, minimum=1.0)
        ss = self._clean_float(safety_stock, default=1.0, minimum=1.0)

        # Days of Stock Remaining (DSR)
        dsr = safe_stock / daily_rate
        dsr_lead_ratio = dsr / lead_time
        safety_buffer_ratio = (safe_stock - ss) / ss

        mean_monthly = daily_rate * 30.0
        p90 = self._clean_float(p90_demand, default=mean_monthly * 1.3, minimum=0.0)
        p90_mean_ratio = p90 / max(1.0, mean_monthly)

        cv = self._clean_float(demand_cv, default=0.25, minimum=0.0)
        hist_stockout_rate = min(1.0, max(0, int(historical_stockouts)) / 12.0)

        return np.array([
            dsr_lead_ratio,
            safety_buffer_ratio,
            dsr,
            p90_mean_ratio,
            cv,
            hist_stockout_rate,
        ])

    def predict_risk(
        self,
        facility_id: int,
        facility_name: str,
        medicine_id: int,
        medicine_name: str,
        usable_stock: float,
        daily_consumption: float,
        lead_time_days: float,
        safety_stock: float,
        p90_demand: Optional[float] = None,
        demand_cv: Optional[float] = None,
        historical_stockouts: int = 0,
    ) -> Dict[str, Any]:
        """
        Predicts stockout probability and operational risk level.
        """
        safe_stock = self._clean_float(usable_stock, default=0.0, minimum=0.0)
        daily_rate = self._clean_float(daily_consumption, default=0.01, minimum=0.01)
        lead_time = self._clean_float(lead_time_days, default=14.0, minimum=1.0)
        ss = self._clean_float(safety_stock, default=1.0, minimum=1.0)
        safe_p90 = self._clean_float(p90_demand, default=0.0, minimum=0.0) if p90_demand is not None else None

        features = self.extract_features(
            usable_stock=safe_stock,
            daily_consumption=daily_rate,
            lead_time_days=lead_time,
            safety_stock=ss,
            p90_demand=safe_p90,
            demand_cv=demand_cv,
            historical_stockouts=historical_stockouts,
        )

        days_remaining = max(0.0, safe_stock / daily_rate)

        # Predict ML probability & model feature attributions
        probs = self.model.predict_proba([features])[0]
        ml_prob = float(probs[1]) if len(probs) > 1 else 0.0
        explanation_result = self.explainer.explain_instance(features)
        model_attributions = explanation_result.get("attributions", [])

        # Calibrate ML probability against deterministic Days of Stock Remaining (DSR) bands
        if safe_stock <= 0:
            calibrated_prob = 1.0
            risk_level = "Critical"
            action = "Stockout active. Issue immediate emergency order or inter-facility transfer."
        elif days_remaining < (lead_time * 0.5):
            floor_prob = 0.75 + 0.20 * (1.0 - days_remaining / max(1.0, lead_time * 0.5))
            calibrated_prob = max(floor_prob, ml_prob)
            risk_level = "Critical"
            action = "High stockout danger. Expedite procurement and prepare lateral transfer requisition."
        elif days_remaining < lead_time:
            calibrated_prob = max(0.45, min(0.74, ml_prob)) if ml_prob >= 0.45 else 0.45 + 0.25 * (1.0 - days_remaining / max(1.0, lead_time))
            risk_level = "High"
            action = "Reorder point reached. Initiate standard replenishment requisition."
        elif days_remaining < (lead_time * 1.5):
            calibrated_prob = max(0.20, min(0.44, ml_prob))
            risk_level = "Medium"
            action = "Inventory adequate but within safety buffer. Monitor weekly consumption."
        else:
            calibrated_prob = min(0.15, ml_prob)
            risk_level = "Low"
            action = "Stock levels secure. Continue routine distribution schedule."

        # Compute estimated stockout date
        stockout_date = None
        if days_remaining < 365:
            stockout_date = date.today() + timedelta(days=int(days_remaining))

        # Identify key drivers
        key_drivers = []
        if safe_stock <= 0:
            key_drivers.append("Physical stock exhausted (0 units on hand)")
        if days_remaining < lead_time:
            key_drivers.append(f"Stock coverage ({round(days_remaining, 1)}d) is below supplier lead time ({int(lead_time)}d)")
        if safe_stock < ss:
            key_drivers.append("Usable inventory has breached the minimum safety stock threshold")
        if (safe_p90 or 0.0) > (daily_rate * 35.0):
            key_drivers.append("Elevated demand volatility (P90 spike risk)")
        if not key_drivers:
            key_drivers.append("Stable consumption within acceptable safety stock margins")

        cal_meta = (self.artifact_metadata or {}).get("calibration", {})
        return {
            "facility_id": facility_id,
            "facility_name": facility_name,
            "medicine_id": medicine_id,
            "medicine_name": medicine_name,
            "current_stock": round(safe_stock, 2),
            "projected_daily_consumption": round(daily_rate, 2),
            "days_until_stockout": round(days_remaining, 1),
            "stockout_risk_score": round(calibrated_prob, 2),
            "decision_threshold": float(cal_meta.get("optimal_threshold", 0.5)),
            "calibration_method": cal_meta.get("method", "uncalibrated"),
            "risk_level": risk_level,
            "estimated_stockout_date": stockout_date,
            "key_drivers": key_drivers,
            "feature_attributions": model_attributions,
            "recommended_action": action,
            "model_provenance": {
                "model_source": "dataset_artifact" if self.loaded_from_artifact else "synthetic_bootstrap",
                "dataset_source": self.artifact_metadata.get(
                    "dataset_source", "Synthetic operational calibration scenarios"
                ),
                "trained_at_utc": self.artifact_metadata.get("trained_at_utc"),
                "advisory_notice": (
                    "Advisory decision-support estimate trained on synthetic/benchmark data; "
                    "human pharmacist verification required before operational action."
                ),
            },
        }

