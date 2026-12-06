"""Feature extraction for early-warning pharmaceutical stockout risk modeling."""

from __future__ import annotations

from typing import List
import pandas as pd

STOCKOUT_FEATURES: List[str] = [
    "dsr_lead_ratio",
    "safety_buffer_ratio",
    "dsr_days",
    "p90_mean_ratio",
    "demand_cv",
    "hist_stockout_rate",
]


class StockoutFeatureExtractor:
    """Builds standardized 6-feature risk vectors aligned with StockoutRiskClassifier."""

    @staticmethod
    def transform(df: pd.DataFrame) -> pd.DataFrame:
        stock = pd.to_numeric(df["usable_stock"], errors="coerce").fillna(0.0).clip(lower=0.0)
        daily = pd.to_numeric(df["daily_consumption"], errors="coerce").fillna(0.05).clip(lower=0.01)
        lead = pd.to_numeric(df.get("lead_time_days", 30.0), errors="coerce").fillna(30.0).clip(lower=1.0)
        safety = pd.to_numeric(df.get("safety_stock", 1.0), errors="coerce").fillna(1.0).clip(lower=1.0)
        demand_cv = pd.to_numeric(df.get("demand_cv", 0.25), errors="coerce").fillna(0.25).clip(lower=0.0)
        p90_ratio = pd.to_numeric(df.get("p90_mean_ratio", 1.0 + 1.28 * demand_cv), errors="coerce").fillna(1.25)
        hist_rate = pd.to_numeric(df.get("hist_stockout_rate", 0.0), errors="coerce").fillna(0.0).clip(0.0, 1.0)

        dsr_days = stock / daily
        return pd.DataFrame(
            {
                "dsr_lead_ratio": (dsr_days / lead).round(4),
                "safety_buffer_ratio": ((stock - safety) / safety).round(4),
                "dsr_days": dsr_days.round(2),
                "p90_mean_ratio": p90_ratio.round(4),
                "demand_cv": demand_cv.round(4),
                "hist_stockout_rate": hist_rate.round(4),
            },
            index=df.index,
        )
