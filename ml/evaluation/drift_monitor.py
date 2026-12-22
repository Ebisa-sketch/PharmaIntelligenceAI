"""Model drift detection using Population Stability Index (PSI) and z-score mean shifts."""

from __future__ import annotations

from typing import Any, Dict, List
import numpy as np


def compute_psi(expected_proportions: List[float], bin_edges: List[float], actual_values: List[float]) -> float:
    """Computes Population Stability Index (PSI) between training reference bins and live observations."""
    if not actual_values or len(bin_edges) < 2 or not expected_proportions:
        return 0.0

    arr = np.asarray(actual_values, dtype=float)
    edges = np.asarray(bin_edges, dtype=float)
    # Extend outer edges so out-of-range live observations still fall into boundary bins
    edges[0] = min(edges[0], float(arr.min()) - 1e-6)
    edges[-1] = max(edges[-1], float(arr.max()) + 1e-6)

    actual_counts, _ = np.histogram(arr, bins=edges)
    actual_props = np.clip(actual_counts / max(1, len(arr)), 1e-4, 1.0)
    expected_props = np.clip(np.asarray(expected_proportions, dtype=float), 1e-4, 1.0)

    # Align length if edges had duplicate quantiles collapsed
    n = min(len(actual_props), len(expected_props))
    a_p = actual_props[:n]
    e_p = expected_props[:n]
    psi = float(np.sum((a_p - e_p) * np.log(a_p / e_p)))
    return round(max(0.0, psi), 4)


def evaluate_feature_drift(
    reference_stats: Dict[str, Dict[str, Any]],
    live_feature_vectors: List[List[float]],
    feature_names: List[str],
) -> Dict[str, Any]:
    """Evaluates per-feature PSI and standardized mean shift across live feature vectors."""
    if not live_feature_vectors:
        return {
            "status": "INSUFFICIENT_LIVE_SAMPLES",
            "n_live_samples": 0,
            "max_psi": 0.0,
            "retraining_recommended": False,
            "features": [],
        }

    matrix = np.asarray(live_feature_vectors, dtype=float)
    feature_reports: List[Dict[str, Any]] = []
    max_psi = 0.0

    for idx, name in enumerate(feature_names):
        ref = reference_stats.get(name)
        col = matrix[:, idx].tolist()
        live_mean = round(float(np.mean(col)), 4)
        if not ref:
            feature_reports.append(
                {
                    "feature": name,
                    "psi": 0.0,
                    "live_mean": live_mean,
                    "reference_mean": None,
                    "mean_shift_z": 0.0,
                    "status": "NO_REFERENCE",
                }
            )
            continue

        psi = compute_psi(
            expected_proportions=ref.get("expected_proportions", []),
            bin_edges=ref.get("bin_edges", []),
            actual_values=col,
        )
        ref_mean = float(ref.get("mean", 0.0))
        ref_std = max(1e-6, float(ref.get("std", 1.0)))
        z_shift = round(abs(live_mean - ref_mean) / ref_std, 3)
        max_psi = max(max_psi, psi)

        if psi >= 0.25 or z_shift >= 2.5:
            feat_status = "DRIFT_DETECTED"
        elif psi >= 0.10 or z_shift >= 1.5:
            feat_status = "WARNING"
        else:
            feat_status = "OK"

        feature_reports.append(
            {
                "feature": name,
                "psi": psi,
                "live_mean": live_mean,
                "reference_mean": round(ref_mean, 4),
                "mean_shift_z": z_shift,
                "status": feat_status,
            }
        )

    if any(f["status"] == "DRIFT_DETECTED" for f in feature_reports):
        overall_status = "DRIFT_DETECTED"
    elif any(f["status"] == "WARNING" for f in feature_reports):
        overall_status = "WARNING"
    else:
        overall_status = "OK"

    return {
        "status": overall_status,
        "n_live_samples": int(len(live_feature_vectors)),
        "max_psi": round(max_psi, 4),
        "retraining_recommended": overall_status == "DRIFT_DETECTED",
        "features": feature_reports,
    }
