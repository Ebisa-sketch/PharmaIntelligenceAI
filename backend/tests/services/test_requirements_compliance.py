from datetime import date, timedelta
from types import SimpleNamespace
import pytest
from sqlalchemy.orm import Session

from app.api.dependencies import get_client_ip
from app.core.exceptions import UnauthorizedActionException
from app.core.security import create_refresh_token
from app.models import AuditLog, Batch, Facility, Inventory, Medicine, RedistributionRecommendation, User
from app.services.auth_service import AuthService
from app.services.import_service import ImportService
from app.services.pdf_export import build_executive_pdf
from app.services.redistribution_service import RedistributionService
from app.services.stockout_service import StockoutService


def test_idempotent_sha256_import_prevents_duplicates(db_session: Session):
    """FR-03.5: Re-importing identical file bytes must be idempotent and skip duplicates."""
    service = ImportService(db_session)
    csv_bytes = (
        "medicine_code,batch_number,expiry_date,quantity,unit_cost_etb\n"
        "MED-AMOX-500,BATCH-IDEM-01,2028-09-30,500,12.0\n"
    ).encode("utf-8")

    first = service.import_inventory_batches(
        file_bytes=csv_bytes,
        filename="idem_batches.csv",
        facility_id=1,
        user_id=1,
    )
    assert first["valid_rows"] == 1
    assert first["status"] == "COMPLETED"

    # Re-upload exact same content
    replay = service.import_inventory_batches(
        file_bytes=csv_bytes,
        filename="idem_batches_reupload.csv",
        facility_id=1,
        user_id=1,
    )
    assert replay["status"] == "DUPLICATE_SKIPPED"
    assert replay["idempotent_replay"] is True
    assert replay["valid_rows"] == 0
    assert replay["import_id"] == first["import_id"]

    # Confirm batch was not doubled
    batch = db_session.query(Batch).filter(Batch.batch_number == "BATCH-IDEM-01").first()
    assert batch is not None
    assert batch.quantity_remaining == 500.0


def test_redistribution_approval_allows_quantity_modification(db_session: Session):
    """FR-09.4: Pharmacist can modify transfer quantity on approval while protecting donor stock."""
    fac2 = Facility(
        code="ETH-REQ-02",
        name="Req Compliance Recipient",
        facility_type="General Hospital",
        region="Oromia",
        latitude=8.55,
        longitude=39.27,
        is_active=True,
    )
    med = Medicine(
        code="MED-REQ-INS",
        name="Insulin Test Requirement",
        category="Endocrine",
        dosage_form="Vial",
        strength="100IU/mL",
        unit_of_measure="Vial",
        is_essential=True,
        vital_classification="Vital",
        minimum_stock_level=100.0,
        reorder_point=200.0,
        lead_time_days=20,
    )
    db_session.add_all([fac2, med])
    db_session.flush()

    donor_inv = Inventory(
        facility_id=1,
        medicine_id=med.id,
        current_stock=1000.0,
        reserved_stock=0.0,
        usable_stock=1000.0,
        average_monthly_consumption=120.0,
    )
    batch = Batch(
        facility_id=1,
        medicine_id=med.id,
        batch_number="REQ-BATCH-01",
        expiry_date=date.today() + timedelta(days=180),
        quantity_initial=1000.0,
        quantity_remaining=1000.0,
        unit_cost_etb=50.0,
        status="Active",
    )
    db_session.add_all([donor_inv, batch])
    db_session.flush()

    rec = RedistributionRecommendation(
        source_facility_id=1,
        target_facility_id=fac2.id,
        medicine_id=med.id,
        batch_id=batch.id,
        quantity_recommended=400.0,
        transport_distance_km=95.0,
        estimated_transfer_cost_etb=200.0,
        prevented_wastage_cost_etb=2000.0,
        status="Pending",
        priority="High",
        rationale="Initial MILP suggestion",
    )
    db_session.add(rec)
    db_session.commit()

    service = RedistributionService(db_session)

    # Exceeding donor usable stock must be rejected
    with pytest.raises(UnauthorizedActionException):
        service.approve_recommendation(
            rec.id, user_id=1, rationale="Over capacity", approved_quantity=1500.0
        )

    # Modifying down to 250 units scales costs and reserves 250 units
    approved = service.approve_recommendation(
        rec.id,
        user_id=1,
        rationale="Adjusted after ward count",
        approved_quantity=250.0,
        ip_address="192.168.10.42",
    )
    assert approved.status == "Approved"
    assert approved.quantity_recommended == 250.0
    assert approved.estimated_transfer_cost_etb == pytest.approx(125.0, rel=1e-2)
    db_session.refresh(donor_inv)
    assert donor_inv.reserved_stock == 250.0
    assert donor_inv.usable_stock == 750.0

    audit_row = (
        db_session.query(AuditLog)
        .filter(
            AuditLog.action == "APPROVE_REDISTRIBUTION",
            AuditLog.entity_id == str(rec.id),
        )
        .order_by(AuditLog.id.desc())
        .first()
    )
    assert audit_row is not None
    assert audit_row.ip_address == "192.168.10.42"


