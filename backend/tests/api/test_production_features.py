from datetime import date, datetime, timedelta, timezone
from unittest.mock import MagicMock, patch
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core import security
from app.core.config import settings
from app.main import app
from app.models.audit_log import AuditLog
from app.models.auth_persistence import NotificationRead, RevokedToken
from app.models.batch import Batch
from app.models.data_import import DataImport
from app.models.data_quality import DataQualityIssue
from app.models.facility import Facility
from app.models.inventory import Inventory
from app.models.medicine import Medicine
from app.models.recommendation import RedistributionRecommendation
from app.models.role import Role
from app.models.transaction import InventoryTransaction
from app.models.user import User
from app.services.email_service import EmailService
from app.services.maintenance import run_scheduled_maintenance


def test_db_persisted_revocation_and_session_cutoff_across_workers(db_session: Session):
    admin_role = db_session.query(Role).filter_by(name="admin").one()
    temp_user = User(
        email="worker_revocation_user@pharmaintelligence.et",
        full_name="Worker Revocation Tester",
        hashed_password=security.get_password_hash("WorkerPass123!"),
        is_active=True,
        role_id=admin_role.id,
        facility_id=1,
    )
    db_session.add(temp_user)
    db_session.commit()
    db_session.refresh(temp_user)

    with TestClient(app) as local_client:
        login_res = local_client.post(
            "/api/v1/auth/login/json",
            json={"email": temp_user.email, "password": "WorkerPass123!"},
        )
        assert login_res.status_code == 200
        access_tok = login_res.json()["token"]["access_token"]
        refresh_cookie = login_res.cookies.get("pharmaintelligence_refresh_token")
        assert refresh_cookie

        logout_res = local_client.post(
            "/api/v1/auth/logout",
            headers={"Authorization": f"Bearer {access_tok}"},
        )
        assert logout_res.status_code == 200

        # Simulate another Uvicorn worker process with empty in-memory caches
        with security._REVOKED_LOCK:
            security._REVOKED_JTIS.clear()
            security._USER_SESSION_CUTOFFS.clear()

        assert local_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {access_tok}"}).status_code == 401
        assert local_client.post("/api/v1/auth/refresh", json={"token": refresh_cookie}).status_code == 401

        # Re-login and revoke user sessions in DB; verify another worker sees cutoff immediately
        login2 = local_client.post(
            "/api/v1/auth/login/json",
            json={"email": temp_user.email, "password": "WorkerPass123!"},
        )
        assert login2.status_code == 200
        tok2 = login2.json()["token"]["access_token"]
        security.revoke_user_sessions(temp_user.id, db=db_session)
        with security._REVOKED_LOCK:
            security._USER_SESSION_CUTOFFS.clear()

        assert local_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok2}"}).status_code == 401


def test_smtp_password_reset_dispatch_and_no_smtp_fallback(
    client: TestClient, db_session: Session, monkeypatch
):
    monkeypatch.setattr(settings, "SMTP_HOST", "")
    assert EmailService.is_configured() is False
    assert (
        EmailService.send_password_reset_email(
            recipient_email="testmanager@pharmaintelligence.et",
            full_name="Test Manager",
            reset_token="dummy-token",
        )
        is False
    )

    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.moh.gov.et")
    monkeypatch.setattr(settings, "SMTP_PORT", 587)
    monkeypatch.setattr(settings, "SMTP_USER", "mailer")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "smtp-secret")
    monkeypatch.setattr(settings, "SMTP_USE_TLS", True)
    monkeypatch.setattr(settings, "FRONTEND_BASE_URL", "https://pharma.moh.gov.et")

    smtp_instance = MagicMock()
    smtp_cm = MagicMock()
    smtp_cm.__enter__.return_value = smtp_instance

    with patch("app.services.email_service.smtplib.SMTP", return_value=smtp_cm) as smtp_cls:
        res = client.post(
            "/api/v1/auth/forgot-password",
            json={"email": "testmanager@pharmaintelligence.et"},
        )
    assert res.status_code == 200
    assert res.json()["status"] == "accepted"
    assert "token" not in res.json()
    smtp_cls.assert_called_once_with("smtp.moh.gov.et", 587, timeout=10)
    smtp_instance.starttls.assert_called_once()
    smtp_instance.login.assert_called_once_with("mailer", "smtp-secret")
    smtp_instance.send_message.assert_called_once()
    sent_msg = smtp_instance.send_message.call_args[0][0]
    plain_body = sent_msg.get_body(preferencelist=("plain",)).get_content()
    assert "https://pharma.moh.gov.et/reset-password?token=" in plain_body


