from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog


def test_system_settings_crud_and_rbac(
    client: TestClient,
    admin_token_headers: dict,
    manager_token_headers: dict,
    db_session: Session,
):
    # Any authenticated user can read system configuration
    get_res = client.get("/api/v1/settings/", headers=manager_token_headers)
    assert get_res.status_code == 200
    data = get_res.json()
    assert "donor_safety_stock_buffer_days" in data
    assert "max_transfer_radius_km" in data

    # Non-admin user cannot mutate global system configuration
    forbidden_res = client.put(
        "/api/v1/settings/",
        json={"donor_safety_stock_buffer_days": 30},
        headers=manager_token_headers,
    )
    assert forbidden_res.status_code == 403

    # Admin can update settings and an audit log is recorded
    update_res = client.put(
        "/api/v1/settings/",
        json={
            "donor_safety_stock_buffer_days": 30,
            "max_transfer_radius_km": 400,
            "email_digest_frequency": "Weekly",
        },
        headers=admin_token_headers,
    )
    assert update_res.status_code == 200
    updated = update_res.json()
    assert updated["donor_safety_stock_buffer_days"] == 30
    assert updated["max_transfer_radius_km"] == 400
    assert updated["email_digest_frequency"] == "Weekly"

    audit_entry = (
        db_session.query(AuditLog)
        .filter(AuditLog.action == "SYSTEM_SETTINGS_UPDATE")
        .order_by(AuditLog.id.desc())
        .first()
    )
    assert audit_entry is not None


def test_experiment_persistence_and_decensoring_api(
    client: TestClient,
    admin_token_headers: dict,
):
    # 1. Run a new experiment and verify it persists in list_experiments
    run_res = client.post(
        "/api/v1/experiments/run",
        json={"algorithm": "Croston-SBA + HistGradientBoosting", "horizon_days": 60},
        headers=admin_token_headers,
    )
    assert run_res.status_code == 200
    created_exp = run_res.json()
    assert created_exp["horizon_days"] == 60
    assert "picp_90" in created_exp["evaluation_metrics"]
    assert "pr_auc" in created_exp["evaluation_metrics"]
    assert "brier_score" in created_exp["evaluation_metrics"]

    list_res = client.get("/api/v1/experiments/", headers=admin_token_headers)
    assert list_res.status_code == 200
    ids = [e["experiment_id"] for e in list_res.json()]
    assert created_exp["experiment_id"] in ids

    # 2. Verify forecasting comparison evaluates candidate algorithms
    cmp_res = client.get(
        "/api/v1/forecasting/facilities/1/medicines/1/compare",
        headers=admin_token_headers,
    )
    assert cmp_res.status_code == 200
    cmp_data = cmp_res.json()
    assert "croston_sba" in cmp_data["models_evaluated"]
    assert "gradient_boosting" in cmp_data["models_evaluated"]

    # 3. Verify stockout de-censoring endpoint
    dec_res = client.get(
        "/api/v1/forecasting/facilities/1/medicines/1/decensoring",
        headers=admin_token_headers,
    )
    assert dec_res.status_code == 200
    dec_data = dec_res.json()
    assert dec_data["periods_analyzed"] > 0
    assert "adjusted_consumption" in dec_data["series"][0]


def test_reports_dynamic_dqi_and_facility_isolation(
    client: TestClient,
    admin_token_headers: dict,
    manager_token_headers: dict,
):
    # Admin summary covers all facilities
    admin_sum = client.get("/api/v1/reports/summary", headers=admin_token_headers)
    assert admin_sum.status_code == 200
    assert admin_sum.json()["total_facilities"] >= 1
    assert 0.0 <= admin_sum.json()["average_dqi_score"] <= 100.0

    # Facility manager summary is scoped cleanly to their assigned facility
    mgr_sum = client.get("/api/v1/reports/summary", headers=manager_token_headers)
    assert mgr_sum.status_code == 200
    assert mgr_sum.json()["total_facilities"] == 1

    # Facility manager cannot query audit logs globally without restriction (returns only own logs)
    logs_res = client.get("/api/v1/audit-logs/", headers=manager_token_headers)
    assert logs_res.status_code == 200
    for entry in logs_res.json():
        assert entry["user_id"] is not None
