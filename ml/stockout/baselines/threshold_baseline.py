"""Deterministic rule-based stockout risk baseline (DSR vs Lead Time)."""

from __future__ import annotations

import pandas as pd


class RuleBasedStockoutBaseline:
    """Heuristic benchmark flagging risk when Days of Stock Remaining falls below lead time."""

    def __init__(self, critical_dsr_days: float = 7.0):
        self.critical_dsr_days = critical_dsr_days

    def predict_proba(self, df: pd.DataFrame) -> pd.Series:
        dsr = pd.to_numeric(df["dsr_days"], errors="coerce").fillna(0.0)
        lead_ratio = pd.to_numeric(df["dsr_lead_ratio"], errors="coerce").fillna(1.0)
        probs = (1.0 - (lead_ratio / 1.5)).clip(0.02, 0.98)
        probs = probs.where(dsr >= self.critical_dsr_days, 0.95)
        return probs.round(4)
