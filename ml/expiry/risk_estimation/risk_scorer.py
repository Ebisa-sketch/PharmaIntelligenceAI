"""Batch expiry risk tier scorer for prioritizing FEFO dispensing and lateral transfers."""

from __future__ import annotations

from typing import Dict


def score_batch_expiry_risk(
    days_to_expiry: int,
    puse_units: float,
    unit_cost_etb: float = 0.0,
    critical_days: int = 90,
    warning_days: int = 180,
) -> Dict[str, object]:
    """Assigns severity tier and transfer priority score (0-100) for a medicine batch."""
    fvr = max(0.0, float(puse_units)) * max(0.0, float(unit_cost_etb))
    if days_to_expiry <= 0:
        return {"risk_level": "Critical", "priority_score": 100.0, "financial_value_at_risk_etb": round(fvr, 2)}

    if puse_units <= 0:
        tier = "Low"
        score = max(0.0, min(25.0, (critical_days / max(1, days_to_expiry)) * 10.0))
    elif days_to_expiry < critical_days:
        tier = "Critical"
        score = min(100.0, 75.0 + (critical_days - days_to_expiry) / critical_days * 25.0)
    elif days_to_expiry < warning_days:
        tier = "High"
        score = 50.0 + (warning_days - days_to_expiry) / max(1, warning_days - critical_days) * 24.0
    else:
        tier = "Medium"
        score = 30.0

    return {
        "risk_level": tier,
        "priority_score": round(score, 2),
        "financial_value_at_risk_etb": round(fvr, 2),
    }
