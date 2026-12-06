"""Champion-challenger model comparison across rolling-origin forecasting benchmarks."""

from __future__ import annotations

from typing import Any, Dict, List, Sequence

from ml.evaluation.backtesting.rolling_origin import RollingOriginBacktester


def compare_forecasting_models(
    series: List[float],
    models: Sequence[str] = ("moving_average", "exponential_smoothing", "croston_sba", "ensemble"),
    initial_train_size: int = 6,
    horizon: int = 3,
    step_size: int = 2,
) -> Dict[str, Any]:
    """Benchmarks multiple forecasting models chronologically and ranks by WAPE."""
    backtester = RollingOriginBacktester(
        initial_train_size=initial_train_size,
        horizon=horizon,
        step_size=step_size,
    )
    results = [backtester.evaluate(series, model_type=m) for m in models]
    ranked = sorted(results, key=lambda r: (r["wape"], r["rmse"]))
    return {
        "champion_model": ranked[0]["model_type"] if ranked else None,
        "comparisons": ranked,
    }