def test_stockout_flags_data_insufficient_when_velocity_missing(db_session: Session):
    """FR-07.4: Missing consumption velocity or lead time surfaces explicit Data Insufficient flag."""
    med = Medicine(
        code="MED-NODEMAND",
        name="Newly Added Unlogged Med",
        category="Analgesics",
        dosage_form="Tablet",
        strength="100mg",
        unit_of_measure="Tablet",
        is_essential=True,
        vital_classification="Essential",
        minimum_stock_level=50.0,
        reorder_point=100.0,
        lead_time_days=0,
    )
    db_session.add(med)
    db_session.flush()

    inv = Inventory(
        facility_id=1,
        medicine_id=med.id,
        current_stock=300.0,
        reserved_stock=0.0,
        usable_stock=300.0,
        average_monthly_consumption=0.0,
    )
    db_session.add(inv)
    db_session.commit()

    service = StockoutService(db_session)
    risks = service.evaluate_facility_stockouts(facility_id=1, persist=False)
    target = next(item for item in risks if item.medicine_id == med.id)

    assert target.data_insufficient is True
    assert target.risk_level == "Data Insufficient"
    assert target.data_warning is not None
    assert "Data Insufficient" in target.data_warning


def test_get_client_ip_helper():
    """FR-12.2: Client IP resolution prioritizes X-Forwarded-For over socket client."""
    req_fwd = SimpleNamespace(
        headers={"x-forwarded-for": "10.20.30.40, 172.16.0.1"},
        client=SimpleNamespace(host="127.0.0.1"),
    )
    assert get_client_ip(req_fwd) == "10.20.30.40"

    req_direct = SimpleNamespace(headers={}, client=SimpleNamespace(host="10.0.0.5"))
    assert get_client_ip(req_direct) == "10.0.0.5"
    assert get_client_ip(None) is None


def test_refresh_token_rotation_and_pdf_export(db_session: Session):
    """FR-01.2 & FR-11.1/11.2: Refresh token issuance/verification & valid PDF dossier generation."""
    user = db_session.query(User).first()
    assert user is not None

    auth_svc = AuthService(db_session)
    refresh_jwt = auth_svc.create_refresh_token_for_user(user)
    assert refresh_jwt
    rotated = auth_svc.refresh_token(refresh_jwt)
    assert rotated is not None
    assert rotated.user_id == user.id
    assert rotated.access_token

    explicit_refresh = create_refresh_token(subject=str(user.id))
    assert auth_svc.refresh_token(explicit_refresh) is not None
    assert auth_svc.refresh_token("invalid.token.string") is None

    pdf_bytes = build_executive_pdf(
        title="PharmaIntelligence AI - Executive Supply Dossier",
        lines=[
            "Scope: Tikur Anbessa Specialized Hospital",
            "Confidentiality Notice: Decision-support analytics only.",
        ],
    )
    assert pdf_bytes.startswith(b"%PDF-1.4")
    assert b"%%EOF" in pdf_bytes
    assert b"PharmaIntelligence AI" in pdf_bytes

