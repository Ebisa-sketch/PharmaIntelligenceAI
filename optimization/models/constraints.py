"""Mathematical constraints for inventory balance, storage capacities, and supply bounds."""

from typing import Any, Dict, List, Optional, Tuple


class ConstraintBuilder:
    """Builder for mathematical programming constraints in pharmaceutical networks.

    Supports PuLP ``LpProblem`` instances (``model += expr``), Google OR-Tools
    ``pywraplp.Solver`` instances (``model.Add(expr)``), or lightweight algebraic
    constraint lists for testing and dry-run inspection.
    """

    @staticmethod
    def _attach_constraint(model: Any, expr: Any, name: Optional[str] = None) -> None:
        if hasattr(model, "Add"):
            if name:
                model.Add(expr, name)
            else:
                model.Add(expr)
        elif hasattr(model, "addConstraint"):
            model.addConstraint(expr, name=name)
        elif isinstance(model, list):
            model.append((name, expr) if name else expr)
        else:
            raise TypeError(f"Unsupported optimization model interface: {type(model)!r}")

    @staticmethod
    def add_inventory_balance_constraints(
        model: Any,
        variables: Any,
        demand_matrix: Dict[Tuple[str, str, int], float],
        initial_inventory: Optional[Dict[Tuple[str, str], float]] = None,
    ) -> int:
        """Enforces flow conservation:
        I[p, f, t] = I[p, f, t-1] + Orders + Inflow - Outflow - Demand + Shortage - Disposal.

        Args:
            model: Solver model instance or constraint accumulator list.
            variables: SupplyChainVariables instance.
            demand_matrix: Mapping of ``(product, facility, period)`` to forecasted demand.
            initial_inventory: Optional ``(product, facility) -> initial_on_hand`` map.

        Returns:
            Number of inventory balance constraints attached.
        """
        initial = initial_inventory or {}
        inv_keys = sorted(variables.inventory_levels.keys())
        count = 0

        for p, f, t in inv_keys:
            curr_inv = variables.inventory_levels[(p, f, t)]
            prev_inv = variables.inventory_levels.get((p, f, t - 1), initial.get((p, f), 0.0))
            order_qty = variables.order_quantities.get((p, f, t), 0.0)
            shortage_qty = variables.shortage_quantities.get((p, f, t), 0.0)
            disposal_qty = variables.disposed_quantities.get((p, f, t), 0.0)
            demand = float(demand_matrix.get((p, f, t), 0.0))

            inflow = sum(
                var
                for (tp, _src, dst, tt), var in variables.transfer_quantities.items()
                if tp == p and dst == f and tt == t
            )
            outflow = sum(
                var
                for (tp, src, _dst, tt), var in variables.transfer_quantities.items()
                if tp == p and src == f and tt == t
            )

            rhs = prev_inv + order_qty + inflow - outflow - demand + shortage_qty - disposal_qty
            ConstraintBuilder._attach_constraint(
                model,
                curr_inv == rhs,
                name=f"inv_balance_{p}_{f}_{t}",
            )
            count += 1

        return count

    @staticmethod
    def add_warehouse_capacity_constraints(
        model: Any,
        variables: Any,
        capacities: Dict[str, float],
        unit_volumes: Optional[Dict[str, float]] = None,
    ) -> int:
        """Enforces volumetric or unit storage capacity limits per facility and period.

        Args:
            model: Solver model instance or constraint accumulator list.
            variables: SupplyChainVariables instance.
            capacities: Facility storage capacity limits.
            unit_volumes: Optional per-product volume multipliers (defaults to 1.0).

        Returns:
            Number of capacity constraints attached.
        """
        volumes = unit_volumes or {}
        periods = sorted({t for (_, _, t) in variables.inventory_levels.keys()})
        count = 0

        for f, cap in capacities.items():
            terms_by_period: Dict[int, List[Any]] = {t: [] for t in periods}
            for (p, fac, t), var in variables.inventory_levels.items():
                if fac == f and t in terms_by_period:
                    terms_by_period[t].append(var * float(volumes.get(p, 1.0)))

            for t, expr_terms in terms_by_period.items():
                if not expr_terms:
                    continue
                ConstraintBuilder._attach_constraint(
                    model,
                    sum(expr_terms) <= float(cap),
                    name=f"warehouse_cap_{f}_{t}",
                )
                count += 1

        return count

    @staticmethod
    def add_cold_chain_constraints(
        model: Any,
        variables: Any,
        cold_chain_limits: Dict[str, float],
        cold_chain_products: Optional[List[str]] = None,
    ) -> int:
        """Enforces temperature-controlled refrigerated storage limits per node and period.

        Args:
            model: Solver model instance or constraint accumulator list.
            variables: SupplyChainVariables instance.
            cold_chain_limits: Maximum cold storage capacity per facility.
            cold_chain_products: Optional list of SKU IDs requiring cold chain; if omitted,
                every SKU present in ``inventory_levels`` counts toward cold storage.

        Returns:
            Number of cold-chain constraints attached.
        """
        cold_set = set(cold_chain_products) if cold_chain_products is not None else None
        periods = sorted({t for (_, _, t) in variables.inventory_levels.keys()})
        count = 0

        for f, limit in cold_chain_limits.items():
            terms_by_period: Dict[int, List[Any]] = {t: [] for t in periods}
            for (p, fac, t), var in variables.inventory_levels.items():
                if fac == f and t in terms_by_period and (cold_set is None or p in cold_set):
                    terms_by_period[t].append(var)

            for t, expr_terms in terms_by_period.items():
                if not expr_terms:
                    continue
                ConstraintBuilder._attach_constraint(
                    model,
                    sum(expr_terms) <= float(limit),
                    name=f"cold_chain_{f}_{t}",
                )
                count += 1

        return count
