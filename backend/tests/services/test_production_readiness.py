import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.core.security import create_password_reset_token, get_password_hash
from app.database.base import Base
from app.database.bootstrap import bootstrap_initial_data
from app.models import Facility, Role, User


def test_production_security_guard_rejects_insecure_defaults():
    insecure = Settings(
        ENVIRONMENT="production",
        DEBUG=False,
        SECRET_KEY="default-insecure-secret-key-change-in-production-32-bytes",
    )
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        insecure.validate_production_security()

    debug_prod = Settings(
        ENVIRONMENT="production",
        DEBUG=True,
        SECRET_KEY="a" * 48,
    )
    with pytest.raises(RuntimeError, match="DEBUG"):
        debug_prod.validate_production_security()

    valid_prod = Settings(
        ENVIRONMENT="production",
        DEBUG=False,
        SECRET_KEY="x" * 48,
    )
    valid_prod.validate_production_security()


def test_bootstrap_initial_data_is_idempotent():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    with SessionLocal() as db:
        first = bootstrap_initial_data(db)
        assert first["roles_created"] == 5
        assert first["facilities_created"] == 1
        assert first["users_created"] == 1
        assert db.query(Role).count() == 5
        assert db.query(Facility).count() == 1
        assert db.query(User).count() == 1

        second = bootstrap_initial_data(db)
        assert second == {"roles_created": 0, "facilities_created": 0, "users_created": 0}


def test_forgot_and_reset_password_endpoints(client: TestClient, db_session):
    role = db_session.query(Role).filter_by(name="pharmacy_manager").first()
    user = User(
        email="reset_flow_user@pharmaintelligence.et",
        full_name="Reset Flow Pharmacist",
        hashed_password=get_password_hash("InitialPass123!"),
        is_active=True,
        role_id=role.id,
        facility_id=1,
    )
    db_session.add(user)
    db_session.commit()

    forgot_res = client.post(
        "/api/v1/auth/forgot-password",
        json={"email": "reset_flow_user@pharmaintelligence.et"},
    )
    assert forgot_res.status_code == 200
    assert forgot_res.json()["status"] == "accepted"

    bad_reset = client.post(
        "/api/v1/auth/reset-password",
        json={"token": "not-a-valid-token", "new_password": "NewStrongPassword123!"},
    )
    assert bad_reset.status_code == 400

    valid_token = create_password_reset_token("reset_flow_user@pharmaintelligence.et")
    good_reset = client.post(
        "/api/v1/auth/reset-password",
        json={"token": valid_token, "new_password": "NewStrongPassword123!"},
    )
    assert good_reset.status_code == 200
    assert good_reset.json()["status"] == "success"

    login_res = client.post(
        "/api/v1/auth/login/json",
        json={"email": "reset_flow_user@pharmaintelligence.et", "password": "NewStrongPassword123!"},
    )
    assert login_res.status_code == 200


def test_production_security_rejects_example_placeholders():
    from app.core.config import Settings

    example_secret = Settings(
        ENVIRONMENT="production",
        DEBUG=False,
        SECRET_KEY="replace-with-at-least-32-chars-random-secret-key",
    )
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        example_secret.validate_production_security()

    example_pw = Settings(
        ENVIRONMENT="production",
        DEBUG=False,
        SECRET_KEY="x" * 48,
        INITIAL_ADMIN_PASSWORD="ReplaceWithStrongAdminPassword123!",
    )
    with pytest.raises(RuntimeError, match="INITIAL_ADMIN_PASSWORD"):
        example_pw.validate_production_security()


def test_tsv_import_and_facility_soft_delete(client: TestClient, admin_token_headers: dict, db_session):
    import io

    tsv_content = b"medicine_code\tbatch_number\texpiry_date\tquantity\nMED-AMX-500\tTSV-LOT-1\t2027-06-01\t100\n"
    res = client.post(
        "/api/v1/imports/preview",
        headers=admin_token_headers,
        files={"file": ("ledger.tsv", io.BytesIO(tsv_content), "text/tab-separated-values")},
    )
    assert res.status_code == 200
    assert res.json()["total_rows"] == 1
    assert res.json()["estimated_valid_rows"] == 1

    fac = Facility(
        code="ETH-SOFT-DEL",
        name="Soft Delete Test Facility",
        facility_type="Health Center",
        region="Oromia",
        is_active=True,
    )
    db_session.add(fac)
    db_session.commit()
    fac_id = fac.id

    del_res = client.delete(f"/api/v1/facilities/{fac_id}", headers=admin_token_headers)
    assert del_res.status_code == 204
    db_session.expire_all()
    persisted = db_session.get(Facility, fac_id)
    assert persisted is not None
    assert persisted.is_active is False


