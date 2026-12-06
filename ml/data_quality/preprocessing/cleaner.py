"""Preprocessing utilities for cleaning ERP and bin-card pharmaceutical logs."""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Any, Dict, List
import pandas as pd

_BACKEND_DIR = str(Path(__file__).resolve().parent.parent.parent.parent / "backend")
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from app.ml.decensoring import StockoutDecensoringTransformer


def clean_inventory_records(df: pd.DataFrame) -> pd.DataFrame:
    """Standardizes string codes, parses dates, deduplicates exact rows, and clips invalid negatives."""
    cleaned = df.copy()
    for code_col in ("facility_code", "medicine_code", "batch_number"):
        if code_col in cleaned.columns:
            cleaned[code_col] = cleaned[code_col].astype(str).str.strip().str.upper()

    for date_col in ("transaction_date", "expiry_date", "manufacturing_date"):
        if date_col in cleaned.columns:
            cleaned[date_col] = pd.to_datetime(cleaned[date_col], errors="coerce")

    for qty_col in ("current_stock", "usable_stock", "quantity_remaining"):
        if qty_col in cleaned.columns:
            cleaned[qty_col] = pd.to_numeric(cleaned[qty_col], errors="coerce").fillna(0.0).clip(lower=0.0)

    return cleaned.drop_duplicates().reset_index(drop=True)


def decensor_consumption_series(records: List[Dict[str, Any]], rolling_window: int = 6) -> List[Dict[str, Any]]:
    """Delegates demand de-censoring to StockoutDecensoringTransformer."""
    transformer = StockoutDecensoringTransformer()
    return transformer.transform_series(records, rolling_window=rolling_window)
