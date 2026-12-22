"""Tests for clinical cost-tuned calibration, PSI drift monitoring, model governance, and external validation."""

from pathlib import Path
import pandas as pd
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session


def test_cost_tuned_calibration_and_reference_stats(tmp_path: Path):
    from scripts.ml.prepare_training_data import build_stockout_features
    from scripts.ml.train_models import train_stockout_model

    project_root = Path(__file__).resolve().parent.parent.parent.parent
    data_dir = tmp_path / "processed"
    interim_dir = tmp_path / "interim"
    artifacts_dir = tmp_path / "artifacts"

    build_stockout_features(
        raw_dir=project_root / "data" / "raw",
        synthetic_dir=project_root / "data" / "synthetic" / "sample_data",
        interim_path=interim_dir / "ethiopian_facility_monthly.csv",
        output_path=data_dir / "stockout_features.csv",
    )
    meta = train_stockout_model(data_dir, artifacts_dir / "stockout")

    assert meta["calibration"]["method"] == "platt_sigmoid_cv3"
    assert meta["calibration"]["clinical_cost_ratio_fn_to_fp"] == 5.0
    assert 0.05 <= meta["calibration"]["optimal_threshold"] <= 0.90
    assert "expected_calibration_error" in meta["holdout_metrics"]
    assert "dsr_days" in meta["feature_reference_stats"]
    assert len(meta["feature_reference_stats"]["dsr_days"]["bin_edges"]) >= 2


