"""5-Dimensional Data Quality Index (DQI) evaluation engine."""

from __future__ import annotations

from typing import Dict
import pandas as pd

DEFAULT_DQI_WEIGHTS: Dict[str, float] = {
    "completeness": 0.25,
    "consistency": 0.20,
    "plausibility": 0.20,
    "expiry_validity": 0.20,
    "uniqueness": 0.15,
}


def evaluate_dqi(df: pd.DataFrame, weights: Dict[str, float] | None = None) -> Dict[str, object]:
    """Computes weighted 5D Data Quality Index (0-100 scale) and quality grade."""
    w = weights or DEFAULT_DQI_WEIGHTS
    if df.empty:
        return {"overall_dqi": 0.0, "grade": "Grade D", "dimensions": {k: 0.0 for k in w}}

    completeness = float(df.notna().mean().mean() * 100.0)

    numeric_df = df.select_dtypes(include=["number"])
    if not numeric_df.empty:
        plausibility = float((numeric_df >= 0).mean().mean() * 100.0)
    else:
        plausibility = 100.0

    if {"usable_stock", "current_stock"}.issubset(df.columns):
        consistency = float((df["usable_stock"] <= df["current_stock"]).mean() * 100.0)
    else:
        consistency = 100.0

    if "expiry_date" in df.columns:
        parsed_exp = pd.to_datetime(df["expiry_date"], errors="coerce")
        expiry_validity = float(parsed_exp.notna().mean() * 100.0)
    else:
        expiry_validity = 100.0

    uniqueness = float((len(df.drop_duplicates()) / len(df)) * 100.0)

    dims = {
        "completeness": round(completeness, 2),
        "consistency": round(consistency, 2),
        "plausibility": round(plausibility, 2),
        "expiry_validity": round(expiry_validity, 2),
        "uniqueness": round(uniqueness, 2),
    }
    overall = round(sum(dims[k] * w[k] for k in DEFAULT_DQI_WEIGHTS), 2)
    grade = "Grade A" if overall >= 90 else "Grade B" if overall >= 75 else "Grade C" if overall >= 60 else "Grade D"
    return {"overall_dqi": overall, "grade": grade, "dimensions": dims}
