"""Training and serialization helper for the inventory anomaly detection model."""

from __future__ import annotations

from pathlib import Path
from typing import Sequence
import joblib
import pandas as pd

from ml.data_quality.anomaly_detection.detector import InventoryAnomalyDetector


def train_and_save_anomaly_detector(
    df: pd.DataFrame,
    feature_cols: Sequence[str],
    artifact_path: Path,
    contamination: float = 0.05,
) -> InventoryAnomalyDetector:
    """Fits an IsolationForest anomaly detector and writes it to disk."""
    detector = InventoryAnomalyDetector(contamination=contamination).fit(df, feature_cols)
    artifact_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(detector, artifact_path)
    return detector
