from ortools.linear_solver import pywraplp

from optimization.evaluation.comparison import PolicyComparator
from optimization.evaluation.simulation import PolicySimulator
from optimization.models.constraints import ConstraintBuilder
from optimization.models.decision_variables import SupplyChainVariables, initialize_variable_indices
from optimization.solvers.ortools_solver import ORToolsSolver


def test_policy_simulator_stockout_vs_replenishment():
    sim = PolicySimulator(planning_horizon_days=14, default_shelf_life_days=30, lead_time_days=2)
    initial = {"AMX500": 50.0}
    demand = {"AMX500": [10.0] * 14}

    no_policy = sim.run_simulation(initial, demand, replenishment_policy=None)
    ss_policy = sim.run_simulation(
        initial,
        demand,
        replenishment_policy={"reorder_point": 35.0, "order_up_to": 80.0},
    )

    assert no_policy["total_stockout_events"] == 9
    assert no_policy["total_unmet_units"] == 90.0
    assert no_policy["total_service_level"] < 0.5
    assert ss_policy["total_service_level"] > no_policy["total_service_level"]
    assert ss_policy["total_stockout_events"] < no_policy["total_stockout_events"]
    assert ss_policy["total_operational_cost"] < no_policy["total_operational_cost"]
    assert len(ss_policy["daily_trajectories"]["AMX500"]) == 14


def test_policy_simulator_expiry_and_zero_demand():
    sim = PolicySimulator(planning_horizon_days=10, default_shelf_life_days=4, lead_time_days=1)
    # Initial stock of 40 units expires on day 4 while demand is only 5/day -> 20 expire on day 4
    result = sim.run_simulation({"INSULIN": 40.0}, {"INSULIN": [5.0] * 10}, replenishment_policy=None)
    assert result["total_expired_units"] == 20.0
    assert result["total_unmet_units"] == 30.0

    # Empty inventory & zero demand edge case
    zero_res = sim.run_simulation({}, {}, replenishment_policy=None)
    assert zero_res["total_service_level"] == 1.0
    assert zero_res["total_operational_cost"] == 0.0


def test_policy_comparator_handles_service_level_and_zero_baseline():
    df = PolicyComparator.compare_policies(
        {
            "total_service_level": 0.80,
            "total_stockout_events": 10,
            "total_expired_units": 0.0,
            "total_operational_cost": 1000.0,
        },
        {
            "total_service_level": 0.96,
            "total_stockout_events": 2,
            "total_expired_units": 0.0,
            "total_operational_cost": 650.0,
        },
    )
    improvements = dict(zip(df["Metric"], df["Improvement_Pct"]))
    assert improvements["total_service_level"] == 20.0
    assert improvements["total_stockout_events"] == 80.0
    assert improvements["total_expired_units"] == 0.0
    assert improvements["total_operational_cost"] == 35.0


def test_constraint_builder_with_ortools_solver():
    products = ["MED1"]
    facilities = ["FAC_A", "FAC_B"]
    periods = [0, 1]
    indices = initialize_variable_indices(products, facilities, periods)

    wrapper = ORToolsSolver(solver_name="GLOP")
    wrapper.initialize_solver()
    solver = wrapper.solver
    assert solver is not None

    inf = solver.infinity()
    vars_obj = SupplyChainVariables(
        order_quantities={k: solver.NumVar(0.0, inf, f"ord_{k}") for k in indices["orders"]},
        transfer_quantities={k: solver.NumVar(0.0, inf, f"tr_{k}") for k in indices["transfers"]},
        inventory_levels={k: solver.NumVar(0.0, inf, f"inv_{k}") for k in indices["inventory"]},
        shortage_quantities={k: solver.NumVar(0.0, inf, f"sh_{k}") for k in indices["shortages"]},
        disposed_quantities={k: solver.NumVar(0.0, inf, f"disp_{k}") for k in indices["disposal"]},
    )

    bal_count = ConstraintBuilder.add_inventory_balance_constraints(
        solver,
        vars_obj,
        demand_matrix={("MED1", "FAC_A", 0): 10.0, ("MED1", "FAC_B", 0): 25.0},
        initial_inventory={("MED1", "FAC_A"): 60.0, ("MED1", "FAC_B"): 10.0},
    )
    cap_count = ConstraintBuilder.add_warehouse_capacity_constraints(
        solver,
        vars_obj,
        capacities={"FAC_A": 100.0, "FAC_B": 100.0},
    )
    cold_count = ConstraintBuilder.add_cold_chain_constraints(
        solver,
        vars_obj,
        cold_chain_limits={"FAC_A": 80.0, "FAC_B": 80.0},
        cold_chain_products=["MED1"],
    )

    assert bal_count == 4
    assert cap_count == 4
    assert cold_count == 4

    objective = solver.Objective()
    for var in vars_obj.shortage_quantities.values():
        objective.SetCoefficient(var, 50.0)
    for var in vars_obj.order_quantities.values():
        objective.SetCoefficient(var, 1.0)
    for var in vars_obj.transfer_quantities.values():
        objective.SetCoefficient(var, 0.2)
    objective.SetMinimization()

    status = solver.Solve()
    assert status == pywraplp.Solver.OPTIMAL
    assert vars_obj.shortage_quantities[("MED1", "FAC_B", 0)].solution_value() == 0.0
    # Surplus at FAC_A transfers to cover FAC_B deficit (15 units) cleanly without orders
    assert vars_obj.transfer_quantities[("MED1", "FAC_A", "FAC_B", 0)].solution_value() == 15.0
