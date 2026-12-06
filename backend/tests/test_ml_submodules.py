from datetime import date, timedelta
from pathlib import Path
import numpy as np
import pandas as pd

from ml.data_quality import (
    DataQualitySchemaValidator,
    InventoryAnomalyDetector,
    clean_inventory_records,
    evaluate_dqi,
    reconcile_bin_card,
)
from ml.data_quality.training.anomaly_trainer import train_and_save_anomaly_detector
from ml.evaluation import (
    assert_no_temporal_leakage,
    chronological_split,
    compare_forecasting_models,
    generate_evaluation_report,
)
from ml.expiry import (
    FEFOQueueComparator,
    WastageForecaster,
    calculate_batch_puse,
    remaining_shelf_life_days,
    score_batch_expiry_risk,
)
from ml.expiry.evaluation.expiry_evaluator import evaluate_fefo_wastage_reduction
from ml.explainability import (
    ClinicalExplanationNarrator,
    ConformalIntervalEstimator,
    TreeAttributionExplainer,
    compute_global_feature_importance,
)
from ml.forecasting import (
    BaselineForecaster,
    CrostonSBAForecaster,
    DecensoringPreprocessor,
    ForecastPredictor,
    GradientBoostingDemandForecaster,
    SequenceMLPForecaster,
    TSBForecaster,
    evaluate_forecast,
    train_forecasting_artifact,
)
from ml.stockout import (
    RuleBasedStockoutBaseline,
    STOCKOUT_FEATURES,
    StockoutClassifierModel,
    StockoutFeatureExtractor,
    StockoutPredictor,
    evaluate_stockout_predictions,
    label_stockout_events,
    train_stockout_model_artifact,
)


def test_ml_data_quality_modules(tmp_path: Path):
    df = pd.DataFrame(
        {
            "facility_code": ["eth-aa-01", "eth-aa-01", "eth-aa-02"],
            "medicine_code": ["med-amox", "med-amox", "med-para"],
            "quantity": [100.0, 100.0, 5000.0],
            "current_stock": [100.0, 100.0, 5000.0],
            "usable_stock": [100.0, 100.0, 4800.0],
            "expiry_date": ["2027-06-01", "2027-06-01", "2027-09-01"],
        }
    )
    cleaned = clean_inventory_records(df)
    assert len(cleaned) == 2

    val = DataQualitySchemaValidator().validate(cleaned)
    assert val["is_valid"] is True

    dqi = evaluate_dqi(cleaned)
    assert dqi["overall_dqi"] >= 90.0
    assert dqi["grade"] == "Grade A"

    rec = reconcile_bin_card(100.0, 50.0, 30.0, -5.0, 115.0)
    assert rec["is_reconciled"] is True

    detector = train_and_save_anomaly_detector(
        pd.DataFrame({"qty": [10, 12, 11, 13, 12, 11, 500]}),
        ["qty"],
        tmp_path / "anomaly.joblib",
        contamination=0.15,
    )
    flagged = detector.detect(pd.DataFrame({"qty": [11, 600]}))
    assert bool(flagged.iloc[1]["is_anomaly"]) is True


def test_ml_forecasting_and_evaluation_modules(tmp_path: Path):
    series = [100.0, 108.0, 104.0, 115.0, 120.0, 118.0, 125.0, 130.0, 128.0, 136.0, 142.0, 145.0]
    prep = DecensoringPreprocessor().prepare(
        [{"observed_consumption": v, "stockout_days": 0, "closing_stock": 50.0} for v in series]
    )
    assert len(prep["clean_series"]) == len(series)

    base = BaselineForecaster()
    assert len(base.naive(series, horizon=3)) == 3
    assert len(CrostonSBAForecaster().predict([0, 20, 0, 25, 0, 0, 30], horizon=2)) == 2
    assert len(TSBForecaster().predict([0, 20, 0, 25, 0, 0, 30], horizon=2)) == 2

    gbr = GradientBoostingDemandForecaster(lags=4).fit_series(series)
    assert len(gbr.predict_recursive(series, horizon=3)) == 3

    mlp = SequenceMLPForecaster(lags=4).fit_series(series)
    assert len(mlp.predict_recursive(series, horizon=3)) == 3

    df = pd.DataFrame(
        {
            "date": pd.date_range("2025-01-01", periods=30, freq="D"),
            "lag_1": np.arange(30, dtype=float),
            "target": np.arange(30, dtype=float) * 1.1 + 5.0,
        }
    )
    train_df, val_df, test_df = chronological_split(df, "date", 0.6, 0.2)
    assert_no_temporal_leakage(train_df, val_df, "date")
    assert len(test_df) > 0

    trained = train_forecasting_artifact(train_df, val_df, ["lag_1"], "target", tmp_path / "fc.joblib")
    preds = ForecastPredictor(Path(trained["artifact_path"])).predict_tabular(test_df[["lag_1"]])
    assert len(preds) == len(test_df)
    assert evaluate_forecast(test_df["target"].tolist(), preds)["mae"] >= 0.0

    cmp_res = compare_forecasting_models(series, models=("moving_average", "croston_sba", "ensemble"))
    assert cmp_res["champion_model"] is not None
    md = generate_evaluation_report({"forecast": trained["metrics"]}, tmp_path / "r.json", tmp_path / "r.md")
    assert "Model Evaluation Report" in md