def test_optimizer_storage_capacity_and_fixed_route_cost():
    from datetime import date, timedelta
    from app.ml.redistribution_optimizer import MILPRedistributionOptimizer

    today = date.today()
    optimizer = MILPRedistributionOptimizer(
        max_distance_km=200.0,
        min_shelf_life_days=30,
        fixed_route_cost=120.0,
        units_per_m3=100.0,
    )
    facilities = [
        {"id": 1, "name": "Donor", "latitude": 9.00, "longitude": 38.70, "storage_capacity_m3": 100.0},
        {"id": 2, "name": "Small Clinic", "latitude": 9.04, "longitude": 38.73, "storage_capacity_m3": 2.0},
    ]
    medicines = [{"id": 1, "name": "Amoxicillin", "minimum_stock_level": 500.0}]
    inventories = [
        {"id": 1, "facility_id": 1, "medicine_id": 1, "usable_stock": 2000.0},
        {"id": 2, "facility_id": 2, "medicine_id": 1, "usable_stock": 150.0},
    ]
    batches = [
        {
            "id": 101,
            "facility_id": 1,
            "medicine_id": 1,
            "batch_number": "CAP-01",
            "expiry_date": today + timedelta(days=180),
            "quantity_remaining": 1500.0,
            "unit_cost_etb": 5.0,
            "status": "Active",
        }
    ]
    result = optimizer.solve(facilities, medicines, inventories, batches, today=today)
    # Recipient capacity is 2.0 * 100 = 200 units, current stock is 150 -> max headroom is 50 units
    assert len(result["allocations"]) == 1
    alloc = result["allocations"][0]
    assert alloc["quantity_recommended"] <= 50.0
    assert alloc["estimated_transfer_cost_etb"] >= 120.0


def test_stockout_classifier_returns_numeric_tree_attributions():
    from app.ml.stockout_classifier import StockoutRiskClassifier

    clf = StockoutRiskClassifier()
    risk = clf.predict_risk(
        facility_id=1,
        facility_name="TASH",
        medicine_id=1,
        medicine_name="Amoxicillin",
        usable_stock=50.0,
        daily_consumption=10.0,
        lead_time_days=30.0,
        safety_stock=300.0,
    )
    attrs = risk["feature_attributions"]
    assert len(attrs) == 6
    assert all(isinstance(a["contribution"], float) for a in attrs)


def test_run_with_concurrency_retry_does_not_mask_schema_operational_errors(db_session):
    from sqlalchemy.exc import OperationalError
    from app.core.exceptions import ConcurrentModificationException
    from app.services.inventory_service import run_with_concurrency_retry

    def failing_schema_op():
        raise OperationalError("SELECT 1", {}, Exception("no such column: facilities.has_cold_chain"))

    with pytest.raises(OperationalError, match="no such column"):
        run_with_concurrency_retry(db_session, failing_schema_op)

    attempts = {"count": 0}

    def failing_lock_op():
        attempts["count"] += 1
        raise OperationalError("UPDATE inventories", {}, Exception("database is locked"))

    with pytest.raises(ConcurrentModificationException):
        run_with_concurrency_retry(db_session, failing_lock_op, max_attempts=2)
    assert attempts["count"] == 2


