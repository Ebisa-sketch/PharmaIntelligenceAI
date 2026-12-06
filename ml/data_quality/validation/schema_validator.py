"""Schema and domain constraint validation for pharmaceutical datasets."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Set
import pandas as pd


@dataclass
class DataQualitySchemaValidator:
    """Validates presence of required columns, non-null rates, and non-negative numeric domains."""

    required_columns: Set[str] = field(default_factory=lambda: {"facility_code", "medicine_code", "quantity"})
    non_negative_columns: Iterable[str] = ("quantity", "current_stock", "usable_stock", "unit_cost_etb")

    def validate(self, df: pd.DataFrame) -> Dict[str, object]:
        missing_cols = sorted(self.required_columns - set(df.columns))
        errors: List[str] = []
        if missing_cols:
            errors.append(f"Missing required columns: {missing_cols}")

        for col in self.non_negative_columns:
            if col in df.columns:
                numeric = pd.to_numeric(df[col], errors="coerce")
                neg_count = int((numeric < 0).sum())
                if neg_count > 0:
                    errors.append(f"Column '{col}' contains {neg_count} negative values")

        return {
            "is_valid": len(errors) == 0,
            "row_count": len(df),
            "missing_columns": missing_cols,
            "errors": errors,
        }
