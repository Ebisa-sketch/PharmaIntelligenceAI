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


def test_manual_redistribution_proposal_creation_validation_and_scope(
    client: TestClient, db_session: Session, admin_token_headers: dict
):
    fac_src = Facility(
        code="ETH-MAN-SRC",
        name="Manual Proposal Source",
        facility_type="Referral Hospital",
        region="Addis Ababa",
        latitude=9.01,
        longitude=38.75,
        is_active=True,
    )
    fac_dst = Facility(
        code="ETH-MAN-DST",
        name="Manual Proposal Target",
        facility_type="General Hospital",
        region="Oromia",
        latitude=8.55,
        longitude=39.27,
        is_active=True,
    )
    med = Medicine(
        code="MED-MAN-01",
        name="Azithromycin 500mg",
        category="Antibiotics",
        dosage_form="Tablet",
        strength="500mg",
        unit_of_measure="Tablet",
        is_essential=True,
        vital_classification="Vital",
        minimum_stock_level=50.0,
        reorder_point=100.0,
        lead_time_days=14,
    )
    db_session.add_all([fac_src, fac_dst, med])
    db_session.flush()

    batch = Batch(
        facility_id=fac_src.id,
        medicine_id=med.id,
        batch_number="MAN-LOT-01",
        expiry_date=date.today() + timedelta(days=60),
        quantity_initial=120.0,
        quantity_remaining=120.0,
        unit_cost_etb=30.0,
        status="Active",
    )
    inv = Inventory(
        facility_id=fac_src.id,
        medicine_id=med.id,
        current_stock=120.0,
        reserved_stock=0.0,
        usable_stock=120.0,
    )
    db_session.add_all([batch, inv])

    mgr_role = db_session.query(Role).filter_by(name="pharmacy_manager").one()
    other_mgr = User(
        email="other_fac_mgr@pharmaintelligence.et",
        full_name="Target Only Manager",
        hashed_password=security.get_password_hash("TargetMgr123!"),
        is_active=True,
        role_id=mgr_role.id,
        facility_id=fac_dst.id,
    )
    db_session.add(other_mgr)
    db_session.commit()

    other_headers = {"Authorization": f"Bearer {security.create_access_token(other_mgr.id)}"}
    forbidden_res = client.post(
        "/api/v1/redistribution/recommendations",
        headers=other_headers,
        json={
            "source_facility_id": fac_src.id,
            "target_facility_id": fac_dst.id,
            "medicine_id": med.id,
            "batch_id": batch.id,
            "quantity_recommended": 50.0,
            "priority": "High",
            "rationale": "Cross-facility request by non-donor manager should be blocked",
        },
    )
    assert forbidden_res.status_code == 403

    over_res = client.post(
        "/api/v1/redistribution/recommendations",
        headers=admin_token_headers,
        json={
            "source_facility_id": fac_src.id,
            "target_facility_id": fac_dst.id,
            "medicine_id": med.id,
            "batch_id": batch.id,
            "quantity_recommended": 500.0,
            "priority": "High",
            "rationale": "Over donor stock test",
        },
    )
    assert over_res.status_code == 409

    ok_res = client.post(
        "/api/v1/redistribution/recommendations",
        headers=admin_token_headers,
        json={
            "source_facility_id": fac_src.id,
            "target_facility_id": fac_dst.id,
            "medicine_id": med.id,
            "batch_id": batch.id,
            "quantity_recommended": 50.0,
            "priority": "High",
            "rationale": "FEFO transfer from expiry prevention screen",
        },
    )
    assert ok_res.status_code == 201
    created = ok_res.json()
    assert created["status"] == "Pending"
    assert created["batch_id"] == batch.id
    assert created["prevented_wastage_cost_etb"] == 1500.0
    assert created["mathematical_proof"] is not None
    assert (
        db_session.query(AuditLog)
        .filter(
            AuditLog.action == "CREATE_REDISTRIBUTION_PROPOSAL",
            AuditLog.entity_id == str(created["id"]),
        )
        .first()
        is not None
    )


