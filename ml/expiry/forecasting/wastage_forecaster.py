"""Monthly wastage hazard forecasting over batch shelf-life queues."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from ml.expiry.calculations.shelf_life import calculate_batch_puse, remaining_shelf_life_days


class WastageForecaster:
    """Projects cumulative expiring units and ETB value over upcoming horizon months."""

    def forecast_wastage(
        self,
        batches: List[Dict[str, Any]],
        daily_consumption_rate: float,
        horizon_months: int = 6,
        today: Optional[date] = None,
    ) -> Dict[str, Any]:
        ref_date = today or date.today()
        cutoff = ref_date + timedelta(days=30 * horizon_months)
        active = sorted(
            [b for b in batches if b.get("status", "Active") == "Active" and b.get("quantity_remaining", 0) > 0],
            key=lambda b: b["expiry_date"],
        )

        cumulative_stock = 0.0
        total_puse = 0.0
        total_etb = 0.0
        at_risk_batches: List[Dict[str, Any]] = []

        for b in active:
            exp = b["expiry_date"]
            exp_date = date.fromisoformat(exp) if isinstance(exp, str) else exp
            qty = float(b.get("quantity_remaining", 0.0))
            cumulative_stock += qty
            if exp_date > cutoff:
                continue

            days_left = remaining_shelf_life_days(exp_date, ref_date)
            metrics = calculate_batch_puse(
                quantity_remaining=qty,
                cumulative_queue_stock=cumulative_stock,
                daily_consumption_rate=daily_consumption_rate,
                days_to_expiry=days_left,
                unit_cost_etb=float(b.get("unit_cost_etb", 0.0)),
            )
            if metrics["puse_units"] > 0:
                total_puse += metrics["puse_units"]
                total_etb += metrics["financial_value_at_risk_etb"]
                at_risk_batches.append({"batch_number": b.get("batch_number"), "days_to_expiry": days_left, **metrics})

        return {
            "horizon_months": horizon_months,
            "projected_waste_units": round(total_puse, 2),
            "projected_waste_etb": round(total_etb, 2),
            "at_risk_batches": at_risk_batches,
        }
