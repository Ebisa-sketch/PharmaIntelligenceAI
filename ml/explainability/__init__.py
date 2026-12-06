"""Explainability subpackage: local attribution, global importance, conformal intervals, and NLG explanations."""

from ml.explainability.explanations.clinical_narrator import ClinicalExplanationNarrator
from ml.explainability.feature_importance.global_importance import compute_global_feature_importance
from ml.explainability.shap.tree_attribution import TreeAttributionExplainer
from ml.explainability.uncertainty.conformal_intervals import ConformalIntervalEstimator

__all__ = [
    "ClinicalExplanationNarrator",
    "ConformalIntervalEstimator",
    "TreeAttributionExplainer",
    "compute_global_feature_importance",
]