def test_psi_drift_detection_unit_and_endpoint(
    client: TestClient, admin_token_headers: dict
):
    from ml.evaluation.drift_monitor import evaluate_feature_drift

    ref_stats = {
        "dsr_days": {
            "mean": 30.0,
            "std": 5.0,
            "bin_edges": [0.0, 20.0, 30.0, 40.0, 60.0],
            "expected_proportions": [0.25, 0.25, 0.25, 0.25],
        }
    }
    ok_res = evaluate_feature_drift(
        reference_stats=ref_stats,
        live_feature_vectors=[[10.0], [25.0], [35.0], [45.0]],
        feature_names=["dsr_days"],
    )
    assert ok_res["status"] == "OK"
    assert ok_res["retraining_recommended"] is False

    drift_res = evaluate_feature_drift(
        reference_stats=ref_stats,
        live_feature_vectors=[[120.0], [130.0], [140.0], [150.0]],
        feature_names=["dsr_days"],
    )
    assert drift_res["status"] == "DRIFT_DETECTED"
    assert drift_res["retraining_recommended"] is True

    resp = client.get("/api/v1/experiments/drift", headers=admin_token_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert "status" in body
    assert "features" in body


def test_model_governance_lifecycle_and_rbac(
    client: TestClient,
    db_session: Session,
    admin_token_headers: dict,
    manager_token_headers: dict,
):
    # Non-admin/non-analyst cannot register model versions
    denied = client.post(
        "/api/v1/experiments/governance/register",
        headers=manager_token_headers,
        json={
            "model_name": "stockout_classifier",
            "version": "1.1.0-rc1",
            "artifact_path": "models/artifacts/stockout/stockout_classifier.joblib",
            "artifact_sha256": "a" * 64,
        },
    )
    assert denied.status_code == 403

    reg1 = client.post(
        "/api/v1/experiments/governance/register",
        headers=admin_token_headers,
        json={
            "model_name": "stockout_classifier",
            "version": "1.1.0-v1",
            "artifact_path": "models/artifacts/stockout/stockout_classifier.joblib",
            "artifact_sha256": "a" * 64,
            "metrics": {"roc_auc": 0.96},
        },
    )
    assert reg1.status_code == 201
    v1_id = reg1.json()["id"]
    assert reg1.json()["governance_status"] == "Staging"

    # Cannot activate unapproved Staging version
    bad_act = client.post(
        f"/api/v1/experiments/governance/{v1_id}/activate",
        headers=admin_token_headers,
    )
    assert bad_act.status_code == 409

    # Approve and activate v1
    app1 = client.post(
        f"/api/v1/experiments/governance/{v1_id}/approve",
        headers=admin_token_headers,
        json={"notes": "Baseline candidate approved"},
    )
    assert app1.status_code == 200
    assert app1.json()["governance_status"] == "Approved"

    act1 = client.post(
        f"/api/v1/experiments/governance/{v1_id}/activate",
        headers=admin_token_headers,
    )
    assert act1.status_code == 200
    assert act1.json()["is_active"] is True
    assert act1.json()["governance_status"] == "Active"

    # Register, approve, and activate v2, then roll back to v1
    reg2 = client.post(
        "/api/v1/experiments/governance/register",
        headers=admin_token_headers,
        json={
            "model_name": "stockout_classifier",
            "version": "1.1.0-v2",
            "artifact_path": "models/artifacts/stockout/stockout_classifier.joblib",
            "artifact_sha256": "b" * 64,
        },
    )
    v2_id = reg2.json()["id"]
    assert client.post(f"/api/v1/experiments/governance/{v2_id}/approve", headers=admin_token_headers).status_code == 200
    assert client.post(f"/api/v1/experiments/governance/{v2_id}/activate", headers=admin_token_headers).status_code == 200

    rb = client.post(
        f"/api/v1/experiments/governance/{v1_id}/rollback",
        headers=admin_token_headers,
        json={"notes": "Drift observed on v2"},
    )
    assert rb.status_code == 200
    assert rb.json()["is_active"] is True
    assert rb.json()["governance_status"] == "Active"


def test_pilot_outcomes_and_external_cohort_validation_gate(
    client: TestClient,
    admin_token_headers: dict,
    tmp_path: Path,
):
    pilot_resp = client.get("/api/v1/experiments/pilot-outcomes", headers=admin_token_headers)
    assert pilot_resp.status_code == 200
    pilot = pilot_resp.json()
    assert pilot["measurement_source"] == "live_operational_database"
    assert "stockout_rate_pct" in pilot
    assert "expired_waste_value_etb" in pilot

    from scripts.ml.validate_external_cohort import validate_external_cohort

    project_root = Path(__file__).resolve().parent.parent.parent.parent
    cohort_csv = tmp_path / "external_cohort.csv"
    rows = []
    for i in range(120):
        fac = f"ETH-EXT-{(i % 4) + 1:02d}"
        is_so = 1 if i % 4 == 0 else 0
        rows.append(
            {
                "facility_code": fac,
                "dsr_lead_ratio": 0.15 if is_so else 2.2,
                "safety_buffer_ratio": -0.7 if is_so else 1.2,
                "dsr_days": 3.0 if is_so else 60.0,
                "p90_mean_ratio": 1.8 if is_so else 1.1,
                "demand_cv": 0.6 if is_so else 0.15,
                "hist_stockout_rate": 0.35 if is_so else 0.0,
                "is_stockout": is_so,
            }
        )
    pd.DataFrame(rows).to_csv(cohort_csv, index=False)

    # Without institutional approval ref, must remain NOT_CLINICALLY_VALIDATED
    unapproved = validate_external_cohort(
        cohort_csv=cohort_csv,
        artifacts_dir=project_root / "models" / "artifacts",
        institutional_approval_ref=None,
    )
    assert unapproved["gates_passed"] is False
    assert unapproved["clinical_validation_status"] == "NOT_CLINICALLY_VALIDATED_PENDING_APPROVAL"

    # With institutional approval ref and passing metrics, marks CLINICALLY_VALIDATED_EXTERNAL
    approved = validate_external_cohort(
        cohort_csv=cohort_csv,
        artifacts_dir=project_root / "models" / "artifacts",
        institutional_approval_ref="MOH-ETH-IRB-2026-001",
    )
    assert approved["gates_passed"] is True
    assert approved["clinical_validation_status"] == "CLINICALLY_VALIDATED_EXTERNAL"
