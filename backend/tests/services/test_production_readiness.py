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
        INITIAL_ADMIN_PASSWORD="StrongProdAdmin#2026",
    )
    with pytest.raises(RuntimeError, match="DEBUG"):
        debug_prod.validate_production_security()

    valid_prod = Settings(
        ENVIRONMENT="production",
        DEBUG=False,
        SECRET_KEY="x" * 48,
        INITIAL_ADMIN_PASSWORD="StrongProdAdmin#2026",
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


def test_production_security_rejects_default_and_weak_admin_credentials(monkeypatch):
    from app.core.config import Settings

    base_kwargs = {
        "ENVIRONMENT": "production",
        "DEBUG": False,
        "SECRET_KEY": "A" * 40 + "9z",
        "AUTO_BOOTSTRAP_DB": True,
        "INITIAL_ADMIN_EMAIL": "secops@pharmaintelligence.et",
        "BACKEND_CORS_ORIGINS": ["https://pharma.moh.gov.et"],
    }

    for bad_pw in (
        "Admin123!Secure",
        "ReplaceWithStrongAdminPassword123!",
        "Short1!a",
        "NoDigitsPassword!",
        "1234567890123",
    ):
        s = Settings(**base_kwargs, INITIAL_ADMIN_PASSWORD=bad_pw)
        with pytest.raises(RuntimeError, match="INITIAL_ADMIN_PASSWORD"):
            s.validate_production_security()

    bad_email_settings = Settings(
        **{**base_kwargs, "INITIAL_ADMIN_EMAIL": "invalid-email"},
        INITIAL_ADMIN_PASSWORD="StrongProdAdmin#2026",
    )
    with pytest.raises(RuntimeError, match="INITIAL_ADMIN_EMAIL"):
        bad_email_settings.validate_production_security()

    valid_settings = Settings(**base_kwargs, INITIAL_ADMIN_PASSWORD="StrongProdAdmin#2026")
    valid_settings.validate_production_security()


def test_jwt_revocation_and_session_invalidation_fail_closed_and_cross_worker(db_session, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from datetime import timedelta
    from sqlalchemy import create_engine
    from sqlalchemy.exc import OperationalError
    from sqlalchemy.orm import sessionmaker
    from app.core import security
    from app.database.base import Base
    from app.models.user import User

    user = db_session.query(User).first()
    assert user is not None

    # 1. Missing JTI fails closed
    assert security.is_token_revoked(None, db=db_session) is True

    # 2. DB error during revocation check fails closed (returns True)
    class BrokenDB:
        def scalars(self, *args, **kwargs):
            raise OperationalError("SELECT", {}, Exception("db connection lost"))

        def get(self, *args, **kwargs):
            raise OperationalError("SELECT", {}, Exception("db connection lost"))

        def execute(self, *args, **kwargs):
            raise OperationalError("DELETE", {}, Exception("db connection lost"))

        def rollback(self):
            pass

    fresh_tok = security.create_access_token(user.id)
    fresh_payload = security.decode_jwt_token(fresh_tok, expected_type="access")
    with security._REVOKED_LOCK:
        security._REVOKED_JTIS.pop(fresh_payload["jti"], None)
        security._USER_SESSION_CUTOFFS.pop(user.id, None)

    assert security.is_token_revoked(fresh_payload["jti"], db=BrokenDB()) is True
    assert security.is_user_session_invalidated(user.id, fresh_payload["iat"], db=BrokenDB()) is True

    # 3. DB error during revoke_token / revoke_user_sessions raises RuntimeError
    with pytest.raises(RuntimeError, match="Failed to persist token revocation"):
        security.revoke_token(fresh_tok, db=BrokenDB())
    with pytest.raises(RuntimeError, match="Failed to persist session invalidation"):
        security.revoke_user_sessions(user.id, db=BrokenDB())

    # 4. Expired token revocation & cross-worker persistence
    expired_tok = security.create_access_token(user.id, expires_delta=timedelta(seconds=-30))
    exp_payload = security.decode_jwt_token(expired_tok, expected_type="access", verify_exp=False)
    security.revoke_token(expired_tok, db=db_session)
    with security._REVOKED_LOCK:
        security._REVOKED_JTIS.clear()
    # Expired row is past expires_at, whereas active token stays revoked across workers:
    active_tok = security.create_access_token(user.id, expires_delta=timedelta(minutes=30))
    active_payload = security.decode_jwt_token(active_tok, expected_type="access")
    security.revoke_token(active_tok, db=db_session)
    with security._REVOKED_LOCK:
        security._REVOKED_JTIS.clear()
    assert security.is_token_revoked(active_payload["jti"], db=db_session) is True
    assert exp_payload["jti"] != active_payload["jti"]

    # 5. Concurrent revocations & cross-worker session invalidation (dedicated file DB per-thread)
    conc_engine = create_engine(
        f"sqlite:///{tmp_path / 'concurrent_revocation.db'}",
        connect_args={"check_same_thread": False, "timeout": 30.0},
    )
    Base.metadata.create_all(bind=conc_engine)
    ConcSession = sessionmaker(autocommit=False, autoflush=False, bind=conc_engine)
    tokens = [security.create_access_token(user.id) for _ in range(6)]

    def _revoke_one(tok: str) -> str:
        sess = ConcSession()
        try:
            security.revoke_token(tok, db=sess)
            return security.decode_jwt_token(tok, verify_exp=False)["jti"]
        finally:
            sess.close()

    with ThreadPoolExecutor(max_workers=4) as pool:
        jtis = list(pool.map(_revoke_one, tokens))
    with security._REVOKED_LOCK:
        security._REVOKED_JTIS.clear()
    with ConcSession() as verify_sess:
        for jti in jtis:
            assert security.is_token_revoked(jti, db=verify_sess) is True
    conc_engine.dispose()

    pre_cutoff_iat = float(active_payload["iat"]) - 10.0
    security.revoke_user_sessions(user.id, db=db_session)
    with security._REVOKED_LOCK:
        security._USER_SESSION_CUTOFFS.clear()
    assert security.is_user_session_invalidated(user.id, pre_cutoff_iat, db=db_session) is True


def test_redis_rate_limiter_fail_closed_in_prod_atomic_lua_and_concurrency(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import threading
    from app.core.config import settings
    from app.core.security import AuthRateLimiter

    # 1. Production outage with REDIS_FAIL_CLOSED=True must fail closed
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "REDIS_FAIL_CLOSED", True)
    monkeypatch.setattr(settings, "REDIS_URL", "redis://127.0.0.1:6399/0")

    outage_limiter = AuthRateLimiter(max_attempts=3, window_seconds=60, prefix="prodtest")
    monkeypatch.setattr(outage_limiter, "_get_redis", lambda: None)
    allowed, retry = outage_limiter.is_allowed("10.0.0.1")
    assert allowed is False
    assert retry >= 1

    # 2. Atomic Redis Lua execution under concurrent requests
    class FakeAtomicRedis:
        def __init__(self):
            self.counts = {}
            self.lock = threading.Lock()

        def eval(self, script, numkeys, key, *args):
            with self.lock:
                if "INCR" in script:
                    val = self.counts.get(key, 0) + 1
                    self.counts[key] = val
                    return [val, int(args[0])]
                limit = int(args[0])
                count = self.counts.get(key, 0)
                if count >= limit:
                    return [0, int(args[1])]
                return [1, 0]

        def delete(self, key):
            with self.lock:
                self.counts.pop(key, None)

    fake_redis = FakeAtomicRedis()
    redis_limiter = AuthRateLimiter(max_attempts=4, window_seconds=60, prefix="luatest")
    monkeypatch.setattr(redis_limiter, "_get_redis", lambda: fake_redis)

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda _: redis_limiter.record_failure("client-1"), range(4)))
    allowed_after, _ = redis_limiter.is_allowed("client-1")
    assert allowed_after is False
    redis_limiter.reset("client-1")
    assert redis_limiter.is_allowed("client-1")[0] is True

    # 3. Non-production development fallback still works when Redis is unavailable
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    dev_limiter = AuthRateLimiter(max_attempts=2, window_seconds=60, prefix="devtest")
    monkeypatch.setattr(dev_limiter, "_get_redis", lambda: None)
    assert dev_limiter.is_allowed("dev-user")[0] is True
    dev_limiter.record_failure("dev-user")
    dev_limiter.record_failure("dev-user")
    assert dev_limiter.is_allowed("dev-user")[0] is False
    dev_limiter.reset("dev-user")


