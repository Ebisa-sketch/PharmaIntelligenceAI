import pandas as pd
from ml.common.metrics import calculate_picp, calculate_probabilistic_metrics
from ml.evaluation.backtesting.rolling_origin import RollingOriginBacktester
from ml.pipelines.training_pipeline import TrainingPipeline
from ml.pipelines.inference_pipeline import InferencePipeline


def test_training_pipeline():
    pipeline = TrainingPipeline()
    df = pd.DataFrame({
        "demand": [10.0, 15.0, 20.0, 18.0, 25.0],
        "is_stockout": [0, 0, 1, 0, 1],
        "dsr_lead_ratio": [1.2, 1.0, 0.4, 1.5, 0.2],
        "safety_buffer_ratio": [0.5, 0.2, -0.4, 0.8, -0.9],
        "dsr_days": [35.0, 30.0, 12.0, 45.0, 6.0],
        "p90_mean_ratio": [1.1, 1.2, 1.6, 1.1, 1.9],
        "demand_cv": [0.2, 0.25, 0.5, 0.18, 0.7],
        "hist_stockout_rate": [0.0, 0.1, 0.3, 0.0, 0.5],
    })

    result = pipeline.run(df)
    assert "forecasting" in result
    assert "stockout" in result
    assert result["forecasting"]["metrics"]["status"] == "trained"
    assert result["stockout"]["metrics"]["status"] == "trained"


def test_inference_pipeline():
    pipeline = InferencePipeline()
    features = pd.DataFrame({
        "usable_stock": [100.0, 5.0],
        "average_monthly_consumption": [60.0, 90.0],
        "lead_time_days": [30.0, 30.0],
        "minimum_stock_level": [20.0, 30.0],
    })

    output = pipeline.run(features)
    assert "forecast_demand" in output.columns
    assert "stockout_probability" in output.columns
    assert len(output) == 2
    # The second record with stock=5 and SS=30 should have higher stockout prob than stock=100
    assert output.iloc[1]["stockout_probability"] > output.iloc[0]["stockout_probability"]


def test_rolling_origin_backtester_and_calibration_metrics():
    series = [100.0, 110.0, 105.0, 115.0, 120.0, 118.0, 125.0, 130.0, 128.0, 135.0, 140.0, 138.0]
    backtester = RollingOriginBacktester(initial_train_size=6, horizon=2, step_size=2)
    res = backtester.evaluate(series, model_type="ensemble")
    assert res["splits"] == 3
    assert 0.0 <= res["picp_90"] <= 1.0
    assert res["rmse"] >= 0.0
    assert res["wape"] >= 0.0

    # Probabilistic calibration metrics
    y_true = [1, 1, 0, 0, 1, 0]
    y_prob = [0.92, 0.85, 0.12, 0.18, 0.78, 0.05]
    prob = calculate_probabilistic_metrics(y_true, y_prob)
    assert prob["pr_auc"] > 0.9
    assert prob["brier_score"] < 0.05
    assert prob["false_discovery_rate"] == 0.0
    assert calculate_picp([10, 20, 30], [8, 18, 35], [12, 22, 40]) == 0.6667
