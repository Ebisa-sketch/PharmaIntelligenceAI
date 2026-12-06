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


def test_jwt_claims_refresh_rotation_recovery_and_long_passwords(client: TestClient, db_session: Session):
    from jose import jwt
    from app.core.config import settings
    from app.core.security import verify_password

    # 1. Long password hashing (>72 bytes must not silently collide at byte 72)
    pw_a = "L" * 80 + "1a"
    pw_b = "L" * 80 + "2b"
    hash_a = get_password_hash(pw_a)
    assert verify_password(pw_a, hash_a) is True
    assert verify_password(pw_b, hash_a) is False

    # 2. JWT with wrong issuer/audience rejected
    bad_iss_token = jwt.encode(
        {
            "exp": 1999999999,
            "iat": 1700000000,
            "nbf": 1700000000,
            "iss": "untrusted-issuer",
            "aud": settings.JWT_AUDIENCE,
            "sub": "1",
            "type": "access",
            "jti": "badiss1",
        },
        settings.SECRET_KEY,
        algorithm=settings.ALGORITHM,
    )
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {bad_iss_token}"}).status_code == 401

    # 3. Standalone access token cannot refresh without refresh cookie, and refresh token is single-use
    user = db_session.query(User).filter_by(email="testadmin@pharmaintelligence.et").first()
    access_only = create_access_token(subject=str(user.id))
    fresh_client = TestClient(client.app)
    assert fresh_client.post("/api/v1/auth/refresh", json={"token": access_only}).status_code == 401

    one_time_refresh = create_refresh_token(subject=str(user.id))
    rot_ok = fresh_client.post("/api/v1/auth/refresh", json={"token": one_time_refresh})
    assert rot_ok.status_code == 200
    # Replaying the exact same rotated refresh token (without cookie) must fail
    fresh_client.cookies.clear()
    assert fresh_client.post("/api/v1/auth/refresh", json={"token": one_time_refresh}).status_code == 401


def test_facility_permissions_and_role_separation_boundaries(
    client: TestClient, db_session: Session, admin_token_headers: dict
):
    from datetime import datetime, timezone
    from app.models.data_import import DataImport
    from app.models.data_quality import DataQualityIssue
    from app.models.recommendation import RedistributionRecommendation

    mgr_role = db_session.query(Role).filter_by(name="pharmacy_manager").first()
    aud_role = db_session.query(Role).filter_by(name="auditor").first()
    analyst_role = db_session.query(Role).filter_by(name="data_analyst").first()
    if not aud_role:
        aud_role = Role(name="auditor", description="Auditor")
        db_session.add(aud_role)
    if not analyst_role:
        analyst_role = Role(name="data_analyst", description="Data Analyst")
        db_session.add(analyst_role)
    db_session.flush()

    fac2 = Facility(
        code="ETH-BOUND-2",
        name="Boundary Hospital 2",
        facility_type="General Hospital",
        region="Oromia",
        latitude=8.5,
        longitude=39.2,
        storage_capacity_m3=400.0,
        is_active=True,
    )
    fac3 = Facility(
        code="ETH-BOUND-3",
        name="Boundary Hospital 3",
        facility_type="General Hospital",
        region="Sidama",
        latitude=7.0,
        longitude=38.4,
        storage_capacity_m3=400.0,
        is_active=True,
    )
    db_session.add_all([fac2, fac3])
    db_session.flush()

    mgr_fac2 = User(
        email="mgr_fac2_bound@sec.et",
        full_name="Fac2 Manager",
        hashed_password=get_password_hash("StrongPass123!"),
        is_active=True,
        role_id=mgr_role.id,
        facility_id=fac2.id,
    )
    mgr_fac3 = User(
        email="mgr_fac3_bound@sec.et",
        full_name="Fac3 Manager",
        hashed_password=get_password_hash("StrongPass123!"),
        is_active=True,
        role_id=mgr_role.id,
        facility_id=fac3.id,
    )
    aud_user = User(
        email="aud_bound@sec.et",
        full_name="Bound Auditor",
        hashed_password=get_password_hash("StrongPass123!"),
        is_active=True,
        role_id=aud_role.id,
        facility_id=1,
    )
    db_session.add_all([mgr_fac2, mgr_fac3, aud_user])
    db_session.flush()

    # 1. Data quality issue owned by Facility 1 must NOT be resolved by Facility 2 manager
    imp = DataImport(
        facility_id=1,
        uploaded_by_user_id=aud_user.id,
        filename="boundary.csv",
        file_hash_sha256="0" * 64,
        total_rows=1,
        valid_rows=0,
        rejected_rows=1,
        dq_score=50.0,
        status="COMPLETED",
    )
    db_session.add(imp)
    db_session.flush()

    dq_issue = DataQualityIssue(
        import_id=imp.id,
        facility_id=1,
        issue_type="NEGATIVE_STOCK",
        severity="CRITICAL",
        description="Boundary check issue",
        is_resolved=False,
        created_at=datetime.now(timezone.utc),
    )
    db_session.add(dq_issue)
    db_session.commit()

    fac2_headers = {"Authorization": f"Bearer {create_access_token(mgr_fac2.id)}"}
    res_dq = client.patch(
        f"/api/v1/data-quality/issues/{dq_issue.id}/resolve",
        headers=fac2_headers,
        json={"resolution_notes": "Cross-tenant attempt"},
    )
    assert res_dq.status_code == 403
    db_session.expire_all()
    assert db_session.get(DataQualityIssue, dq_issue.id).is_resolved is False

    # 2. Third-party facility manager (fac3) cannot approve/view transfer between fac1 and fac2
    rec = RedistributionRecommendation(
        source_facility_id=1,
        target_facility_id=fac2.id,
        medicine_id=1,
        quantity_recommended=25.0,
        status="Pending",
        priority="High",
        transport_distance_km=50.0,
        estimated_transfer_cost_etb=40.0,
        prevented_wastage_cost_etb=200.0,
        rationale="Boundary test",
    )
    db_session.add(rec)
    db_session.commit()

    fac3_headers = {"Authorization": f"Bearer {create_access_token(mgr_fac3.id)}"}
    assert client.get(f"/api/v1/redistribution/recommendations/{rec.id}", headers=fac3_headers).status_code == 403
    assert (
        client.patch(
            f"/api/v1/redistribution/recommendations/{rec.id}/approve",
            headers=fac3_headers,
            json={"rationale": "External hospital override"},
        ).status_code
        == 403
    )

    # 3. Read-only Auditor cannot record inventory transactions or resolve DQI issues
    aud_headers = {"Authorization": f"Bearer {create_access_token(aud_user.id)}"}
    tx_attempt = client.post(
        "/api/v1/inventory/transactions",
        headers=aud_headers,
        json={
            "facility_id": 1,
            "medicine_id": 1,
            "transaction_type": "Receipt",
            "quantity": 10.0,
            "reference_number": "AUD-TX-1",
        },
    )
    assert tx_attempt.status_code == 403

    # 4. Admin self-deactivation & unknown role creation blocked
    admin_user = db_session.query(User).filter_by(email="testadmin@pharmaintelligence.et").first()
    assert client.delete(f"/api/v1/users/{admin_user.id}", headers=admin_token_headers).status_code == 400
    assert (
        client.post(
            "/api/v1/users/",
            headers=admin_token_headers,
            json={
                "email": "badrole@sec.et",
                "full_name": "Bad Role",
                "password": "StrongPassword123!",
                "role": "nonexistent_super_role",
            },
        ).status_code
        == 400
    )