def test_regional_isolation_and_service_authorization(client, db_session):
    from datetime import date, timedelta
    from app.core.exceptions import ForbiddenActionException
    from app.core.security import create_access_token, get_password_hash
    from app.models.facility import Facility
    from app.models.inventory import Inventory
    from app.models.medicine import Medicine
    from app.models.recommendation import RedistributionRecommendation
    from app.models.role import Role
    from app.models.user import User
    from app.schemas.recommendation import RedistributionOptimizationRun
    from app.services.redistribution_service import RedistributionService

    reg_role = db_session.query(Role).filter_by(name="regional_manager").first()
    if not reg_role:
        reg_role = Role(name="regional_manager", description="Regional Manager")
        db_session.add(reg_role)
        db_session.flush()

    pharm_role = db_session.query(Role).filter_by(name="pharmacy_manager").first()

    fac_oromia = db_session.query(Facility).filter_by(code="ETH-ORO-ISO-1").first()
    if not fac_oromia:
        fac_oromia = Facility(
            code="ETH-ORO-ISO-1",
            name="Oromia Isolation Hospital",
            facility_type="General Hospital",
            region="Oromia",
            latitude=8.54,
            longitude=39.27,
            storage_capacity_m3=500.0,
            is_active=True,
        )
        db_session.add(fac_oromia)

    fac_amhara = db_session.query(Facility).filter_by(code="ETH-AMH-ISO-2").first()
    if not fac_amhara:
        fac_amhara = Facility(
            code="ETH-AMH-ISO-2",
            name="Amhara External Hospital",
            facility_type="General Hospital",
            region="Amhara",
            latitude=11.59,
            longitude=37.39,
            storage_capacity_m3=500.0,
            is_active=True,
        )
        db_session.add(fac_amhara)
    db_session.flush()

    reg_user = db_session.query(User).filter_by(email="oromia_reg_iso@test.et").first()
    if not reg_user:
        reg_user = User(
            email="oromia_reg_iso@test.et",
            full_name="Oromia Regional Manager",
            hashed_password=get_password_hash("RegSecret123!"),
            is_active=True,
            role_id=reg_role.id,
            facility_id=fac_oromia.id,
        )
        db_session.add(reg_user)

    pharm_user = db_session.query(User).filter_by(email="oromia_pharm_iso@test.et").first()
    if not pharm_user:
        pharm_user = User(
            email="oromia_pharm_iso@test.et",
            full_name="Oromia Pharmacy Manager",
            hashed_password=get_password_hash("PharmSecret123!"),
            is_active=True,
            role_id=pharm_role.id,
            facility_id=fac_oromia.id,
        )
        db_session.add(pharm_user)

    med = db_session.query(Medicine).first()
    inv_amh = (
        db_session.query(Inventory)
        .filter_by(facility_id=fac_amhara.id, medicine_id=med.id)
        .first()
    )
    if not inv_amh:
        inv_amh = Inventory(
            facility_id=fac_amhara.id,
            medicine_id=med.id,
            current_stock=500.0,
            reserved_stock=0.0,
            usable_stock=500.0,
            average_monthly_consumption=100.0,
            stock_status="Optimal",
        )
        db_session.add(inv_amh)

    ext_rec = (
        db_session.query(RedistributionRecommendation)
        .filter_by(source_facility_id=fac_amhara.id, target_facility_id=fac_oromia.id)
        .first()
    )
    if not ext_rec:
        ext_rec = RedistributionRecommendation(
            source_facility_id=fac_amhara.id,
            target_facility_id=fac_oromia.id,
            medicine_id=med.id,
            quantity_recommended=50.0,
            transport_distance_km=210.0,
            estimated_transfer_cost_etb=250.0,
            prevented_wastage_cost_etb=1200.0,
            status="Pending",
            priority="High",
            rationale="Cross-region isolation test transfer",
        )
        db_session.add(ext_rec)
    db_session.commit()

    reg_headers = {"Authorization": f"Bearer {create_access_token(reg_user.id)}"}
    pharm_headers = {"Authorization": f"Bearer {create_access_token(pharm_user.id)}"}

    # Pharmacy manager cannot trigger MILP network optimization via API or service layer
    resp = client.post("/api/v1/redistribution/optimize", json={}, headers=pharm_headers)
    assert resp.status_code == 403

    svc = RedistributionService(db_session)
    with pytest.raises(ForbiddenActionException):
        svc.optimize_and_generate_recommendations(
            RedistributionOptimizationRun(), user_id=pharm_user.id, actor=pharm_user
        )

    # Regional manager cannot optimize external region via API or service layer
    resp = client.post(
        "/api/v1/redistribution/optimize", json={"region": "Amhara"}, headers=reg_headers
    )
    assert resp.status_code == 403
    with pytest.raises(ForbiddenActionException):
        svc.optimize_and_generate_recommendations(
            RedistributionOptimizationRun(region="Amhara"), user_id=reg_user.id, actor=reg_user
        )

    # Regional manager CAN optimize within their own region
    resp = client.post("/api/v1/redistribution/optimize", json={}, headers=reg_headers)
    assert resp.status_code == 200

    # Regional manager cannot read external-region facility inventory or cross-region transfers
    inv_resp = client.get(f"/api/v1/inventory?facility_id={fac_amhara.id}", headers=reg_headers)
    assert inv_resp.status_code == 403

    rec_resp = client.get(f"/api/v1/redistribution/recommendations/{ext_rec.id}", headers=reg_headers)
    assert rec_resp.status_code == 403


