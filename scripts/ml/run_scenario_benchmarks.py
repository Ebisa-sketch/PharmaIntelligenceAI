"""
Runs optimization stress-test benchmarks across Expiry, Shortage, and Transport
scenarios and exports reproducible JSON reports to research/results/.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from optimization.evaluation.comparison import PolicyComparator
from optimization.evaluation.simulation import PolicySimulator
from optimization.scenarios.expiry_scenarios import ExpiryScenarioGenerator
from optimization.scenarios.shortage_scenarios import ShortageScenarioGenerator
from optimization.scenarios.transport_scenarios import TransportScenarioGenerator


def run_all_scenario_benchmarks(results_dir: Path = PROJECT_ROOT / "research" / "results") -> dict:
    base_initial = {"AMX500": 420.0, "INSULIN": 180.0, "COARTEM": 300.0}
    base_demand = {
        "AMX500": [18.0] * 60,
        "INSULIN": [6.0] * 60,
        "COARTEM": [12.0] * 60,
    }
    naive_policy = {"reorder_point": 80.0, "order_up_to": 260.0}
    optimized_policy = {
        "reorder_point": {"AMX500": 180.0, "INSULIN": 75.0, "COARTEM": 130.0},
        "order_up_to": {"AMX500": 420.0, "INSULIN": 170.0, "COARTEM": 300.0},
    }

    # 1. Expiry cold-chain excursion scenario
    exp_scn = ExpiryScenarioGenerator.generate_cold_chain_excursion(
        batches=["BATCH-INS-01", "BATCH-OXY-02"], shelf_life_loss_pct=0.50
    )
    reduced_shelf = max(10, int(60 * (1.0 - exp_scn.shelf_life_reduction_pct)))
    exp_sim = PolicySimulator(planning_horizon_days=60, default_shelf_life_days=reduced_shelf, lead_time_days=7)
    exp_base = exp_sim.run_simulation(base_initial, base_demand, naive_policy)
    exp_opt = exp_sim.run_simulation(base_initial, base_demand, optimized_policy)
    exp_cmp = PolicyComparator.compare_policies(exp_base, exp_opt).to_dict(orient="records")
    exp_payload = {
        "scenario": exp_scn.__dict__,
        "reduced_shelf_life_days": reduced_shelf,
        "baseline": {k: v for k, v in exp_base.items() if k != "daily_trajectories"},
        "optimized": {k: v for k, v in exp_opt.items() if k != "daily_trajectories"},
        "comparison": exp_cmp,
    }
    (results_dir / "expiry").mkdir(parents=True, exist_ok=True)
    (results_dir / "expiry" / "expiry_scenarios_benchmark.json").write_text(
        json.dumps(exp_payload, indent=2), encoding="utf-8"
    )

    # 2. Shortage epidemic surge scenario
    sh_scn = ShortageScenarioGenerator.generate_epidemic_surge(
        products=["AMX500", "COARTEM"], surge_multiplier=2.2
    )
    surge_demand = {
        sku: [val * (sh_scn.demand_multiplier if sku in sh_scn.affected_products else 1.0) for val in seq]
        for sku, seq in base_demand.items()
    }
    sh_sim = PolicySimulator(planning_horizon_days=60, default_shelf_life_days=90, lead_time_days=7)
    sh_base = sh_sim.run_simulation(base_initial, surge_demand, naive_policy)
    sh_opt = sh_sim.run_simulation(base_initial, surge_demand, optimized_policy)
    sh_cmp = PolicyComparator.compare_policies(sh_base, sh_opt).to_dict(orient="records")
    sh_payload = {
        "scenario": sh_scn.__dict__,
        "baseline": {k: v for k, v in sh_base.items() if k != "daily_trajectories"},
        "optimized": {k: v for k, v in sh_opt.items() if k != "daily_trajectories"},
        "comparison": sh_cmp,
    }
    (results_dir / "stockout").mkdir(parents=True, exist_ok=True)
    (results_dir / "stockout" / "shortage_scenarios_benchmark.json").write_text(
        json.dumps(sh_payload, indent=2), encoding="utf-8"
    )

    # 3. Transport corridor closure scenario
    tr_scn = TransportScenarioGenerator.generate_corridor_closure(
        corridors=[("ETH-AA-TASH-01", "ETH-OR-JUMC-03")], delay_days=6
    )
    tr_sim = PolicySimulator(
        planning_horizon_days=60,
        default_shelf_life_days=90,
        lead_time_days=7 + tr_scn.lead_time_delay_days,
    )
    tr_base = tr_sim.run_simulation(base_initial, base_demand, naive_policy)
    tr_opt = tr_sim.run_simulation(base_initial, base_demand, optimized_policy)
    tr_cmp = PolicyComparator.compare_policies(tr_base, tr_opt).to_dict(orient="records")
    tr_payload = {
        "scenario": tr_scn.__dict__,
        "effective_lead_time_days": 7 + tr_scn.lead_time_delay_days,
        "baseline": {k: v for k, v in tr_base.items() if k != "daily_trajectories"},
        "optimized": {k: v for k, v in tr_opt.items() if k != "daily_trajectories"},
        "comparison": tr_cmp,
    }
    (results_dir / "redistribution").mkdir(parents=True, exist_ok=True)
    (results_dir / "redistribution" / "transport_scenarios_benchmark.json").write_text(
        json.dumps(tr_payload, indent=2), encoding="utf-8"
    )

    print("[✓] Wrote scenario benchmarks to research/results/{expiry,stockout,redistribution}/")
    return {"expiry": exp_payload, "stockout": sh_payload, "redistribution": tr_payload}


if __name__ == "__main__":
    run_all_scenario_benchmarks()
