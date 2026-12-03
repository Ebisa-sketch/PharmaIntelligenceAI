"""Discrete-event and rolling-horizon inventory simulation engine."""

from collections import deque
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple, Union

from optimization.models.objective_functions import CostCoefficients


PolicyType = Union[Dict[str, Any], Callable[[str, int, float, float, List[float]], float], None]


class PolicySimulator:
    """Simulates daily FEFO inventory execution under stochastic demand and lead times."""

    def __init__(
        self,
        planning_horizon_days: int = 90,
        default_shelf_life_days: int = 60,
        lead_time_days: int = 7,
        costs: Optional[CostCoefficients] = None,
    ):
        self.planning_horizon_days = max(1, int(planning_horizon_days))
        self.default_shelf_life_days = max(1, int(default_shelf_life_days))
        self.lead_time_days = max(0, int(lead_time_days))
        self.costs = costs or CostCoefficients()

    def _resolve_sku_param(
        self,
        policy: Dict[str, Any],
        key: str,
        sku: str,
        default_value: float,
    ) -> float:
        raw = policy.get(key, default_value)
        if isinstance(raw, dict):
            return float(raw.get(sku, default_value))
        return float(raw)

    def run_simulation(
        self,
        initial_inventory: Dict[str, float],
        demand_samples: Dict[str, List[float]],
        replenishment_policy: PolicyType = None,
    ) -> Dict[str, Any]:
        """Simulates daily FEFO stock levels, stockouts, expiries, and total cost.

        Args:
            initial_inventory: Initial inventory quantities per SKU.
            demand_samples: Daily realized demand sequences per SKU.
            replenishment_policy: Policy dict (``reorder_point``, ``order_up_to``,
                ``lead_time_days``, ``shelf_life_days``), a callable policy
                ``(sku, day, on_hand, in_transit, history) -> order_qty``, or ``None``.

        Returns:
            Dict containing ``total_service_level``, ``total_stockout_events``,
            ``total_unmet_units``, ``total_expired_units``, ``total_operational_cost``,
            ``cost_breakdown``, and ``daily_trajectories``.
        """
        skus = sorted(set(initial_inventory.keys()) | set(demand_samples.keys()))
        if not skus:
            return {
                "total_service_level": 1.0,
                "total_stockout_events": 0,
                "total_unmet_units": 0.0,
                "total_expired_units": 0.0,
                "total_operational_cost": 0.0,
                "cost_breakdown": {
                    "holding": 0.0,
                    "stockout": 0.0,
                    "disposal": 0.0,
                    "ordering": 0.0,
                },
                "daily_trajectories": {},
                "horizon_days_simulated": 0,
            }

        policy_cfg = replenishment_policy if isinstance(replenishment_policy, dict) else {}
        policy_fn = replenishment_policy if callable(replenishment_policy) else None

        total_demand = 0.0
        total_satisfied = 0.0
        total_stockout_events = 0
        total_unmet_units = 0.0
        total_expired_units = 0.0

        holding_cost = 0.0
        stockout_cost = 0.0
        disposal_cost = 0.0
        ordering_cost = 0.0
        trajectories: Dict[str, List[Dict[str, float]]] = {}
        max_days_observed = 0

        for sku in skus:
            seq = demand_samples.get(sku, [])
            days_to_run = min(self.planning_horizon_days, len(seq)) if seq else self.planning_horizon_days
            max_days_observed = max(max_days_observed, days_to_run)

            shelf_life = max(
                1,
                int(self._resolve_sku_param(policy_cfg, "shelf_life_days", sku, self.default_shelf_life_days)),
            )
            lead_time = max(
                0,
                int(self._resolve_sku_param(policy_cfg, "lead_time_days", sku, self.lead_time_days)),
            )
            reorder_point = self._resolve_sku_param(policy_cfg, "reorder_point", sku, 0.0)
            order_up_to = self._resolve_sku_param(policy_cfg, "order_up_to", sku, 0.0)

            start_qty = max(0.0, float(initial_inventory.get(sku, 0.0)))
            lots: Deque[Tuple[float, int]] = deque()
            if start_qty > 0:
                lots.append((start_qty, shelf_life))

            # (arrival_day, qty)
            in_transit_orders: List[Tuple[int, float]] = []
            sku_traj: List[Dict[str, float]] = []
            demand_history: List[float] = []

            for day in range(days_to_run):
                # 1. Receive deliveries arriving today
                arriving_today = sum(qty for arr_day, qty in in_transit_orders if arr_day == day)
                if arriving_today > 0:
                    lots.append((arriving_today, day + shelf_life))
                in_transit_orders = [(arr_day, qty) for arr_day, qty in in_transit_orders if arr_day > day]

                # 2. Discard expired FEFO lots before dispensing
                expired_today = 0.0
                active_lots: Deque[Tuple[float, int]] = deque()
                for qty, exp_day in lots:
                    if exp_day <= day:
                        expired_today += qty
                    elif qty > 0:
                        active_lots.append((qty, exp_day))
                lots = active_lots

                if expired_today > 0:
                    total_expired_units += expired_today
                    disposal_cost += expired_today * self.costs.disposal_cost_per_unit

                # 3. Satisfy demand using FEFO (earliest expiry first)
                demand = max(0.0, float(seq[day])) if day < len(seq) else 0.0
                demand_history.append(demand)
                total_demand += demand

                remaining_demand = demand
                lots = deque(sorted(lots, key=lambda item: item[1]))
                updated_lots: Deque[Tuple[float, int]] = deque()
                for qty, exp_day in lots:
                    if remaining_demand <= 0:
                        updated_lots.append((qty, exp_day))
                    elif qty <= remaining_demand:
                        remaining_demand -= qty
                    else:
                        updated_lots.append((qty - remaining_demand, exp_day))
                        remaining_demand = 0.0
                lots = updated_lots

                unmet_today = remaining_demand
                satisfied_today = demand - unmet_today
                total_satisfied += satisfied_today

                if unmet_today > 1e-9:
                    total_stockout_events += 1
                    total_unmet_units += unmet_today
                    stockout_cost += unmet_today * self.costs.stockout_penalty_per_unit

                on_hand = sum(qty for qty, _ in lots)
                holding_cost += on_hand * self.costs.holding_cost_per_unit

                # 4. Evaluate replenishment rule
                in_transit_qty = sum(qty for _, qty in in_transit_orders)
                order_qty = 0.0
                if policy_fn is not None:
                    order_qty = max(0.0, float(policy_fn(sku, day, on_hand, in_transit_qty, demand_history)))
                elif order_up_to > 0 and (on_hand + in_transit_qty) <= reorder_point:
                    order_qty = max(0.0, order_up_to - (on_hand + in_transit_qty))

                if order_qty > 0:
                    ordering_cost += self.costs.ordering_fixed_cost
                    if lead_time == 0:
                        lots.append((order_qty, day + shelf_life))
                        on_hand += order_qty
                    else:
                        in_transit_orders.append((day + lead_time, order_qty))

                sku_traj.append(
                    {
                        "day": float(day),
                        "demand": round(demand, 3),
                        "on_hand": round(on_hand, 3),
                        "unmet": round(unmet_today, 3),
                        "expired": round(expired_today, 3),
                        "ordered": round(order_qty, 3),
                    }
                )

            trajectories[sku] = sku_traj

        service_level = (total_satisfied / total_demand) if total_demand > 0 else 1.0
        total_operational_cost = holding_cost + stockout_cost + disposal_cost + ordering_cost

        return {
            "total_service_level": round(service_level, 4),
            "total_stockout_events": int(total_stockout_events),
            "total_unmet_units": round(total_unmet_units, 2),
            "total_expired_units": round(total_expired_units, 2),
            "total_operational_cost": round(total_operational_cost, 2),
            "cost_breakdown": {
                "holding": round(holding_cost, 2),
                "stockout": round(stockout_cost, 2),
                "disposal": round(disposal_cost, 2),
                "ordering": round(ordering_cost, 2),
            },
            "daily_trajectories": trajectories,
            "horizon_days_simulated": max_days_observed,
        }
