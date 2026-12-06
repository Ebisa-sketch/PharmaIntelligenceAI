"""Experiment 003: Empirical ATC Forecasting, FEFO Expiry Salvage & Stress Benchmarks."""

from __future__ import annotations

from datetime import date, timedelta
import json
from pathlib import Path
import sys
import tempfile
from typing import Any, Dict

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
for path in (str(PROJECT_ROOT), str(PROJECT_ROOT / "backend")):
    if path not in sys.path:
        sys.path.insert(0, path)

from ml.common.reproducibility import set_seed
from ml.evaluation.reports.report_generator import generate_evaluation_report
from ml.expiry.fefo.queue_simulator import FEFOQueueComparator
from scripts.ml.evaluate_models import evaluate_models
from scripts.ml.prepare_training_data import build_forecasting_features, build_stockout_features
from scripts.ml.run_scenario_benchmarks import run_all_scenario_benchmarks
from scripts.ml.train_models import train_forecasting_model, train_stockout_model


def run_experiment_003(
    output_dir: Path | None = None,
    results_dir: Path | None = None,
    seed: int = 42,
) -> Dict[str, Any]:
    set_seed(seed)
    out_dir = output_dir or Path(__file__).resolve().parent
    res_dir = results_dir or (PROJECT_ROOT / "research" / "results")

    with tempfile.TemporaryDirectory() as tmp_str:
        work_dir = Path(tmp_str)
        processed_dir = work_dir / "processed"
        interim_dir = work_dir / "interim"
        model_dir = work_dir / "models"

        build_forecasting_features(
            salesdaily_path=PROJECT_ROOT / "data" / "external" / "pharma_sales" / "salesdaily.csv",
            output_path=processed_dir / "forecasting_features.csv",
        )
        build_stockout_features(
            raw_dir=PROJECT_ROOT / "data" / "raw",
            synthetic_dir=PROJECT_ROOT / "data" / "synthetic" / "sample_data",
            interim_path=interim_dir / "ethiopian_facility_monthly.csv",
            output_path=processed_dir / "stockout_features.csv",
        )
        train_forecasting_model(processed_dir, model_dir / "forecasting")
        train_stockout_model(processed_dir, model_dir / "stockout")

        eval_summary = evaluate_models(model_dir, processed_dir, work_dir / "evaluation_summary.json")
        if results_dir is not None:
            (res_dir / "forecasting").mkdir(parents=True, exist_ok=True)
            (res_dir / "forecasting" / "evaluation_summary.json").write_text(
                json.dumps(eval_summary, indent=2), encoding="utf-8"
            )
    scenarios = run_all_scenario_benchmarks(results_dir=res_dir)

    # FEFO vs FIFO expiry comparison on representative hospital lot profile
    today = date.today()
    sample_batches = [
        {
            "id": 1,
            "batch_number": "LOT-OLD-NEAR-EXP",
            "manufacturing_date": (today - timedelta(days=300)).isoformat(),
            "expiry_date": (today + timedelta(days=45)).isoformat(),
            "quantity_remaining": 350.0,
            "unit_cost_etb": 12.0,
            "status": "Active",
        },
        {
            "id": 2,
            "batch_number": "LOT-NEWER-LONG-EXP",
            "manufacturing_date": (today - timedelta(days=60)).isoformat(),
            "expiry_date": (today + timedelta(days=240)).isoformat(),
            "quantity_remaining": 600.0,
            "unit_cost_etb": 12.0,
            "status": "Active",
        },
    ]
    fefo_vs_fifo = FEFOQueueComparator().compare_with_fifo(sample_batches, daily_consumption_rate=8.0, today=today)

    payload: Dict[str, Any] = {
        "experiment": "experiment_003_empirical_atc_and_stress_suite",
        "seed": seed,
        "ml_evaluation": eval_summary,
        "fefo_vs_fifo_expiry": fefo_vs_fifo,
        "scenario_benchmarks": {
            name: block["comparison"] for name, block in scenarios.items()
        },
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "metrics.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    generate_evaluation_report(
        {
            "forecasting_holdout": eval_summary["forecasting"]["metrics"],
            "stockout_classifier_holdout": eval_summary["stockout_classifier"]["metrics"],
            "fefo_vs_fifo_expiry_salvage": fefo_vs_fifo,
        },
        markdown_path=out_dir / "summary.md",
    )
    return payload


if __name__ == "__main__":
    res = run_experiment_003()
    print(f"[✓] Experiment 003 complete. Forecasting WAPE: {res['ml_evaluation']['forecasting']['metrics']['wape']}")