def test_notifications_fix_and_db_persisted_read_receipts(
    client: TestClient, db_session: Session, admin_token_headers: dict
):
    fac2 = Facility(
        code="ETH-PROD-N2",
        name="Notif Target Hospital",
        facility_type="General Hospital",
        region="Oromia",
        latitude=8.5,
        longitude=39.2,
        is_active=True,
    )
    med = Medicine(
        code="MED-PROD-NOTIF",
        name="Ceftriaxone 1g Vial",
        category="Antibiotics",
        dosage_form="Vial",
        strength="1g",
        unit_of_measure="Vial",
        is_essential=True,
        vital_classification="Vital",
        minimum_stock_level=100.0,
        reorder_point=150.0,
        lead_time_days=14,
    )
    db_session.add_all([fac2, med])
    db_session.flush()

    inv = Inventory(
        facility_id=1,
        medicine_id=med.id,
        current_stock=5.0,
        reserved_stock=0.0,
        usable_stock=5.0,
        average_monthly_consumption=60.0,
        months_of_stock=0.08,
        stock_status="Understocked",
    )
    exp_soon_batch = Batch(
        facility_id=1,
        medicine_id=med.id,
        batch_number="NOTIF-SOON-01",
        expiry_date=date.today() + timedelta(days=15),
        quantity_initial=50.0,
        quantity_remaining=50.0,
        unit_cost_etb=45.0,
        status="Active",
    )
    rec = RedistributionRecommendation(
        source_facility_id=1,
        target_facility_id=fac2.id,
        medicine_id=med.id,
        quantity_recommended=40.0,
        transport_distance_km=12.0,
        estimated_transfer_cost_etb=30.0,
        prevented_wastage_cost_etb=1800.0,
        status="Pending",
        priority="High",
        rationale="Pending notification surface test",
    )
    imp = DataImport(
        facility_id=1,
        uploaded_by_user_id=1,
        filename="notif_dq.csv",
        file_hash_sha256="f" * 64,
        total_rows=1,
        valid_rows=0,
        rejected_rows=1,
        dq_score=0.0,
        status="PARTIAL_SUCCESS",
    )
    db_session.add_all([inv, exp_soon_batch, rec, imp])
    db_session.flush()

    dq = DataQualityIssue(
        import_id=imp.id,
        facility_id=1,
        medicine_id=med.id,
        issue_type="NEGATIVE_QUANTITY",
        severity="CRITICAL",
        field_name="quantity",
        row_number=1,
        description="Negative stock line rejected during upload.",
        is_resolved=False,
    )
    db_session.add(dq)
    db_session.commit()

    res = client.get("/api/v1/notifications/", headers=admin_token_headers)
    assert res.status_code == 200
    items = res.json()
    categories = {item["category"] for item in items}
    assert {"Stockout", "Expiry", "Redistribution", "Quality"}.issubset(categories)

    target_id = f"notif-redist-{rec.id}"
    assert any(item["id"] == target_id and item["isRead"] is False for item in items)

    mark_res = client.post(f"/api/v1/notifications/{target_id}/read", headers=admin_token_headers)
    assert mark_res.status_code == 200
    assert db_session.query(NotificationRead).filter_by(notification_key=target_id).first() is not None

    refreshed = client.get("/api/v1/notifications/", headers=admin_token_headers).json()
    assert any(item["id"] == target_id and item["isRead"] is True for item in refreshed)

    read_all = client.post("/api/v1/notifications/read-all", headers=admin_token_headers)
    assert read_all.status_code == 200
    all_after = client.get("/api/v1/notifications/", headers=admin_token_headers).json()
    assert all(item["isRead"] is True for item in all_after)


