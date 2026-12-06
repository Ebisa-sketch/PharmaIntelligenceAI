"""Training script helper for StockoutRiskClassifier artifacts."""

from __future__ import annotations

from pathlib import Path
from typing import Dict
import joblib
import pandas as pd

from ml.stockout.classification.classifier import StockoutClassifierModel
from ml.stockout.evaluation.evaluator import evaluate_stockout_predictions


def train_stockout_model_artifact(
    train_df: pd.DataFrame,
    val_df: pd.DataFrame,
    artifact_path: Path,
    label_col: str = "is_stockout",
) -> Dict[str, object]:
    """Trains StockoutClassifierModel, evaluates on validation split, and persists joblib artifact."""
    clf = StockoutClassifierModel().fit(train_df, train_df[label_col])
    probs = clf.predict_proba(val_df)
    metrics = evaluate_stockout_predictions(val_df[label_col], probs)

    artifact_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(clf.backend_clf.model, artifact_path)
    return {"artifact_path": str(artifact_path), "metrics": metrics}
