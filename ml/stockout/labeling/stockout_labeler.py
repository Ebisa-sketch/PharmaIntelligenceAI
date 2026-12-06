"""Stockout event labeling helpers derived from inventory cover and depletion thresholds."""

from __future__ import annotations

import pandas as pd


def label_stockout_events(
    df: pd.DataFrame,
    usable_stock_col: str = "usable_stock",
    safety_stock_col: str = "safety_stock",
    daily_consumption_col: str = "daily_consumption",
    lead_time_col: str = "lead_time_days",
    stockout_days_col: str = "stockout_days",
) -> pd.Series:
    """Generates binary stockout risk labels (1 = breach/shortage before lead time, 0 = covered)."""
    stock = pd.to_numeric(df[usable_stock_col], errors="coerce").fillna(0.0)
    safety = pd.to_numeric(df.get(safety_stock_col, 0.0), errors="coerce").fillna(0.0)
    daily = pd.to_numeric(df[daily_consumption_col], errors="coerce").fillna(0.0).clip(lower=0.01)
    lead = pd.to_numeric(df.get(lead_time_col, 30.0), errors="coerce").fillna(30.0)
    dsr = stock / daily

    if stockout_days_col in df.columns:
        so_days = pd.to_numeric(df[stockout_days_col], errors="coerce").fillna(0.0)
        labels = (so_days > 0) | (stock <= safety) | (dsr < lead)
    else:
        labels = (stock <= safety) | (dsr < lead)
    return labels.astype(int)
