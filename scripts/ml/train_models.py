"""
PharmaIntelligence AI - ML Model Training Pipeline

Orchestrates chronological training and persistence for:
1. Demand Forecasting Regressor (HistGradientBoostingRegressor on data/processed/forecasting_features.csv)
2. Stockout Risk Classifier (RandomForestClassifier on data/processed/stockout_features.csv)
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
import sys
from typing import Any, Dict, List


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _runtime_versions() -> Dict[str, str]:
    import numpy as np
    import pandas as pd
    import sklearn

    return {
        "python": platform.python_version(),
        "numpy": np.__version__,
        "pandas": pd.__version__,
        "scikit_learn": sklearn.__version__,
    }

FORECAST_FEATURE_COLUMNS: List[str] = [
    "lag_1d",
    "lag_7d",
    "lag_14d",
    "rolling_7d_mean",
    "rolling_30d_mean",
    "day_of_week",
    "month",
    "category_id",
]

STOCKOUT_FEATURE_COLUMNS: List[str] = [
    "dsr_lead_ratio",
    "safety_buffer_ratio",
    "dsr_days",
    "p90_mean_ratio",
    "demand_cv",
    "hist_stockout_rate",
]


def train_forecasting_model(data_dir: Path, output_dir: Path) -> Dict[str, Any]:
    print("[*] Initializing Demand Forecasting model training...")
    import joblib
    import numpy as np
    import pandas as pd
    from sklearn.ensemble import HistGradientBoostingRegressor

    output_dir.mkdir(parents=True, exist_ok=True)
    model_file = output_dir / "forecasting_model.joblib"
    meta_file = output_dir / "forecasting_metadata.json"
    dataset_path = data_dir / "forecasting_features.csv"

    if not dataset_path.exists():
        raise FileNotFoundError(
            f"Missing processed dataset at {dataset_path}. Run scripts/ml/prepare_training_data.py first."
        )

    df = pd.read_csv(dataset_path)
    if "date" in df.columns:
        df = df.sort_values(["date", "category_id"]).reset_index(drop=True)

    X = df[FORECAST_FEATURE_COLUMNS].to_numpy(dtype=float)
    y = df["target_demand"].to_numpy(dtype=float)

    split_idx = int(len(df) * 0.8)
    X_train, X_test = X[:split_idx], X[split_idx:]
    y_train, y_test = y[:split_idx], y[split_idx:]

    model = HistGradientBoostingRegressor(
        max_iter=200,
        max_leaf_nodes=31,
        min_samples_leaf=20,
        l2_regularization=0.1,
        random_state=42,
    )
    model.fit(X_train, y_train)

    y_pred = np.maximum(0.0, model.predict(X_test))
    rmse = float(np.sqrt(np.mean((y_test - y_pred) ** 2)))
    mae = float(np.mean(np.abs(y_test - y_pred)))
    wape = float(np.sum(np.abs(y_test - y_pred)) / max(1e-9, np.sum(np.abs(y_test))))

    joblib.dump(model, model_file)
    data_sha256 = _sha256_file(dataset_path)
    meta = {
        "model_type": "HistGradientBoostingRegressor",
        "model_version": "1.0.0",
        "dataset_path": str(dataset_path),
        "dataset_source": "External Community Pharmacy ATC Daily Series (2014-2019)",
        "data_version": f"sha256:{data_sha256[:16]}",
        "data_sha256": data_sha256,
        "clinical_validation_status": "NOT_CLINICALLY_VALIDATED_BENCHMARK",
        "advisory_notice": (
            "Benchmark/research decision-support model; NOT clinically validated for autonomous use. "
            "Requires prospective Ethiopian hospital validation and human pharmacist approval."
        ),
        "training_config": {
            "max_iter": 200,
            "max_leaf_nodes": 31,
            "min_samples_leaf": 20,
            "l2_regularization": 0.1,
            "random_state": 42,
            "runtime_versions": _runtime_versions(),
        },
        "split_protocol": "80/20 Chronological Split",
        "features": FORECAST_FEATURE_COLUMNS,
        "n_samples": int(len(df)),
        "train_samples": int(len(X_train)),
        "test_samples": int(len(X_test)),
        "holdout_metrics": {
            "rmse": round(rmse, 4),
            "mae": round(mae, 4),
            "wape": round(wape, 4),
        },
        "trained_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": "trained",
    }
    meta_file.write_text(json.dumps(meta, indent=2), encoding="utf-8")

    print(
        f"[✓] Demand Forecasting model trained on {len(df)} benchmark rows -> {model_file} "
        f"(Holdout WAPE={wape:.1%}, RMSE={rmse:.2f}, MAE={mae:.2f})"
    )
    return meta


def _compute_cost_tuned_threshold(
    y_true: Any,
    y_prob: Any,
    fn_cost: float = 5.0,
    fp_cost: float = 1.0,
) -> Dict[str, float]:
    """Selects operating probability threshold minimizing clinical error cost (FN_cost * FN + FP_cost * FP)."""
    import numpy as np

    best_thr = 0.5
    best_cost = float("inf")
    y_arr = np.asarray(y_true, dtype=int)
    p_arr = np.asarray(y_prob, dtype=float)
    for thr in np.linspace(0.05, 0.90, 35):
        preds = (p_arr >= thr).astype(int)
        fn = int(((y_arr == 1) & (preds == 0)).sum())
        fp = int(((y_arr == 0) & (preds == 1)).sum())
        total_cost = fn_cost * fn + fp_cost * fp
        if total_cost < best_cost:
            best_cost = total_cost
            best_thr = float(thr)
    return {
        "optimal_threshold": round(best_thr, 4),
        "fn_cost": fn_cost,
        "fp_cost": fp_cost,
        "min_clinical_cost": round(float(best_cost), 2),
    }


def _compute_expected_calibration_error(y_true: Any, y_prob: Any, n_bins: int = 10) -> float:
    import numpy as np

    y_arr = np.asarray(y_true, dtype=float)
    p_arr = np.asarray(y_prob, dtype=float)
    if len(y_arr) == 0:
        return 0.0
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    for i in range(n_bins):
        mask = (p_arr >= bins[i]) & (p_arr <= bins[i + 1] if i == n_bins - 1 else p_arr < bins[i + 1])
        if mask.any():
            ece += (mask.sum() / len(y_arr)) * abs(float(y_arr[mask].mean()) - float(p_arr[mask].mean()))
    return round(float(ece), 4)


def _compute_feature_reference_stats(X_train: Any, feature_names: list[str]) -> Dict[str, Dict[str, Any]]:
    import numpy as np

    stats: Dict[str, Dict[str, Any]] = {}
    for idx, name in enumerate(feature_names):
        col = np.asarray(X_train[:, idx], dtype=float)
        edges = np.unique(np.quantile(col, np.linspace(0.0, 1.0, 11)))
        if len(edges) < 2:
            edges = np.array([float(col.min()) - 1e-6, float(col.max()) + 1e-6])
        counts, _ = np.histogram(col, bins=edges)
        probs = np.clip(counts / max(1, len(col)), 1e-4, 1.0)
        stats[name] = {
            "mean": round(float(col.mean()), 4),
            "std": round(float(col.std()) if float(col.std()) > 1e-6 else 1.0, 4),
            "bin_edges": [round(float(v), 6) for v in edges.tolist()],
            "expected_proportions": [round(float(p), 6) for p in probs.tolist()],
        }
    return stats


def train_stockout_model(data_dir: Path, output_dir: Path) -> Dict[str, Any]:
    print("[*] Initializing Stockout Risk Classifier training...")
    import joblib
    import numpy as np
    import pandas as pd
    from sklearn.calibration import CalibratedClassifierCV
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.metrics import brier_score_loss, f1_score, precision_score, recall_score, roc_auc_score

    output_dir.mkdir(parents=True, exist_ok=True)
    model_file = output_dir / "stockout_classifier.joblib"
    meta_file = output_dir / "stockout_metadata.json"
    dataset_path = data_dir / "stockout_features.csv"

    if not dataset_path.exists():
        raise FileNotFoundError(
            f"Missing processed dataset at {dataset_path}. Run scripts/ml/prepare_training_data.py first."
        )

    df = pd.read_csv(dataset_path)
    if "transaction_date" in df.columns:
        df = df.sort_values("transaction_date").reset_index(drop=True)

    X = df[STOCKOUT_FEATURE_COLUMNS].to_numpy(dtype=float)
    y = df["is_stockout"].to_numpy(dtype=int)

    split_idx = int(len(df) * 0.8)
    X_train, X_test = X[:split_idx], X[split_idx:]
    y_train, y_test = y[:split_idx], y[split_idx:]

    base_clf = RandomForestClassifier(
        n_estimators=150,
        max_depth=6,
        min_samples_leaf=5,
        class_weight="balanced",
        random_state=42,
    )

    _, class_counts = np.unique(y_train, return_counts=True)
    min_class_count = int(class_counts.min()) if len(class_counts) > 1 else 0
    if min_class_count >= 3:
        clf: Any = CalibratedClassifierCV(estimator=base_clf, method="sigmoid", cv=min(3, min_class_count))
        clf.fit(X_train, y_train)
        calibration_method = "platt_sigmoid_cv3"
    else:
        base_clf.fit(X_train, y_train)
        clf = base_clf
        calibration_method = "uncalibrated_insufficient_minority_samples"

    y_prob = clf.predict_proba(X_test)[:, 1]
    cost_tuning = _compute_cost_tuned_threshold(y_test, y_prob, fn_cost=5.0, fp_cost=1.0)
    optimal_threshold = cost_tuning["optimal_threshold"]
    y_pred = (y_prob >= optimal_threshold).astype(int)
    has_two_classes = len(set(y_test)) > 1
    roc_auc = round(float(roc_auc_score(y_test, y_prob)), 4) if has_two_classes else None
    ece = _compute_expected_calibration_error(y_test, y_prob)

    metrics = {
        "precision": round(float(precision_score(y_test, y_pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_test, y_pred, zero_division=0)), 4),
        "f1_score": round(float(f1_score(y_test, y_pred, zero_division=0)), 4),
        "roc_auc": roc_auc,
        "brier_score": round(float(brier_score_loss(y_test, y_prob)), 4),
        "expected_calibration_error": ece,
    }

    joblib.dump(clf, model_file)
    data_sha256 = _sha256_file(dataset_path)
    meta = {
        "model_type": "CalibratedRandomForestClassifier" if calibration_method.startswith("platt") else "RandomForestClassifier",
        "model_version": "1.1.0",
        "dataset_path": str(dataset_path),
        "dataset_source": "Ethiopian Multi-Facility Supply Chain Ledger (synthetic/reconstructed cohort)",
        "data_version": f"sha256:{data_sha256[:16]}",
        "data_sha256": data_sha256,
        "clinical_validation_status": "NOT_CLINICALLY_VALIDATED_SYNTHETIC",
        "advisory_notice": (
            "Synthetic/cohort decision-support model; NOT clinically validated for autonomous use. "
            "Requires prospective Ethiopian hospital validation and human pharmacist approval."
        ),
        "calibration": {
            "method": calibration_method,
            "clinical_cost_ratio_fn_to_fp": 5.0,
            "optimal_threshold": optimal_threshold,
            "min_clinical_cost": cost_tuning["min_clinical_cost"],
            "expected_calibration_error": ece,
        },
        "feature_reference_stats": _compute_feature_reference_stats(X_train, STOCKOUT_FEATURE_COLUMNS),
        "training_config": {
            "n_estimators": 150,
            "max_depth": 6,
            "min_samples_leaf": 5,
            "class_weight": "balanced",
            "random_state": 42,
            "runtime_versions": _runtime_versions(),
        },
        "split_protocol": "80/20 Chronological Split (Future t+1 Stockout Horizon)",
        "features": STOCKOUT_FEATURE_COLUMNS,
        "n_samples": int(len(df)),
        "train_samples": int(len(X_train)),
        "test_samples": int(len(X_test)),
        "positive_rate": round(float(y.mean()), 4),
        "holdout_metrics": metrics,
        "trained_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": "trained" if has_two_classes else "INVALID_SINGLE_CLASS",
    }
    meta_file.write_text(json.dumps(meta, indent=2), encoding="utf-8")

    auc_display = f"{roc_auc:.3f}" if roc_auc is not None else "INVALID (single class)"
    print(
        f"[✓] Stockout Risk Classifier trained on {len(df)} facility-month rows -> {model_file} "
        f"(ROC-AUC={auc_display}, F1={metrics['f1_score']:.3f}, Brier={metrics['brier_score']:.3f})"
    )
    return meta


def main() -> None:
    parser = argparse.ArgumentParser(description="Train PharmaIntelligence AI machine learning models")
    parser.add_argument("--module", choices=["all", "forecasting", "stockout"], default="all")
    parser.add_argument("--data-dir", type=Path, default=Path("data/processed"))
    parser.add_argument("--artifacts-dir", type=Path, default=Path("models/artifacts"))
    args = parser.parse_args()

    try:
        if args.module in ["all", "forecasting"]:
            train_forecasting_model(args.data_dir, args.artifacts_dir / "forecasting")
        if args.module in ["all", "stockout"]:
            train_stockout_model(args.data_dir, args.artifacts_dir / "stockout")
    except ImportError as e:
        print(f"[!] Required ML dependency missing: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
