"""Local feature attribution engine for tree-based stockout and demand models."""

from __future__ import annotations

from typing import Any, Dict, List, Sequence
import numpy as np


class TreeAttributionExplainer:
    """
    Computes local baseline-referenced leave-one-feature-out perturbation attributions
    for tree/ensemble estimators (normalized to match exact model output delta).
    """

    def __init__(self, model: Any, background_X: np.ndarray, feature_names: Sequence[str]):
        self.model = model
        self.background = np.asarray(background_X, dtype=float)
        self.baseline_vector = np.mean(self.background, axis=0)
        self.feature_names = list(feature_names)

    def _predict_score(self, X: np.ndarray) -> np.ndarray:
        if hasattr(self.model, "predict_proba"):
            return self.model.predict_proba(X)[:, 1]
        return self.model.predict(X)

    def explain_instance(self, instance: np.ndarray) -> Dict[str, Any]:
        """Leave-one-feature-out attribution relative to empirical baseline vector."""
        x = np.asarray(instance, dtype=float).reshape(1, -1)
        base_pred = float(self._predict_score(self.baseline_vector.reshape(1, -1))[0])
        full_pred = float(self._predict_score(x)[0])

        raw_contribs: List[float] = []
        for idx in range(len(self.feature_names)):
            perturbed = self.baseline_vector.copy()
            perturbed[idx] = x[0, idx]
            delta = float(self._predict_score(perturbed.reshape(1, -1))[0]) - base_pred
            raw_contribs.append(delta)

        # Normalize contributions proportionally to match exact (full_pred - base_pred) additivity
        total_raw = sum(raw_contribs)
        target_delta = full_pred - base_pred
        scale = (target_delta / total_raw) if abs(total_raw) > 1e-9 else 1.0

        attributions = [
            {
                "feature": name,
                "value": round(float(x[0, idx]), 4),
                "contribution": round(raw_contribs[idx] * scale, 4),
                "direction": "increases_risk" if raw_contribs[idx] * scale >= 0 else "decreases_risk",
            }
            for idx, name in enumerate(self.feature_names)
        ]
        attributions.sort(key=lambda item: abs(item["contribution"]), reverse=True)
        return {
            "method": "leave_one_feature_out_baseline_perturbation",
            "baseline_score": round(base_pred, 4),
            "predicted_score": round(full_pred, 4),
            "attributions": attributions,
        }