def test_expiry_reconciliation_consumption_recalculation_maintenance_and_metrics(
    client: TestClient, db_session: Session, admin_token_headers: dict
):
    med = Medicine(
        code="MED-PROD-MAINT",
        name="Metformin 500mg Tablet",
        category="Endocrine",
        dosage_form="Tablet",
        strength="500mg",
        unit_of_measure="Tablet",
        is_essential=True,
        vital_classification="Essential",
        minimum_stock_level=50.0,
        reorder_point=100.0,
        lead_time_days=14,
    )
    fac2 = Facility(
        code="ETH-PROD-M2",
        name="Maintenance Peer Hospital",
        facility_type="General Hospital",
        region="Addis Ababa",
        is_active=True,
    )
    db_session.add_all([med, fac2])
    db_session.flush()

    inv = Inventory(
        facility_id=1,
        medicine_id=med.id,
        current_stock=200.0,
        reserved_stock=40.0,
        usable_stock=160.0,
        average_monthly_consumption=0.0,
    )
    past_batch = Batch(
        facility_id=1,
        medicine_id=med.id,
        batch_number="EXPIRED-SWEEP-01",
        expiry_date=date.today() - timedelta(days=3),
        quantity_initial=40.0,
        quantity_remaining=40.0,
        unit_cost_etb=12.5,
        status="Active",
    )
    active_batch = Batch(
        facility_id=1,
        medicine_id=med.id,
        batch_number="ACTIVE-SWEEP-02",
        expiry_date=date.today() + timedelta(days=120),
        quantity_initial=160.0,
        quantity_remaining=160.0,
        unit_cost_etb=12.5,
        status="Active",
    )
    db_session.add_all([inv, past_batch, active_batch])
    db_session.flush()

    stale_rec = RedistributionRecommendation(
        source_facility_id=1,
        target_facility_id=fac2.id,
        medicine_id=med.id,
        batch_id=past_batch.id,
        quantity_recommended=40.0,
        status="Approved",
        priority="High",
        rationale="Approved before batch expired",
    )
    db_session.add(stale_rec)
    db_session.flush()

    issue_tx = InventoryTransaction(
        facility_id=1,
        medicine_id=med.id,
        batch_id=active_batch.id,
        transaction_type="Issue",
        quantity=60.0,
        reference_number="MAINT-ISSUE-1",
    )
    stale_revoked = RevokedToken(
        jti="expired-cleanup-jti-001",
        expires_at=datetime.now(timezone.utc) - timedelta(hours=1),
    )
    db_session.add_all([issue_tx, stale_revoked])
    db_session.commit()

    # 1. Reconcile expired batches via API
    rec_res = client.post("/api/v1/expiry/reconcile?facility_id=1", headers=admin_token_headers)
    assert rec_res.status_code == 200
    payload = rec_res.json()
    assert payload["batches_expired"] >= 1
    assert past_batch.id in payload["expired_batch_ids"]
    assert payload["recommendations_cancelled"] >= 1

    db_session.expire_all()
    assert db_session.get(Batch, past_batch.id).status == "Expired"
    assert db_session.get(RedistributionRecommendation, stale_rec.id).status == "Rejected"
    refreshed_inv = db_session.get(Inventory, inv.id)
    assert refreshed_inv.reserved_stock == 0.0
    assert refreshed_inv.current_stock == 160.0
    assert (
        db_session.query(AuditLog)
        .filter(AuditLog.action == "AUTO_EXPIRE_BATCH", AuditLog.entity_id == str(past_batch.id))
        .first()
        is not None
    )

    # 2. Recalculate consumption from bin-card ledger via API
    amc_res = client.post(
        "/api/v1/inventory/recalculate-consumption?facility_id=1&window_days=30",
        headers=admin_token_headers,
    )
    assert amc_res.status_code == 200
    assert amc_res.json()["inventories_updated"] >= 1
    db_session.expire_all()
    assert db_session.get(Inventory, inv.id).average_monthly_consumption == 60.0

    # 3. Scheduled maintenance cleans expired revoked_tokens
    maint = run_scheduled_maintenance(db_session)
    assert maint["purged_revoked_tokens"] >= 1
    assert db_session.query(RevokedToken).filter_by(jti="expired-cleanup-jti-001").first() is None

    # 4. Prometheus /metrics endpoint
    metrics_res = client.get("/metrics")
    assert metrics_res.status_code == 200
    body = metrics_res.text
    assert "pharmaintelligence_http_requests_total" in body
    assert "pharmaintelligence_db_up 1" in body
    assert "pharmaintelligence_active_facilities" in body
    assert "pharmaintelligence_active_batches" in body
