"""Probabilistic evaluation metrics wrapper for stockout classification models."""

from __future__ import annotations

from typing import Dict, Sequence

from ml.common.metrics import calculate_probabilistic_metrics


def evaluate_stockout_predictions(
    y_true: Sequence[int],
    y_prob: Sequence[float],
    threshold: float = 0.5,
) -> Dict[str, float]:
    """Computes PR-AUC, ROC-AUC, Brier Score, FDR, Precision, Recall, and F1."""
    return calculate_probabilistic_metrics(y_true=y_true, y_prob=y_prob, threshold=threshold)
