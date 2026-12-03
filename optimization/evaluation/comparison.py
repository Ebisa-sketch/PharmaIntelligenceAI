"""Benchmark comparison between mathematical optimization policies and heuristic inventory baselines."""

from typing import Any, Dict

import pandas as pd


class PolicyComparator:
    """Compares optimization solver outputs against standard replenishment heuristics:
    - (s, S) continuous review policy
    - Fixed order quantity (EOQ)
    - Static safety stock heuristic
    """

    @staticmethod
    def compare_policies(
        baseline_results: Dict[str, Any],
        optimized_results: Dict[str, Any],
    ) -> pd.DataFrame:
        """Constructs benchmark comparison table.

        Args:
            baseline_results: Performance dictionary of standard business heuristic.
            optimized_results: Performance dictionary of MILP solver policy.

        Returns:
            pd.DataFrame comparing service levels, stockouts, expired inventory, and holding costs.
        """
        metrics = [
            "total_service_level",
            "total_stockout_events",
            "total_expired_units",
            "total_operational_cost",
        ]
        baselines = [float(baseline_results.get(m, 0.0)) for m in metrics]
        optimized = [float(optimized_results.get(m, 0.0)) for m in metrics]

        improvements = []
        for metric, base_val, opt_val in zip(metrics, baselines, optimized):
            if base_val == 0:
                improvements.append(0.0)
            elif metric == "total_service_level":
                # Higher service level is an improvement
                improvements.append(round(((opt_val - base_val) / base_val) * 100.0, 2))
            else:
                # Lower stockouts, expiries, and cost are improvements
                improvements.append(round(((base_val - opt_val) / base_val) * 100.0, 2))

        return pd.DataFrame(
            {
                "Metric": metrics,
                "Heuristic_Baseline": baselines,
                "Optimized_MILP": optimized,
                "Improvement_Pct": improvements,
            }
        )