def test_trusted_proxy_client_ip_extraction():
    from types import SimpleNamespace
    from app.core.security import extract_client_ip

    # Untrusted peer spoofing X-Forwarded-For must be ignored
    untrusted_req = SimpleNamespace(
        client=SimpleNamespace(host="203.0.113.55"),
        headers={"x-forwarded-for": "198.51.100.9"},
    )
    assert extract_client_ip(untrusted_req) == "203.0.113.55"

    # Trusted proxy peer (127.0.0.1 / Docker private subnet) resolves real client hop
    trusted_req = SimpleNamespace(
        client=SimpleNamespace(host="127.0.0.1"),
        headers={"x-forwarded-for": "198.51.100.9, 172.16.0.4"},
    )
    assert extract_client_ip(trusted_req) == "198.51.100.9"


def test_account_lockout_and_ml_input_validation(client):
    from app.core.config import settings
    from app.core.security import account_lockout_limiter
    from app.ml.forecasting import DemandForecaster
    from app.ml.stockout_classifier import StockoutRiskClassifier

    test_email = "lockout_probe@pharmaintelligence.et"
    lock_key = f"email:{test_email}"
    account_lockout_limiter.reset(lock_key)

    for _ in range(settings.ACCOUNT_LOCKOUT_MAX_ATTEMPTS):
        r = client.post(
            "/api/v1/auth/login/json",
            json={"email": test_email, "password": "WrongPassword!999"},
        )
        assert r.status_code == 401

    locked_resp = client.post(
        "/api/v1/auth/login/json",
        json={"email": test_email, "password": "WrongPassword!999"},
    )
    assert locked_resp.status_code == 429
    account_lockout_limiter.reset(lock_key)

    # Stockout classifier & DemandForecaster sanitize NaN/Inf/negative inputs cleanly
    clf = StockoutRiskClassifier()
    risk = clf.predict_risk(
        facility_id=1,
        facility_name="TASH",
        medicine_id=1,
        medicine_name="Amoxicillin",
        usable_stock=float("nan"),
        daily_consumption=float("-5"),
        lead_time_days=float("inf"),
        safety_stock=-10.0,
    )
    assert 0.0 <= risk["stockout_risk_score"] <= 1.0
    assert "advisory_notice" in risk["model_provenance"]

    forecaster = DemandForecaster()
    fc = forecaster.forecast([10.0, float("nan"), -4.0, float("inf"), 15.0], horizon=40)
    assert fc["horizon_months"] == 24
    assert len(fc["point_forecasts"]) == 24
    assert all(val >= 0.0 for val in fc["point_forecasts"])


def test_experiments_benchmark_provenance_and_facility_scoping(
    client, manager_token_headers, admin_token_headers
):
    bench = client.get("/api/v1/experiments/benchmarks", headers=admin_token_headers)
    assert bench.status_code == 200
    bench_json = bench.json()
    assert bench_json["provenance"]["real_world_clinical_validation"] is False

    mgr_exp = client.post(
        "/api/v1/experiments/run",
        json={"horizon_days": 90},
        headers=manager_token_headers,
    )
    assert mgr_exp.status_code == 200
    assert mgr_exp.json()["evaluation_metrics"]["facilities_evaluated"] == 1


def test_async_experiment_execution_and_status_polling(client, manager_token_headers):
    res_queued = client.post(
        "/api/v1/experiments/run-async",
        json={"algorithm": "HistGradientBoosting + Croston-SBA Ensemble", "horizon_days": 30},
        headers=manager_token_headers,
    )
    assert res_queued.status_code == 202
    queued = res_queued.json()
    assert queued["status"] == "Running"
    exp_id = queued["experiment_id"]

    res_status = client.get(f"/api/v1/experiments/{exp_id}", headers=manager_token_headers)
    assert res_status.status_code == 200
    completed = res_status.json()
    assert completed["experiment_id"] == exp_id
    assert completed["status"] == "Completed"
    assert completed["evaluation_metrics"]["facilities_evaluated"] == 1


