"""Experiment 001: Demand Decensoring, Syntetos-Boylan Categorization, and Rolling-Origin Backtesting."""

from __future__ import annotations

import json
from pathlib import Path
import sys
from typing import Any, Dict, List

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
for path in (str(PROJECT_ROOT), str(PROJECT_ROOT / "backend")):
    if path not in sys.path:
        sys.path.insert(0, path)

from ml.common.reproducibility import set_seed
from ml.evaluation.model_comparison.comparator import compare_forecasting_models
from ml.evaluation.reports.report_generator import generate_evaluation_report
from ml.forecasting.deep_learning.mlp_sequence_forecaster import SequenceMLPForecaster
from ml.forecasting.evaluation.evaluator import evaluate_forecast
from ml.forecasting.machine_learning.gbr_forecaster import GradientBoostingDemandForecaster
from ml.forecasting.preprocessing.decensoring_preprocessor import DecensoringPreprocessor


def run_experiment_001(output_dir: Path | None = None, seed: int = 42) -> Dict[str, Any]:
    set_seed(seed)
    out_dir = output_dir or Path(__file__).resolve().parent

    # Representative censored Ethiopian dispensing series (18 monthly periods)
    raw_records: List[Dict[str, Any]] = [
        {"observed_consumption": 210, "stockout_days": 0, "closing_stock": 95},
        {"observed_consumption": 225, "stockout_days": 0, "closing_stock": 80},
        {"observed_consumption": 150, "stockout_days": 10, "closing_stock": 5},   # Moderate censoring
        {"observed_consumption": 240, "stockout_days": 0, "closing_stock": 110},
        {"observed_consumption": 0, "stockout_days": 30, "closing_stock": 0},    # Censored zero
        {"observed_consumption": 235, "stockout_days": 0, "closing_stock": 90},
        {"observed_consumption": 250, "stockout_days": 0, "closing_stock": 105},
        {"observed_consumption": 170, "stockout_days": 8, "closing_stock": 12},   # Moderate censoring
        {"observed_consumption": 260, "stockout_days": 0, "closing_stock": 130},
        {"observed_consumption": 270, "stockout_days": 0, "closing_stock": 140},
        {"observed_consumption": 255, "stockout_days": 0, "closing_stock": 120},
        {"observed_consumption": 275, "stockout_days": 0, "closing_stock": 150},
        {"observed_consumption": 280, "stockout_days": 0, "closing_stock": 160},
        {"observed_consumption": 290, "stockout_days": 0, "closing_stock": 155},
        {"observed_consumption": 285, "stockout_days": 0, "closing_stock": 145},
        {"observed_consumption": 300, "stockout_days": 0, "closing_stock": 165},
        {"observed_consumption": 310, "stockout_days": 0, "closing_stock": 170},
        {"observed_consumption": 305, "stockout_days": 0, "closing_stock": 160},
    ]

    prep = DecensoringPreprocessor().prepare(raw_records)
    clean_series = prep["clean_series"]

    backtest_comparison = compare_forecasting_models(
        clean_series,
        models=("moving_average", "exponential_smoothing", "croston_sba", "ensemble"),
        initial_train_size=8,
        horizon=3,
        step_size=2,
    )

    train_part, holdout_part = clean_series[:-3], clean_series[-3:]
    gbr = GradientBoostingDemandForecaster(lags=4, random_state=seed).fit_series(train_part)
    mlp = SequenceMLPForecaster(lags=4, random_state=seed).fit_series(train_part)
    gbr_metrics = evaluate_forecast(holdout_part, gbr.predict_recursive(train_part, horizon=3))
    mlp_metrics = evaluate_forecast(holdout_part, mlp.predict_recursive(train_part, horizon=3))

    payload: Dict[str, Any] = {
        "experiment": "experiment_001_demand_decensoring_and_forecasting",
        "seed": seed,
        "syntetos_boylan": prep["classification"],
        "champion_model": backtest_comparison["champion_model"],
        "rolling_origin_comparison": backtest_comparison["comparisons"],
        "ml_holdout_benchmarks": {
            "hist_gradient_boosting": gbr_metrics,
            "mlp_sequence_regressor": mlp_metrics,
        },
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "metrics.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    generate_evaluation_report(
        {
            "syntetos_boylan_classification": prep["classification"],
            "rolling_origin_champion": {"champion": backtest_comparison["champion_model"]},
            "hist_gradient_boosting_holdout": gbr_metrics,
            "mlp_sequence_holdout": mlp_metrics,
        },
        markdown_path=out_dir / "summary.md",
    )
    return payload


if __name__ == "__main__":
    res = run_experiment_001()
    print(f"[✓] Experiment 001 complete. Champion: {res['champion_model']}")
