import io
from types import SimpleNamespace
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.dependencies import get_client_ip
from app.core.security import (
    AuthRateLimiter,
    create_access_token,
    create_password_reset_token,
    create_refresh_token,
    get_password_hash,
    sanitize_csv_cell,
    validate_password_strength,
)
from app.models.facility import Facility
from app.models.role import Role
from app.models.user import User


def test_token_type_isolation_and_logout_revocation(client: TestClient, db_session: Session):
    user = db_session.query(User).filter_by(email="testadmin@pharmaintelligence.et").first()
    assert user is not None

    # Refresh and password-reset JWTs must not authenticate protected routes
    refresh_tok = create_refresh_token(subject=str(user.id))
    reset_tok = create_password_reset_token(user.email)

    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {refresh_tok}"}).status_code == 401
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {reset_tok}"}).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={"token": reset_tok}).status_code == 401

    # Access token must become unusable immediately after /auth/logout
    access_tok = create_access_token(subject=str(user.id))
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {access_tok}"}).status_code == 200
    assert client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {access_tok}"}).status_code == 200
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {access_tok}"}).status_code == 401


def test_reset_token_cannot_be_replayed(client: TestClient, db_session: Session):
    role = db_session.query(Role).filter_by(name="pharmacy_manager").first()
    user = User(
        email="replay_guard@pharmaintelligence.et",
        full_name="Replay Guard User",
        hashed_password=get_password_hash("InitialStrong1!"),
        is_active=True,
        role_id=role.id,
        facility_id=1,
    )
    db_session.add(user)
    db_session.commit()

    tok = create_password_reset_token(user.email)
    first = client.post("/api/v1/auth/reset-password", json={"token": tok, "new_password": "UpdatedStrong1!"})
    assert first.status_code == 200

    replay = client.post("/api/v1/auth/reset-password", json={"token": tok, "new_password": "AnotherStrong1!"})
    assert replay.status_code == 400


def test_security_headers_and_client_ip_validation(client: TestClient):
    res = client.get("/health")
    assert res.status_code == 200
    assert res.headers.get("x-content-type-options") == "nosniff"
    assert res.headers.get("x-frame-options") == "DENY"
    assert res.headers.get("referrer-policy") == "strict-origin-when-cross-origin"

    spoofed = SimpleNamespace(
        headers={"x-forwarded-for": "not-an-ip-spoof, 10.0.0.1"},
        client=SimpleNamespace(host="192.168.1.5"),
    )
    assert get_client_ip(spoofed) == "192.168.1.5"


def test_upload_validation_notifications_tenancy_and_auditor_rbac(client: TestClient, db_session: Session, admin_token_headers: dict):
    # Disallowed extension blocked
    bad_ext = client.post(
        "/api/v1/imports/preview",
        headers=admin_token_headers,
        files={"file": ("../../payload.exe", io.BytesIO(b"MZ..."), "application/octet-stream")},
    )
    assert bad_ext.status_code == 400

    # Empty CSV blocked
    empty_csv = client.post(
        "/api/v1/imports/preview",
        headers=admin_token_headers,
        files={"file": ("empty.csv", io.BytesIO(b""), "text/csv")},
    )
    assert empty_csv.status_code == 400

    # Cross-facility notifications check & auditor RBAC on batch writes
    auditor_role = db_session.query(Role).filter_by(name="auditor").first()
    if not auditor_role:
        auditor_role = Role(name="auditor", description="Auditor")
        db_session.add(auditor_role)
        db_session.flush()
    fac2 = Facility(
        code="ETH-SEC-HARD2",
        name="Hardening Hospital 2",
        facility_type="General Hospital",
        region="Amhara",
        latitude=11.5,
        longitude=37.4,
        storage_capacity_m3=500.0,
        is_active=True,
    )
    db_session.add(fac2)
    db_session.flush()

    auditor = User(
        email="auditor_hardening@sec.et",
        full_name="Hardening Auditor",
        hashed_password=get_password_hash("AuditPass123!"),
        is_active=True,
        role_id=auditor_role.id,
        facility_id=1,
    )
    db_session.add(auditor)
    db_session.commit()

    aud_headers = {"Authorization": f"Bearer {create_access_token(auditor.id)}"}
    batch_res = client.post(
        "/api/v1/batches/",
        headers=aud_headers,
        json={
            "facility_id": 1,
            "medicine_id": 1,
            "batch_number": "AUD-BLOCK-1",
            "expiry_date": "2028-01-01",
            "quantity_initial": 100,
            "quantity_remaining": 100,
            "unit_cost_etb": 5.0,
            "status": "Active",
        },
    )
    assert batch_res.status_code == 403

    # Cross-facility notification access denied for facility-bound pharmacy manager
    mgr_role = db_session.query(Role).filter_by(name="pharmacy_manager").first()
    mgr = User(
        email="mgr_notif_guard@sec.et",
        full_name="Scoped Manager",
        hashed_password=get_password_hash("MgrPass123!"),
        is_active=True,
        role_id=mgr_role.id,
        facility_id=1,
    )
    db_session.add(mgr)
    db_session.commit()
    mgr_headers = {"Authorization": f"Bearer {create_access_token(mgr.id)}"}
    notif_res = client.get(f"/api/v1/notifications/?facility_id={fac2.id}", headers=mgr_headers)
    assert notif_res.status_code == 403


def test_rate_limiter_password_strength_and_csv_sanitization():
    limiter = AuthRateLimiter(max_attempts=2, window_seconds=60)
    assert limiter.is_allowed("test-key", max_attempts=2)[0] is True
    limiter.record_failure("test-key")
    limiter.record_failure("test-key")
    allowed, retry = limiter.is_allowed("test-key", max_attempts=2)
    assert allowed is False
    assert retry >= 1
    limiter.reset("test-key")

    assert validate_password_strength("short") is not None
    assert validate_password_strength("onlyletters") is not None
    assert validate_password_strength("ValidPass123!") is None

    assert sanitize_csv_cell("=CMD|' /C calc'!A0") == "'=CMD|' /C calc'!A0"
    assert sanitize_csv_cell("+SUM(A1:A2)") == "'+SUM(A1:A2)"
    assert sanitize_csv_cell("-12.5") == "-12.5"
