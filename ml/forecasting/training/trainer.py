"""Training orchestrator saving HistGradientBoosting demand forecasting artifacts."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Sequence
import joblib
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

from ml.forecasting.evaluation.evaluator import evaluate_forecast


def train_forecasting_artifact(
    train_df: pd.DataFrame,
    val_df: pd.DataFrame,
    feature_cols: Sequence[str],
    target_col: str,
    artifact_path: Path,
    random_state: int = 42,
) -> Dict[str, object]:
    """Fits HistGradientBoostingRegressor chronologically and persists artifact + validation metrics."""
    model = HistGradientBoostingRegressor(max_iter=200, max_depth=6, random_state=random_state)
    model.fit(train_df[list(feature_cols)], train_df[target_col])
    preds = model.predict(val_df[list(feature_cols)]).clip(min=0.0)
    metrics = evaluate_forecast(val_df[target_col].to_numpy(), preds)

    artifact_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, artifact_path)
    return {"artifact_path": str(artifact_path), "metrics": metrics}
