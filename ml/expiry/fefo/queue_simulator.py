"""FEFO vs FIFO batch depletion queue simulator."""

from __future__ import annotations

from datetime import date
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

_BACKEND_DIR = str(Path(__file__).resolve().parent.parent.parent.parent / "backend")
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from app.ml.expiry_simulator import FEFOExpirySimulator
from ml.expiry.calculations.shelf_life import calculate_batch_puse, remaining_shelf_life_days


class FEFOQueueComparator:
    """Simulates FEFO priority depletion and compares wastage against FIFO baseline."""

    def __init__(self, critical_days: int = 90, warning_days: int = 180):
        self.simulator = FEFOExpirySimulator(
            critical_days_threshold=critical_days,
            warning_days_threshold=warning_days,
        )

    def simulate_fefo(
        self,
        batches: List[Dict[str, Any]],
        daily_consumption_rate: float,
        facility_id: int = 1,
        facility_name: str = "Facility",
        medicine_id: int = 1,
        medicine_name: str = "Medicine",
        today: Optional[date] = None,
    ) -> List[Dict[str, Any]]:
        return self.simulator.simulate_batches(
            facility_id=facility_id,
            facility_name=facility_name,
            medicine_id=medicine_id,
            medicine_name=medicine_name,
            batches=batches,
            daily_consumption_rate=daily_consumption_rate,
            today=today,
        )

    def compare_with_fifo(
        self,
        batches: List[Dict[str, Any]],
        daily_consumption_rate: float,
        today: Optional[date] = None,
    ) -> Dict[str, float]:
        ref_date = today or date.today()
        fefo_rows = self.simulate_fefo(batches, daily_consumption_rate, today=ref_date)

        # Simulate FIFO depletion without expiry sorting
        fifo_ordered = sorted(
            [b for b in batches if b.get("status", "Active") == "Active" and b.get("quantity_remaining", 0) > 0],
            key=lambda b: b.get("manufacturing_date") or b["expiry_date"],
        )
        cum_fifo_stock = 0.0
        fifo_waste = 0.0
        fifo_value = 0.0
        for b in fifo_ordered:
            qty = float(b.get("quantity_remaining", 0.0))
            cum_fifo_stock += qty
            days_left = remaining_shelf_life_days(b["expiry_date"], ref_date)
            metrics = calculate_batch_puse(
                quantity_remaining=qty,
                cumulative_queue_stock=cum_fifo_stock,
                daily_consumption_rate=daily_consumption_rate,
                days_to_expiry=days_left,
                unit_cost_etb=float(b.get("unit_cost_etb", 0.0)),
            )
            fifo_waste += metrics["puse_units"]
            fifo_value += metrics["financial_value_at_risk_etb"]

        fefo_waste = sum(r["quantity_at_risk"] for r in fefo_rows)
        fefo_value = sum(r["estimated_loss_etb"] for r in fefo_rows)
        return {
            "fefo_wastage_units": round(fefo_waste, 2),
            "fifo_wastage_units": round(fifo_waste, 2),
            "units_saved_by_fefo": round(max(0.0, fifo_waste - fefo_waste), 2),
            "etb_saved_by_fefo": round(max(0.0, fifo_value - fefo_value), 2),
        }
