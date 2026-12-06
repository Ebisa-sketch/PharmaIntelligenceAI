"""Remaining Shelf Life (RSL) and Projected Unused Stock at Expiry (PUSE) calculations."""

from __future__ import annotations

from datetime import date
from typing import Dict, Optional


def remaining_shelf_life_days(expiry_date: date | str, reference_date: Optional[date] = None) -> int:
    """Returns signed integer days remaining until expiration."""
    ref = reference_date or date.today()
    exp = date.fromisoformat(expiry_date) if isinstance(expiry_date, str) else expiry_date
    return (exp - ref).days


def calculate_batch_puse(
    quantity_remaining: float,
    cumulative_queue_stock: float,
    daily_consumption_rate: float,
    days_to_expiry: int,
    unit_cost_etb: float = 0.0,
) -> Dict[str, float]:
    """Computes Projected Unused Stock at Expiry: PUSE = max(0, min(Q_k, S_k - D_k))."""
    qty = max(0.0, float(quantity_remaining))
    if days_to_expiry <= 0:
        puse = qty
    else:
        projected_demand = max(0.001, float(daily_consumption_rate)) * days_to_expiry
        puse = max(0.0, min(qty, float(cumulative_queue_stock) - projected_demand))

    fvr = puse * max(0.0, float(unit_cost_etb))
    return {
        "puse_units": round(puse, 2),
        "financial_value_at_risk_etb": round(fvr, 2),
        "utilization_ratio": round(1.0 - (puse / qty), 4) if qty > 0 else 1.0,
    }
