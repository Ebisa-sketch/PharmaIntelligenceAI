"""Bin-card ledger reconciliation checks for stock receipts, issues, and adjustments."""

from __future__ import annotations

from typing import Dict


def reconcile_bin_card(
    opening_stock: float,
    receipts: float,
    issues: float,
    adjustments: float,
    reported_closing: float,
    tolerance: float = 1e-3,
) -> Dict[str, object]:
    """Evaluates: Closing = Opening + Receipts - Issues + Adjustments."""
    expected_closing = float(opening_stock) + float(receipts) - float(issues) + float(adjustments)
    discrepancy = float(reported_closing) - expected_closing
    return {
        "expected_closing": round(expected_closing, 4),
        "reported_closing": round(float(reported_closing), 4),
        "discrepancy": round(discrepancy, 4),
        "is_reconciled": abs(discrepancy) <= tolerance,
    }