def test_audit_log_orm_immutability_and_bootstrap_requires_alembic(db_session, tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.core.exceptions import ForbiddenActionException
    from app.database import bootstrap as bootstrap_mod
    from app.database import connection as conn_mod
    from app.models.audit_log import AuditLog

    row = AuditLog(action="IMMUTABILITY_PROBE", entity_type="AuditLog", entity_id="probe")
    db_session.add(row)
    db_session.commit()

    row.action = "TAMPERED_ACTION"
    with pytest.raises(ForbiddenActionException, match="immutable"):
        db_session.commit()
    db_session.rollback()

    db_session.delete(row)
    with pytest.raises(ForbiddenActionException, match="immutable"):
        db_session.commit()
    db_session.rollback()

    # bootstrap.main() must fail cleanly on an un-migrated empty DB instead of calling create_all
    empty_db = tmp_path / "unmigrated.db"
    temp_engine = create_engine(f"sqlite:///{empty_db}")
    monkeypatch.setattr(conn_mod, "engine", temp_engine)
    monkeypatch.setattr(conn_mod, "SessionLocal", sessionmaker(bind=temp_engine))
    with pytest.raises(RuntimeError, match="alembic upgrade head"):
        bootstrap_mod.main()
    temp_engine.dispose()


def test_async_redistribution_optimize_and_paginated_endpoints(
    client, admin_token_headers, manager_token_headers
):
    # Pharmacy manager cannot queue async optimization
    denied = client.post(
        "/api/v1/redistribution/optimize-async", json={}, headers=manager_token_headers
    )
    assert denied.status_code == 403

    # Admin queues async optimization and polls job status
    queued_resp = client.post(
        "/api/v1/redistribution/optimize-async", json={}, headers=admin_token_headers
    )
    assert queued_resp.status_code == 202
    queued = queued_resp.json()
    assert queued["status"] == "Running"
    job_id = queued["job_id"]

    job_resp = client.get(
        f"/api/v1/redistribution/optimize-jobs/{job_id}", headers=admin_token_headers
    )
    assert job_resp.status_code == 200
    job = job_resp.json()
    assert job["job_id"] == job_id
    assert job["status"] == "Completed"
    assert isinstance(job["recommendations"], list)

    # Server-side pagination endpoints return accurate totals and envelope fields
    recs_page = client.get(
        "/api/v1/redistribution/recommendations/paginated?page=1&page_size=5",
        headers=admin_token_headers,
    )
    assert recs_page.status_code == 200
    recs_data = recs_page.json()
    assert {"items", "total", "page", "page_size", "total_pages"} <= recs_data.keys()
    assert recs_data["page"] == 1
    assert recs_data["page_size"] == 5

    audit_page = client.get(
        "/api/v1/audit-logs/paginated?page=1&page_size=5",
        headers=admin_token_headers,
    )
    assert audit_page.status_code == 200
    audit_data = audit_page.json()
    assert {"items", "total", "page", "page_size", "total_pages"} <= audit_data.keys()
    assert audit_data["total"] >= 1
    assert len(audit_data["items"]) <= 5


def test_user_provisioning_supports_all_canonical_roles_and_aliases(
    client, db_session, admin_token_headers
):
    from app.models.role import Role

    for name in ("pharmacy_manager", "regional_manager", "data_analyst", "auditor", "admin"):
        if not db_session.query(Role).filter_by(name=name).first():
            db_session.add(Role(name=name, description=name))
    db_session.commit()

    cases = [
        ("prov_inv@sec.et", "inventory_manager", "pharmacy_manager"),
        ("prov_clin@sec.et", "clinical_director", "regional_manager"),
        ("prov_data@sec.et", "data_officer", "data_analyst"),
        ("prov_aud@sec.et", "auditor", "auditor"),
        ("prov_pharm@sec.et", "pharmacist", "pharmacy_manager"),
    ]
    for email, req_role, expected_role in cases:
        res = client.post(
            "/api/v1/users/",
            headers=admin_token_headers,
            json={
                "email": email,
                "full_name": f"Test {req_role}",
                "password": "StrongPass123!",
                "role": req_role,
                "facility_id": 1,
            },
        )
        assert res.status_code == 201, res.text
        assert res.json()["role"] == expected_role

    bad_res = client.post(
        "/api/v1/users/",
        headers=admin_token_headers,
        json={
            "email": "prov_bad@sec.et",
            "full_name": "Invalid Role User",
            "password": "StrongPass123!",
            "role": "nonexistent_role",
            "facility_id": 1,
        },
    )
    assert bad_res.status_code == 400
    assert "Unknown RBAC role" in bad_res.json()["detail"]
