"""Evaluation subpackage: temporal validation, backtesting, model comparison, and reporting."""

from ml.evaluation.backtesting.rolling_origin import RollingOriginBacktester
from ml.evaluation.model_comparison.comparator import compare_forecasting_models
from ml.evaluation.reports.report_generator import generate_evaluation_report
from ml.evaluation.validation.temporal_split import assert_no_temporal_leakage, chronological_split

__all__ = [
    "RollingOriginBacktester",
    "assert_no_temporal_leakage",
    "chronological_split",
    "compare_forecasting_models",
    "generate_evaluation_report",
]