def test_cold_chain_compatibility_iqr_isolation_forest_quarantine_and_forecast(
    client: TestClient, db_session: Session, admin_token_headers: dict
):
    from app.ml.redistribution_optimizer import MILPRedistributionOptimizer
    from app.services.forecasting_service import ForecastingService

    # 1. Cold-chain facility vs non-cold-chain recipient
    donor_cold = Facility(
        code="ETH-CC-DONOR",
        name="Cold Chain Hub",
        facility_type="Referral Hospital",
        region="Addis Ababa",
        latitude=9.01,
        longitude=38.75,
        has_cold_chain=True,
        is_active=True,
    )
    recip_ambient_only = Facility(
        code="ETH-CC-AMBIENT",
        name="Rural Post No Cold Chain",
        facility_type="Health Center",
        region="Addis Ababa",
        latitude=9.03,
        longitude=38.74,
        has_cold_chain=False,
        is_active=True,
    )
    insulin = Medicine(
        code="MED-CC-INS",
        name="Insulin Glargine 100IU",
        category="Endocrine",
        dosage_form="Pen",
        strength="100IU/mL",
        unit_of_measure="Pen",
        is_essential=True,
        vital_classification="Vital",
        storage_requirement="Cold_Chain_2_8C",
        minimum_stock_level=100.0,
        reorder_point=150.0,
        lead_time_days=14,
    )
    db_session.add_all([donor_cold, recip_ambient_only, insulin])
    db_session.flush()

    donor_inv = Inventory(
        facility_id=donor_cold.id,
        medicine_id=insulin.id,
        current_stock=500.0,
        reserved_stock=0.0,
        usable_stock=500.0,
        average_monthly_consumption=30.0,
    )
    recip_inv = Inventory(
        facility_id=recip_ambient_only.id,
        medicine_id=insulin.id,
        current_stock=10.0,
        reserved_stock=0.0,
        usable_stock=10.0,
        average_monthly_consumption=30.0,
    )
    active_lot = Batch(
        facility_id=donor_cold.id,
        medicine_id=insulin.id,
        batch_number="INS-ACTIVE-01",
        expiry_date=date.today() + timedelta(days=180),
        quantity_initial=500.0,
        quantity_remaining=500.0,
        unit_cost_etb=85.0,
        status="Active",
    )
    quarantined_lot = Batch(
        facility_id=donor_cold.id,
        medicine_id=insulin.id,
        batch_number="INS-QUAR-01",
        expiry_date=date.today() + timedelta(days=90),
        quantity_initial=45.0,
        quantity_remaining=45.0,
        unit_cost_etb=85.0,
        status="Quarantined",
    )
    db_session.add_all([donor_inv, recip_inv, active_lot, quarantined_lot])
    db_session.commit()

    # MILP optimizer must block Cold_Chain_2_8C allocation to has_cold_chain=False facility
    optimizer = MILPRedistributionOptimizer(max_distance_km=150.0, min_shelf_life_days=30)
    opt_res = optimizer.solve(
        facilities=[
            {"id": donor_cold.id, "name": donor_cold.name, "latitude": 9.01, "longitude": 38.75, "has_cold_chain": True},
            {"id": recip_ambient_only.id, "name": recip_ambient_only.name, "latitude": 9.03, "longitude": 38.74, "has_cold_chain": False},
        ],
        medicines=[{"id": insulin.id, "name": insulin.name, "storage_requirement": "Cold_Chain_2_8C", "minimum_stock_level": 100.0}],
        inventories=[
            {"id": donor_inv.id, "facility_id": donor_cold.id, "medicine_id": insulin.id, "usable_stock": 500.0},
            {"id": recip_inv.id, "facility_id": recip_ambient_only.id, "medicine_id": insulin.id, "usable_stock": 10.0},
        ],
        batches=[
            {
                "id": active_lot.id,
                "facility_id": donor_cold.id,
                "medicine_id": insulin.id,
                "batch_number": active_lot.batch_number,
                "expiry_date": active_lot.expiry_date,
                "quantity_remaining": 500.0,
                "unit_cost_etb": 85.0,
                "status": "Active",
            }
        ],
    )
    assert opt_res["allocations"] == []

    # Manual proposal endpoint must also reject cold-chain incompatible target (409)
    cold_reject = client.post(
        "/api/v1/redistribution/recommendations",
        headers=admin_token_headers,
        json={
            "source_facility_id": donor_cold.id,
            "target_facility_id": recip_ambient_only.id,
            "medicine_id": insulin.id,
            "batch_id": active_lot.id,
            "quantity_recommended": 50.0,
            "priority": "High",
            "rationale": "Should fail cold-chain validation",
        },
    )
    assert cold_reject.status_code == 409
    assert "Cold-chain" in cold_reject.json()["detail"]

    # 2. Inventory API exposes quarantine_stock from Quarantined lots (FR-05.1)
    inv_res = client.get(f"/api/v1/inventory/?facility_id={donor_cold.id}", headers=admin_token_headers)
    assert inv_res.status_code == 200
    assert inv_res.json()[0]["quarantine_stock"] == 45.0

    # 3. DQI detects IQR > 3.0 and IsolationForest transaction outliers (FR-04.3)
    base_dt = datetime.now(timezone.utc) - timedelta(days=90)
    normal_qtys = [10.0, 12.0, 11.0, 13.0, 10.5, 11.5, 12.5, 14.0]
    for idx, q_val in enumerate(normal_qtys):
        db_session.add(
            InventoryTransaction(
                facility_id=donor_cold.id,
                medicine_id=insulin.id,
                batch_id=active_lot.id,
                transaction_type="Issue",
                quantity=q_val,
                transaction_date=base_dt + timedelta(days=idx * 10),
                reference_number=f"NORM-CC-{idx}",
            )
        )
    db_session.add(
        InventoryTransaction(
            facility_id=donor_cold.id,
            medicine_id=insulin.id,
            batch_id=active_lot.id,
            transaction_type="Issue",
            quantity=950.0,
            transaction_date=base_dt + timedelta(days=85),
            reference_number="ANOMALY-CC-SPIKE",
        )
    )
    db_session.commit()

    dq_res = client.get(
        f"/api/v1/data-quality/facilities/{donor_cold.id}/assessment?persist=false",
        headers=admin_token_headers,
    )
    assert dq_res.status_code == 200
    assert dq_res.json()["dqi_score"] < 100.0
    plaus_dim = next(d for d in dq_res.json()["dimensions"] if d["dimension"] == "Plausibility")
    assert plaus_dim["issue_count"] >= 1

    # 4. Forecasting consumes mixed-case "Issue" transactions cleanly (FR-06)
    series, _, _ = ForecastingService(db_session)._get_historical_monthly_consumption(donor_cold.id, insulin.id)
    assert sum(series) >= 950.0


