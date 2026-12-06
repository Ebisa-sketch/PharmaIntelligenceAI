"""Global feature importance ranking using estimator importances or permutation scoring."""

from __future__ import annotations

from typing import Any, Dict, List, Sequence
import numpy as np
from sklearn.inspection import permutation_importance


def compute_global_feature_importance(
    model: Any,
    X: np.ndarray,
    y: np.ndarray,
    feature_names: Sequence[str],
    random_state: int = 42,
) -> List[Dict[str, float | str]]:
    """Returns normalized global feature importance scores sorted descending."""
    if hasattr(model, "feature_importances_") and len(getattr(model, "feature_importances_")) == len(feature_names):
        raw = np.asarray(model.feature_importances_, dtype=float)
    else:
        perm = permutation_importance(model, X, y, n_repeats=5, random_state=random_state)
        raw = np.maximum(0.0, perm.importances_mean)

    total = float(np.sum(raw))
    items = [
        {
            "feature": name,
            "importance": round(float(raw[i] / total) if total > 0 else 0.0, 4),
        }
        for i, name in enumerate(feature_names)
    ]
    items.sort(key=lambda d: float(d["importance"]), reverse=True)
    return items
