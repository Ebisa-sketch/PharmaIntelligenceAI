"""Rolling-Origin Walk-Forward Backtesting Engine per docs/06-ai-documentation/model-evaluation-plan.md."""

from pathlib import Path
import sys
from typing import Any, Dict, List
import numpy as np

backend_path = str(Path(__file__).resolve().parent.parent.parent.parent / "backend")
if backend_path not in sys.path:
    sys.path.insert(0, backend_path)

from app.ml.forecasting import DemandForecaster
from ml.common.metrics import calculate_picp


class RollingOriginBacktester:
    """Executes leak-free chronological walk-forward cross-validation over demand series."""

    def __init__(self, initial_train_size: int = 6, horizon: int = 3, step_size: int = 2):
        self.initial_train_size = initial_train_size
        self.horizon = horizon
        self.step_size = step_size
        self.forecaster = DemandForecaster()

    def evaluate(self, series: List[float], model_type: str = "ensemble") -> Dict[str, Any]:
        """Runs expanding-window chronological backtesting across all valid origins."""
        n = len(series)
        if n < self.initial_train_size + self.horizon:
            return {
                "model_type": model_type,
                "splits": 0,
                "rmse": 0.0,
                "mae": 0.0,
                "wape": 0.0,
                "mase": 0.0,
                "picp_90": 0.0,
                "split_details": [],
            }

        split_details: List[Dict[str, Any]] = []
        all_actuals: List[float] = []
        all_preds: List[float] = []
        all_lowers: List[float] = []
        all_uppers: List[float] = []
        naive_scales: List[float] = []

        for origin in range(self.initial_train_size, n - self.horizon + 1, self.step_size):
            train = series[:origin]
            actual = series[origin : origin + self.horizon]

            fc = self.forecaster.forecast(
                historical_series=train,
                horizon=self.horizon,
                model_override=None if model_type == "ensemble" else model_type,
            )
            preds = fc["point_forecasts"][: self.horizon]
            # Scale P10/P90 to approximate 90% interval (z=1.645 vs 1.28)
            lowers = [round(max(0.0, p * (1.0 - 1.645 * fc["uncertainty_score"])), 2) for p in preds]
            uppers = [round(p * (1.0 + 1.645 * fc["uncertainty_score"]), 2) for p in preds]

            err = np.asarray(actual, dtype=float) - np.asarray(preds, dtype=float)
            split_mae = float(np.mean(np.abs(err)))
            split_rmse = float(np.sqrt(np.mean(err**2)))
            split_picp = calculate_picp(actual, lowers, uppers)

            naive_diff = np.abs(np.diff(train))
            if len(naive_diff) > 0 and np.mean(naive_diff) > 0:
                naive_scales.append(float(np.mean(naive_diff)))

            split_details.append({
                "origin_index": origin,
                "train_length": len(train),
                "horizon": self.horizon,
                "mae": round(split_mae, 2),
                "rmse": round(split_rmse, 2),
                "picp_90": split_picp,
            })

            all_actuals.extend(actual)
            all_preds.extend(preds)
            all_lowers.extend(lowers)
            all_uppers.extend(uppers)

        actual_arr = np.asarray(all_actuals, dtype=float)
        pred_arr = np.asarray(all_preds, dtype=float)
        abs_err = np.abs(actual_arr - pred_arr)
        mae = float(np.mean(abs_err))
        rmse = float(np.sqrt(np.mean((actual_arr - pred_arr) ** 2)))
        total_actual = float(np.sum(actual_arr))
        wape = (float(np.sum(abs_err)) / total_actual * 100.0) if total_actual > 0 else 0.0
        mean_scale = float(np.mean(naive_scales)) if naive_scales else 1.0
        mase = mae / max(1e-6, mean_scale)
        picp_90 = calculate_picp(all_actuals, all_lowers, all_uppers)

        return {
            "model_type": model_type,
            "splits": len(split_details),
            "rmse": round(rmse, 2),
            "mae": round(mae, 2),
            "wape": round(min(100.0, wape), 2),
            "mase": round(mase, 3),
            "picp_90": picp_90,
            "split_details": split_details,
        }
