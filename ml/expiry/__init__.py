"""Expiry prevention subpackage: shelf-life math, FEFO queuing, wastage forecasting, risk scoring, and evaluation."""

from ml.expiry.calculations.shelf_life import calculate_batch_puse, remaining_shelf_life_days
from ml.expiry.evaluation.expiry_evaluator import evaluate_fefo_wastage_reduction
from ml.expiry.fefo.queue_simulator import FEFOQueueComparator
from ml.expiry.forecasting.wastage_forecaster import WastageForecaster
from ml.expiry.risk_estimation.risk_scorer import score_batch_expiry_risk

__all__ = [
    "FEFOQueueComparator",
    "WastageForecaster",
    "calculate_batch_puse",
    "evaluate_fefo_wastage_reduction",
    "remaining_shelf_life_days",
    "score_batch_expiry_risk",
]
