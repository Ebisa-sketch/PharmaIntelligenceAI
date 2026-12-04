import json
from pathlib import Path
import pandas as pd

from app.ml.stockout_classifier import StockoutRiskClassifier
from ml.pipelines.training_pipeline import TrainingPipeline
from scripts.ml.evaluate_models import evaluate_models
from scripts.ml.prepare_training_data import build_forecasting_features, build_stockout_features
from scripts.ml.train_models import train_forecasting_model, train_stockout_model


PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent


def test_external_dataset_present_and_manifest_valid():
    ext_dir = PROJECT_ROOT / "data" / "external" / "pharma_sales"
    daily_csv = ext_dir / "salesdaily.csv"
    monthly_csv = ext_dir / "salesmonthly.csv"
    manifest_json = ext_dir / "manifest.json"

    assert daily_csv.exists()
    assert monthly_csv.exists()
    assert manifest_json.exists()

    manifest = json.loads(manifest_json.read_text(encoding="utf-8"))
    assert "salesdaily.csv" in manifest
    assert manifest["salesdaily.csv"]["rows_including_header"] >= 2000


def test_end_to_end_feature_prep_training_evaluation_and_loading(tmp_path: Path):
    processed_dir = tmp_path / "processed"
    interim_dir = tmp_path / "interim"
    artifacts_dir = tmp_path / "artifacts"

    forecast_df = build_forecasting_features(
        salesdaily_path=PROJECT_ROOT / "data" / "external" / "pharma_sales" / "salesdaily.csv",
        output_path=processed_dir / "forecasting_features.csv",
    )
    assert len(forecast_df) >= 10000
    assert {"lag_1d", "lag_7d", "lag_14d", "rolling_7d_mean", "rolling_30d_mean", "target_demand"}.issubset(
        forecast_df.columns
    )

    interim_df, stockout_df = build_stockout_features(
        raw_dir=PROJECT_ROOT / "data" / "raw",
        synthetic_dir=PROJECT_ROOT / "data" / "synthetic" / "sample_data",
        interim_path=interim_dir / "ethiopian_facility_monthly.csv",
        output_path=processed_dir / "stockout_features.csv",
    )
    assert len(interim_df) >= 500
    assert len(stockout_df) >= 500
    assert stockout_df["is_stockout"].nunique() == 2

    f_meta = train_forecasting_model(processed_dir, artifacts_dir / "forecasting")
    s_meta = train_stockout_model(processed_dir, artifacts_dir / "stockout")
    assert f_meta["status"] == "trained"
    assert s_meta["status"] == "trained"

    eval_report = evaluate_models(artifacts_dir, processed_dir, tmp_path / "eval_summary.json")
    assert "forecasting" in eval_report
    assert "stockout_classifier" in eval_report
    assert eval_report["stockout_classifier"]["metrics"]["roc_auc"] >= 0.85

    clf = StockoutRiskClassifier(artifact_path=artifacts_dir / "stockout" / "stockout_classifier.joblib")
    assert clf.loaded_from_artifact is True

    crit = clf.predict_risk(
        facility_id=1,
        facility_name="Tikur Anbessa",
        medicine_id=1,
        medicine_name="Amoxicillin 500mg",
        usable_stock=10.0,
        daily_consumption=10.0,
        lead_time_days=30.0,
        safety_stock=200.0,
    )
    safe = clf.predict_risk(
        facility_id=1,
        facility_name="Tikur Anbessa",
        medicine_id=1,
        medicine_name="Amoxicillin 500mg",
        usable_stock=5000.0,
        daily_consumption=10.0,
        lead_time_days=30.0,
        safety_stock=200.0,
    )
    assert crit["stockout_risk_score"] > safe["stockout_risk_score"]

    # Also verify TrainingPipeline runs cleanly on a slice of the real prepared features
    slice_df = stockout_df.head(120).assign(demand=stockout_df.head(120)["dsr_days"].clip(lower=1.0))
    pipe_res = TrainingPipeline().run(slice_df)
    assert pipe_res["forecasting"]["metrics"]["status"] == "trained"
    assert pipe_res["stockout"]["metrics"]["status"] == "trained"