def test_ml_stockout_expiry_and_explainability_modules(tmp_path: Path):
    raw_df = pd.DataFrame(
        {
            "usable_stock": [10.0, 20.0, 50.0, 400.0, 800.0, 1200.0, 5.0, 1500.0],
            "daily_consumption": [10.0, 10.0, 10.0, 8.0, 10.0, 10.0, 15.0, 8.0],
            "lead_time_days": [30.0] * 8,
            "safety_stock": [100.0] * 8,
            "demand_cv": [0.5, 0.4, 0.3, 0.2, 0.15, 0.1, 0.6, 0.1],
            "hist_stockout_rate": [0.4, 0.3, 0.2, 0.05, 0.0, 0.0, 0.5, 0.0],
        }
    )
    features = StockoutFeatureExtractor.transform(raw_df)
    labels = label_stockout_events(raw_df)
    features["is_stockout"] = labels
    assert labels.nunique() == 2

    baseline_probs = RuleBasedStockoutBaseline().predict_proba(features)
    assert baseline_probs.iloc[0] > baseline_probs.iloc[-1]

    res = train_stockout_model_artifact(features, features, tmp_path / "so.joblib")
    assert evaluate_stockout_predictions(labels, StockoutClassifierModel(Path(res["artifact_path"])).predict_proba(features))["roc_auc"] >= 0.9

    scored = StockoutPredictor(Path(res["artifact_path"])).predict(raw_df)
    assert scored.iloc[0]["stockout_probability"] > scored.iloc[-1]["stockout_probability"]

    # Explainability
    clf = StockoutClassifierModel(Path(res["artifact_path"])).backend_clf.model
    exp = TreeAttributionExplainer(clf, features[STOCKOUT_FEATURES].to_numpy(), STOCKOUT_FEATURES).explain_instance(
        features[STOCKOUT_FEATURES].iloc[0].to_numpy()
    )
    assert len(exp["attributions"]) == len(STOCKOUT_FEATURES)
    imp = compute_global_feature_importance(clf, features[STOCKOUT_FEATURES].to_numpy(), labels.to_numpy(), STOCKOUT_FEATURES)
    assert len(imp) == len(STOCKOUT_FEATURES)

    conformal = ConformalIntervalEstimator(alpha=0.1)
    conformal.calibrate([10, 12, 14, 16], [10.5, 11.0, 14.2, 15.0])
    cov = conformal.evaluate_coverage([11, 13], [11.2, 12.8])
    assert 0.0 <= cov["empirical_picp"] <= 1.0

    narr = ClinicalExplanationNarrator.narrate_forecast(
        "Amoxicillin 500mg",
        "Tikur Anbessa",
        {"cumulative_forecast": 300.0, "demand_category": "smooth", "model_type": "Ensemble", "horizon_months": 3},
        90.0,
    )
    assert "Amoxicillin 500mg" in narr["summary"]

    # Expiry
    today = date.today()
    batches = [
        {
            "id": 1,
            "batch_number": "B-EARLY",
            "manufacturing_date": (today - timedelta(days=200)).isoformat(),
            "expiry_date": (today + timedelta(days=40)).isoformat(),
            "quantity_remaining": 300.0,
            "unit_cost_etb": 10.0,
            "status": "Active",
        },
        {
            "id": 2,
            "batch_number": "B-LATE",
            "manufacturing_date": (today - timedelta(days=100)).isoformat(),
            "expiry_date": (today + timedelta(days=180)).isoformat(),
            "quantity_remaining": 500.0,
            "unit_cost_etb": 10.0,
            "status": "Active",
        },
    ]
    assert remaining_shelf_life_days(batches[0]["expiry_date"], today) == 40
    puse = calculate_batch_puse(300.0, 600.0, 5.0, 40, 10.0)
    assert puse["puse_units"] == 300.0
    assert score_batch_expiry_risk(40, 300.0, 10.0)["risk_level"] == "Critical"
    comp = FEFOQueueComparator().compare_with_fifo(batches, daily_consumption_rate=5.0, today=today)
    assert comp["fefo_wastage_units"] <= comp["fifo_wastage_units"]
    wastage = WastageForecaster().forecast_wastage(batches, daily_consumption_rate=5.0, horizon_months=6, today=today)
    assert wastage["projected_waste_units"] > 0
    reduction = evaluate_fefo_wastage_reduction(200.0, 50.0, 2000.0, 500.0)
    assert reduction["unit_reduction_pct"] == 75.0
