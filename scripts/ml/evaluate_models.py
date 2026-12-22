"""
PharmaIntelligence AI - ML Model Evaluation Suite

Evaluates persisted model artifacts on chronological 20% holdout splits from
data/processed/forecasting_features.csv and data/processed/stockout_features.csv.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Dict

FORECAST_FEATURE_COLUMNS = [
    "lag_1d",
    "lag_7d",
    "lag_14d",
    "rolling_7d_mean",
    "rolling_30d_mean",
    "day_of_week",
    "month",
    "category_id",
]

STOCKOUT_FEATURE_COLUMNS = [
    "dsr_lead_ratio",
    "safety_buffer_ratio",
    "dsr_days",
    "p90_mean_ratio",
    "demand_cv",
    "hist_stockout_rate",
]


def evaluate_models(
    artifacts_dir: Path,
    data_dir: Path = Path("data/processed"),
    output_file: Path | None = None,
) -> Dict[str, Any]:
    print(f"[*] Scanning model artifacts in {artifacts_dir} using datasets in {data_dir}...")
    results: Dict[str, Any] = {}

    try:
        import joblib
        import numpy as np
        import pandas as pd
        from sklearn.metrics import (
            brier_score_loss,
            f1_score,
            mean_absolute_error,
            mean_squared_error,
            precision_score,
            r2_score,
            recall_score,
            roc_auc_score,
        )
    except ImportError as e:
        print(f"[!] Required ML dependency missing: {e}", file=sys.stderr)
        return results

    forecasting_path = artifacts_dir / "forecasting" / "forecasting_model.joblib"
    forecast_data_path = data_dir / "forecasting_features.csv"
    stockout_path = artifacts_dir / "stockout" / "stockout_classifier.joblib"
    stockout_data_path = data_dir / "stockout_features.csv"

    if forecasting_path.exists() and forecast_data_path.exists():
        print("  -> Evaluating Forecasting Model on 20% chronological holdout...")
        model = joblib.load(forecasting_path)
        df = pd.read_csv(forecast_data_path)
        if "date" in df.columns:
            df = df.sort_values(["date", "category_id"]).reset_index(drop=True)
        split_idx = int(len(df) * 0.8)
        holdout = df.iloc[split_idx:]
        X_eval = holdout[FORECAST_FEATURE_COLUMNS].to_numpy(dtype=float)
        y_true = holdout["target_demand"].to_numpy(dtype=float)
        y_pred = np.maximum(0.0, model.predict(X_eval))

        rmse = float(np.sqrt(mean_squared_error(y_true, y_pred)))
        mae = float(mean_absolute_error(y_true, y_pred))
        wape = float(np.sum(np.abs(y_true - y_pred)) / max(1e-9, np.sum(np.abs(y_true))))
        r2 = float(r2_score(y_true, y_pred))

        results["forecasting"] = {
            "model_path": str(forecasting_path),
            "dataset_path": str(forecast_data_path),
            "clinical_validation_status": "NOT_CLINICALLY_VALIDATED_BENCHMARK",
            "holdout_samples": int(len(holdout)),
            "metrics": {
                "rmse": round(rmse, 4),
                "mae": round(mae, 4),
                "wape": round(wape, 4),
                "r2_score": round(r2, 4),
            },
            "status": "PASS" if wape < 0.30 else "WARN",
        }
        print(f"     [✓] RMSE: {rmse:.2f} | MAE: {mae:.2f} | WAPE: {wape:.1%} | R2: {r2:.3f}")
    else:
        print(f"  [!] Forecasting model or dataset missing ({forecasting_path}, {forecast_data_path})")

    if stockout_path.exists() and stockout_data_path.exists():
        print("  -> Evaluating Stockout Risk Classifier on 20% chronological holdout...")
        clf = joblib.load(stockout_path)
        df = pd.read_csv(stockout_data_path)
        if "transaction_date" in df.columns:
            df = df.sort_values("transaction_date").reset_index(drop=True)
        split_idx = int(len(df) * 0.8)
        holdout = df.iloc[split_idx:]
        X_eval = holdout[STOCKOUT_FEATURE_COLUMNS].to_numpy(dtype=float)
        y_true = holdout["is_stockout"].to_numpy(dtype=int)
        meta_path = stockout_path.parent / "stockout_metadata.json"
        threshold = 0.5
        if meta_path.exists():
            try:
                threshold = float(
                    json.loads(meta_path.read_text(encoding="utf-8"))
                    .get("calibration", {})
                    .get("optimal_threshold", 0.5)
                )
            except Exception:
                threshold = 0.5
        y_prob = clf.predict_proba(X_eval)[:, 1]
        y_pred = (y_prob >= threshold).astype(int)

        precision = float(precision_score(y_true, y_pred, zero_division=0))
        recall = float(recall_score(y_true, y_pred, zero_division=0))
        f1 = float(f1_score(y_true, y_pred, zero_division=0))
        has_two_classes = len(set(y_true)) > 1
        roc_auc = round(float(roc_auc_score(y_true, y_prob)), 4) if has_two_classes else None
        brier = float(brier_score_loss(y_true, y_prob))

        if not has_two_classes:
            eval_status = "INVALID_SINGLE_CLASS"
        elif roc_auc is not None and roc_auc >= 0.70:
            eval_status = "PASS"
        else:
            eval_status = "WARN"

        results["stockout_classifier"] = {
            "model_path": str(stockout_path),
            "dataset_path": str(stockout_data_path),
            "clinical_validation_status": "NOT_CLINICALLY_VALIDATED_SYNTHETIC",
            "holdout_samples": int(len(holdout)),
            "holdout_classes": sorted(int(c) for c in set(y_true)),
            "metrics": {
                "precision": round(precision, 4),
                "recall": round(recall, 4),
                "f1_score": round(f1, 4),
                "roc_auc": roc_auc,
                "brier_score": round(brier, 4),
            },
            "status": eval_status,
        }
        auc_display = f"{roc_auc:.3f}" if roc_auc is not None else "INVALID_SINGLE_CLASS"
        print(
            f"     [{'✓' if eval_status == 'PASS' else '!'}] Precision: {precision:.1%} | Recall: {recall:.1%} | "
            f"F1: {f1:.3f} | ROC-AUC: {auc_display} | Brier: {brier:.3f} | Status: {eval_status}"
        )
    else:
        print(f"  [!] Stockout model or dataset missing ({stockout_path}, {stockout_data_path})")

    if output_file:
        output_file.parent.mkdir(parents=True, exist_ok=True)
        output_file.write_text(json.dumps(results, indent=2), encoding="utf-8")
        print(f"[✓] Evaluation report written to {output_file}")

    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate trained ML models")
    parser.add_argument("--artifacts-dir", type=Path, default=Path("models/artifacts"))
    parser.add_argument("--data-dir", type=Path, default=Path("data/processed"))
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("research/results/forecasting/evaluation_summary.json"),
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero if any required model artifact is missing or fails validation thresholds.",
    )
    args = parser.parse_args()

    results = evaluate_models(args.artifacts_dir, args.data_dir, args.output)
    if args.strict:
        required_models = ("forecasting", "stockout_classifier")
        failures = [
            name
            for name in required_models
            if name not in results or results[name].get("status") != "PASS"
        ]
        if failures:
            print(
                f"[!] Model validation gate failed for: {', '.join(failures)}",
                file=sys.stderr,
            )
            sys.exit(1)


if __name__ == "__main__":
    main()