def test_ml_artifact_provenance_and_strict_validation_gate(tmp_path):
    import json
    import subprocess
    import sys
    from pathlib import Path
    from scripts.ml.prepare_training_data import build_forecasting_features, build_stockout_features
    from scripts.ml.train_models import train_forecasting_model, train_stockout_model

    project_root = Path(__file__).resolve().parent.parent.parent.parent
    data_dir = tmp_path / "processed"
    interim_dir = tmp_path / "interim"
    artifacts_dir = tmp_path / "artifacts"

    build_forecasting_features(
        salesdaily_path=project_root / "data" / "external" / "pharma_sales" / "salesdaily.csv",
        output_path=data_dir / "forecasting_features.csv",
    )
    build_stockout_features(
        raw_dir=project_root / "data" / "raw",
        synthetic_dir=project_root / "data" / "synthetic" / "sample_data",
        interim_path=interim_dir / "ethiopian_facility_monthly.csv",
        output_path=data_dir / "stockout_features.csv",
    )

    f_meta = train_forecasting_model(data_dir, artifacts_dir / "forecasting")
    s_meta = train_stockout_model(data_dir, artifacts_dir / "stockout")

    for meta in (f_meta, s_meta):
        assert meta["model_version"] in {"1.0.0", "1.1.0"}
        assert meta["data_version"].startswith("sha256:")
        assert len(meta["data_sha256"]) == 64
        assert "runtime_versions" in meta["training_config"]
        assert meta["clinical_validation_status"].startswith("NOT_CLINICALLY_VALIDATED_")
        assert "NOT clinically validated" in meta["advisory_notice"]

    persisted_s = json.loads((artifacts_dir / "stockout" / "stockout_metadata.json").read_text(encoding="utf-8"))
    assert persisted_s["data_sha256"] == s_meta["data_sha256"]

    # --strict must fail non-zero when artifacts are missing
    empty_artifacts = tmp_path / "missing_artifacts"
    empty_artifacts.mkdir()
    proc = subprocess.run(
        [
            sys.executable,
            str(project_root / "scripts" / "ml" / "evaluate_models.py"),
            "--artifacts-dir",
            str(empty_artifacts),
            "--data-dir",
            str(data_dir),
            "--strict",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
    assert "Model validation gate failed" in proc.stderr


def test_stockout_features_no_same_step_leakage_and_single_class_auc_invalid(tmp_path):
    import subprocess
    import sys
    from pathlib import Path
    import pandas as pd
    from scripts.ml.prepare_training_data import build_stockout_features
    from scripts.ml.train_models import train_forecasting_model, train_stockout_model

    project_root = Path(__file__).resolve().parent.parent.parent.parent
    raw_dir = tmp_path / "raw"
    synth_dir = tmp_path / "synth"
    raw_dir.mkdir()
    synth_dir.mkdir()

    # Three periods for one facility/medicine: t=0, t=1 healthy (dsr_days > 0), t=2 stocked out
    df = pd.DataFrame(
        [
            {
                "facility_code": "FAC-001",
                "medicine_code": "MED-001",
                "transaction_type": "ISSUE",
                "quantity": 10.0,
                "transaction_date": "2025-01-10",
                "notes": "",
            },
            {
                "facility_code": "FAC-001",
                "medicine_code": "MED-001",
                "transaction_type": "ISSUE",
                "quantity": 10.0,
                "transaction_date": "2025-02-10",
                "notes": "",
            },
            {
                "facility_code": "FAC-001",
                "medicine_code": "MED-001",
                "transaction_type": "ISSUE",
                "quantity": 80.0,
                "transaction_date": "2025-03-10",
                "notes": "STOCKOUT_EVENT (3 days)",
            },
        ]
    )
    df.to_csv(raw_dir / "sample_transactions.csv", index=False)

    out_csv = tmp_path / "processed" / "stockout_features.csv"
    _, result_df = build_stockout_features(
        raw_dir=raw_dir,
        synthetic_dir=synth_dir,
        interim_path=tmp_path / "interim.csv",
        output_path=out_csv,
    )
    assert len(result_df) == 1
    row = result_df.iloc[0]
    # Features are from t=0 (pre-stockout: dsr_days > 0), label is future t=1 stockout (1)
    assert float(row["dsr_days"]) > 0.0
    assert int(row["is_stockout"]) == 1

    # Single-class holdout must produce roc_auc=None, status=INVALID_SINGLE_CLASS, and fail --strict
    sc_dir = tmp_path / "single_class_data"
    sc_dir.mkdir()
    # Reuse real forecasting features so evaluate_models can load forecasting artifacts cleanly
    from scripts.ml.prepare_training_data import build_forecasting_features
    build_forecasting_features(
        salesdaily_path=project_root / "data" / "external" / "pharma_sales" / "salesdaily.csv",
        output_path=sc_dir / "forecasting_features.csv",
    )
    # 10 rows: first 8 have both classes for training, last 2 (holdout) have only class 0
    rows = []
    for i in range(10):
        is_so = 1 if (i < 8 and i % 2 == 1) else 0
        rows.append(
            {
                "transaction_date": f"2025-{i+1:02d}-01",
                "facility_code": "FAC-001",
                "medicine_code": "MED-001",
                "dsr_lead_ratio": 0.2 if is_so else 1.8,
                "safety_buffer_ratio": -0.5 if is_so else 1.0,
                "dsr_days": 4.0 if is_so else 45.0,
                "p90_mean_ratio": 1.6 if is_so else 1.1,
                "demand_cv": 0.5 if is_so else 0.15,
                "hist_stockout_rate": 0.2 if is_so else 0.0,
                "is_stockout": is_so,
            }
        )
    pd.DataFrame(rows).to_csv(sc_dir / "stockout_features.csv", index=False)

    artifacts_dir = tmp_path / "sc_artifacts"
    train_forecasting_model(sc_dir, artifacts_dir / "forecasting")
    s_meta = train_stockout_model(sc_dir, artifacts_dir / "stockout")
    assert s_meta["holdout_metrics"]["roc_auc"] is None
    assert s_meta["status"] == "INVALID_SINGLE_CLASS"

    proc = subprocess.run(
        [
            sys.executable,
            str(project_root / "scripts" / "ml" / "evaluate_models.py"),
            "--artifacts-dir",
            str(artifacts_dir),
            "--data-dir",
            str(sc_dir),
            "--strict",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0


def test_forecasting_and_expiry_flag_insufficient_data():
    from datetime import date, timedelta
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.database.base import Base
    import app.models  # noqa: F401
    from app.models.facility import Facility
    from app.models.medicine import Medicine
    from app.models.batch import Batch
    from app.services.forecasting_service import ForecastingService
    from app.services.expiry_service import ExpiryService

    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    try:
        fac = Facility(code="TH-01", name="Test Hospital", facility_type="Hospital", region="Oromia")
        med = Medicine(
            code="MED-PARA",
            name="Paracetamol",
            category="Analgesic",
            dosage_form="Tablet",
            strength="500mg",
            unit_of_measure="Tablet",
        )
        db.add_all([fac, med])
        db.flush()
        batch = Batch(
            facility_id=fac.id,
            medicine_id=med.id,
            batch_number="B-001",
            quantity_initial=100.0,
            quantity_remaining=100.0,
            expiry_date=date.today() + timedelta(days=45),
            unit_cost_etb=2.0,
            status="Active",
        )
        db.add(batch)
        db.commit()

        f_resp = ForecastingService(db).generate_forecast(fac.id, med.id, horizon_days=90)
        assert f_resp.data_insufficient is True
        assert f_resp.data_warning is not None
        assert f_resp.forecast_value == 0.0

        e_resp = ExpiryService(db).evaluate_expiry_risks(fac.id)
        assert len(e_resp) == 1
        assert e_resp[0].data_insufficient is True
        assert e_resp[0].data_warning is not None
        assert e_resp[0].monthly_consumption_rate == 0.0
    finally:
        db.close()


def test_explainability_reports_perturbation_method():
    import numpy as np
    from ml.explainability.shap.tree_attribution import TreeAttributionExplainer

    class _LinearDummyModel:
        def predict_proba(self, X):
            scores = np.clip(0.2 + 0.1 * X[:, 0] - 0.05 * X[:, 1], 0.01, 0.99)
            return np.column_stack([1.0 - scores, scores])

    explainer = TreeAttributionExplainer(
        model=_LinearDummyModel(),
        background_X=np.array([[10.0, 20.0]]),
        feature_names=["days_of_supply", "safety_stock"],
    )
    res = explainer.explain_instance(np.array([2.0, 5.0]))
    assert res["method"] == "leave_one_feature_out_baseline_perturbation"
    assert len(res["attributions"]) == 2


def test_atomic_check_and_consume_redis_lua(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import threading
    from app.core.config import settings
    from app.core.security import AuthRateLimiter, _REDIS_CHECK_AND_CONSUME_LUA

    class _AtomicFakeRedis:
        def __init__(self):
            self._lock = threading.Lock()
            self._counts = {}

        def eval(self, script, numkeys, key, max_attempts, window_seconds):
            assert script == _REDIS_CHECK_AND_CONSUME_LUA
            with self._lock:
                cur = self._counts.get(key, 0) + 1
                self._counts[key] = cur
                allowed = 1 if cur <= int(max_attempts) else 0
                return [allowed, int(window_seconds) if not allowed else 0]

    fake_redis = _AtomicFakeRedis()
    limiter = AuthRateLimiter(max_attempts=5, window_seconds=60, enforce_in_testing=True)
    monkeypatch.setattr(limiter, "_get_redis", lambda: fake_redis)

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(lambda _: limiter.check_and_consume("concurrent-client"), range(12)))

    allowed_count = sum(1 for allowed, _ in results if allowed)
    blocked_count = sum(1 for allowed, _ in results if not allowed)
    assert allowed_count == 5
    assert blocked_count == 7

    # Production Redis outage must fail closed on check_and_consume
    class _BrokenRedis:
        def eval(self, *args, **kwargs):
            raise ConnectionError("redis down")

    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "REDIS_FAIL_CLOSED", True)
    prod_limiter = AuthRateLimiter(max_attempts=5, window_seconds=60, enforce_in_testing=True)
    monkeypatch.setattr(prod_limiter, "_get_redis", lambda: _BrokenRedis())
    allowed, retry = prod_limiter.check_and_consume("prod-client")
    assert allowed is False
    assert retry == 5
