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
