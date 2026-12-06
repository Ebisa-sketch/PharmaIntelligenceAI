"""Experiment 002: Chronological Stockout Classification, Calibration & XAI Feature Attribution."""

from __future__ import annotations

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
from ml.evaluation.validation.temporal_split import assert_no_temporal_leakage, chronological_split
from ml.explainability.feature_importance.global_importance import compute_global_feature_importance
from ml.explainability.shap.tree_attribution import TreeAttributionExplainer
from ml.stockout.baselines.threshold_baseline import RuleBasedStockoutBaseline
from ml.stockout.classification.classifier import StockoutClassifierModel
from ml.stockout.evaluation.evaluator import evaluate_stockout_predictions
from ml.stockout.feature_engineering.risk_features import STOCKOUT_FEATURES
from scripts.ml.prepare_training_data import build_stockout_features


def run_experiment_002(output_dir: Path | None = None, seed: int = 42) -> Dict[str, Any]:
    set_seed(seed)
    out_dir = output_dir or Path(__file__).resolve().parent

    with tempfile.TemporaryDirectory() as tmp_str:
        tmp_data_dir = Path(tmp_str)
        _, stockout_df = build_stockout_features(
            raw_dir=PROJECT_ROOT / "data" / "raw",
            synthetic_dir=PROJECT_ROOT / "data" / "synthetic" / "sample_data",
            interim_path=tmp_data_dir / "ethiopian_facility_monthly.csv",
            output_path=tmp_data_dir / "stockout_features.csv",
        )

    train_df, val_df, test_df = chronological_split(stockout_df, "transaction_date", train_ratio=0.7, val_ratio=0.1)
    eval_df = val_df if test_df.empty else test_df
    assert_no_temporal_leakage(train_df, eval_df, "transaction_date")

    baseline_probs = RuleBasedStockoutBaseline().predict_proba(eval_df)
    baseline_metrics = evaluate_stockout_predictions(eval_df["is_stockout"], baseline_probs)

    model = StockoutClassifierModel().fit(train_df, train_df["is_stockout"])
    rf_probs = model.predict_proba(eval_df)
    rf_metrics = evaluate_stockout_predictions(eval_df["is_stockout"], rf_probs)

    X_eval = eval_df[STOCKOUT_FEATURES].to_numpy()
    y_eval = eval_df["is_stockout"].to_numpy()
    global_imp = compute_global_feature_importance(model.backend_clf.model, X_eval, y_eval, STOCKOUT_FEATURES, seed)
    explainer = TreeAttributionExplainer(model.backend_clf.model, train_df[STOCKOUT_FEATURES].to_numpy(), STOCKOUT_FEATURES)
    sample_idx = int(rf_probs.argmax())
    sample_explanation = explainer.explain_instance(X_eval[sample_idx])

    payload: Dict[str, Any] = {
        "experiment": "experiment_002_stockout_risk_and_xai",
        "seed": seed,
        "train_samples": len(train_df),
        "eval_samples": len(eval_df),
        "rule_baseline_metrics": baseline_metrics,
        "random_forest_metrics": rf_metrics,
        "global_feature_importance": global_imp,
        "highest_risk_sample_explanation": sample_explanation,
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "metrics.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    generate_evaluation_report(
        {
            "dataset_split": {"train_samples": len(train_df), "eval_samples": len(eval_df)},
            "rule_baseline_metrics": baseline_metrics,
            "random_forest_metrics": rf_metrics,
            "top_feature": global_imp[0] if global_imp else {},
        },
        markdown_path=out_dir / "summary.md",
    )
    return payload


if __name__ == "__main__":
    res = run_experiment_002()
    print(f"[✓] Experiment 002 complete. ROC-AUC: {res['random_forest_metrics']['roc_auc']}")
