import pandas as pd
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
