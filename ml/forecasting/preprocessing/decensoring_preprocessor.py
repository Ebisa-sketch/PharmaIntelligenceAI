"""Stockout de-censoring and Syntetos-Boylan preprocessing for demand series."""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Any, Dict, List

_BACKEND_DIR = str(Path(__file__).resolve().parent.parent.parent.parent / "backend")
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from app.ml.decensoring import StockoutDecensoringTransformer
from app.ml.syntetos_boylan import SyntetosBoylanClassifier


class DecensoringPreprocessor:
    """Applies in-stock ratio adjustment and Syntetos-Boylan ADI/CV2 classification."""

    def __init__(self, default_operational_days: int = 30):
        self.transformer = StockoutDecensoringTransformer(default_operational_days=default_operational_days)

    def prepare(self, records: List[Dict[str, Any]]) -> Dict[str, Any]:
        adjusted = self.transformer.transform_series(records)
        series = [float(item.get("adjusted_consumption", 0.0) or 0.0) for item in adjusted]
        classification = SyntetosBoylanClassifier.classify(series)
        return {
            "adjusted_records": adjusted,
            "clean_series": series,
            "classification": classification,
        }
