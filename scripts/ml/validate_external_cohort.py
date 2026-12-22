"""External Ethiopian Healthcare Cohort & Prospective Pilot Outcome Validation CLI.

Evaluates trained models on an authorized external hospital/PHU dataset without
fabricating clinical validation. Sets clinical_validation_status to
'CLINICALLY_VALIDATED_EXTERNAL' ONLY when an institutional approval reference is
supplied and external validation gates pass.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any, Dict

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import brier_score_loss, f1_score, precision_score, recall_score, roc_auc_score

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from scripts.ml.train_models import STOCKOUT_FEATURE_COLUMNS  # noqa: E402


REQUIRED_EXTERNAL_COHORT_COLUMNS = [
    "facility_code",
    *STOCKOUT_FEATURE_COLUMNS,
    "is_stockout",
]


def validate_external_cohort(
    cohort_csv: Path,
    artifacts_dir: Path,
    institutional_approval_ref: str | None = None,
    min_facilities: int = 3,
    min_samples: int = 100,
    min_roc_auc: float = 0.75,
) -> Dict[str, Any]:
    if not cohort_csv.exists():
        raise FileNotFoundError(f"External cohort CSV not found: {cohort_csv}")

    df = pd.read_csv(cohort_csv)
    missing = [c for c in REQUIRED_EXTERNAL_COHORT_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"External cohort is missing required columns: {missing}")

    n_facilities = int(df["facility_code"].nunique())
    n_samples = int(len(df))
    y_true = df["is_stockout"].to_numpy(dtype=int)
    if len(set(y_true)) < 2:
        raise ValueError("External cohort must contain both positive (1) and negative (0) stockout outcomes.")

    model_path = artifacts_dir / "stockout" / "stockout_classifier.joblib"
    meta_path = artifacts_dir / "stockout" / "stockout_metadata.json"
    if not model_path.exists():
        raise FileNotFoundError(f"Stockout classifier artifact not found: {model_path}")

    clf = joblib.load(model_path)
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    threshold = float(meta.get("calibration", {}).get("optimal_threshold", 0.5))

    X = df[STOCKOUT_FEATURE_COLUMNS].to_numpy(dtype=float)
    y_prob = clf.predict_proba(X)[:, 1]
    y_pred = (y_prob >= threshold).astype(int)

    roc_auc = round(float(roc_auc_score(y_true, y_prob)), 4)
    brier = round(float(brier_score_loss(y_true, y_prob)), 4)
    recall = round(float(recall_score(y_true, y_pred, zero_division=0)), 4)
    precision = round(float(precision_score(y_true, y_pred, zero_division=0)), 4)
    f1 = round(float(f1_score(y_true, y_pred, zero_division=0)), 4)

    # Optional prospective pilot outcome columns
    outcome_summary: Dict[str, Any] = {}
    for col in ("baseline_stockout_rate", "pilot_stockout_rate", "baseline_expiry_waste_etb", "pilot_expiry_waste_etb"):
        if col in df.columns:
            outcome_summary[col] = round(float(pd.to_numeric(df[col], errors="coerce").dropna().mean()), 4)

    gates_passed = (
        n_facilities >= min_facilities
        and n_samples >= min_samples
        and roc_auc >= min_roc_auc
        and bool(institutional_approval_ref and institutional_approval_ref.strip())
    )
    validation_status = (
        "CLINICALLY_VALIDATED_EXTERNAL" if gates_passed else "NOT_CLINICALLY_VALIDATED_PENDING_APPROVAL"
    )

    return {
        "cohort_csv": str(cohort_csv),
        "n_facilities": n_facilities,
        "n_samples": n_samples,
        "threshold_used": threshold,
        "external_metrics": {
            "roc_auc": roc_auc,
            "brier_score": brier,
            "precision": precision,
            "recall": recall,
            "f1_score": f1,
        },
        "pilot_outcome_summary": outcome_summary,
        "institutional_approval_ref": institutional_approval_ref,
        "clinical_validation_status": validation_status,
        "gates_passed": gates_passed,
        "evaluated_at_utc": datetime.now(timezone.utc).isoformat(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="External Ethiopian facility cohort validation")
    parser.add_argument("--cohort-csv", type=Path, required=True)
    parser.add_argument("--artifacts-dir", type=Path, default=Path("models/artifacts"))
    parser.add_argument("--institutional-approval-ref", type=str, default=None)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()

    report = validate_external_cohort(
        cohort_csv=args.cohort_csv,
        artifacts_dir=args.artifacts_dir,
        institutional_approval_ref=args.institutional_approval_ref,
    )
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    if not report["gates_passed"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
