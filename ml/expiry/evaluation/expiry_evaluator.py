"""Evaluates wastage salvage rate and financial preservation from FEFO & redistribution."""

from __future__ import annotations

from typing import Dict


def evaluate_fefo_wastage_reduction(
    baseline_waste_units: float,
    post_intervention_waste_units: float,
    baseline_waste_etb: float,
    post_intervention_waste_etb: float,
) -> Dict[str, float]:
    """Computes unit and financial wastage reduction percentage achieved by FEFO/redistribution."""
    units_saved = max(0.0, float(baseline_waste_units) - float(post_intervention_waste_units))
    etb_saved = max(0.0, float(baseline_waste_etb) - float(post_intervention_waste_etb))
    unit_reduction_pct = (units_saved / baseline_waste_units * 100.0) if baseline_waste_units > 0 else 0.0
    etb_reduction_pct = (etb_saved / baseline_waste_etb * 100.0) if baseline_waste_etb > 0 else 0.0
    return {
        "units_saved": round(units_saved, 2),
        "etb_saved": round(etb_saved, 2),
        "unit_reduction_pct": round(unit_reduction_pct, 2),
        "etb_reduction_pct": round(etb_reduction_pct, 2),
    }
