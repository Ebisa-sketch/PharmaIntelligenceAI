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
