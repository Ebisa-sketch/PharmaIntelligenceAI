import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.exceptions import (
    ConcurrentModificationException,
    DataQualityValidationError,
    PharmaIntelligenceException,
    UnauthorizedActionException,
)
from app.database.base import Base
from app.models.audit_log import AuditLog
from app.models.batch import Batch
from app.models.facility import Facility
from app.models.inventory import Inventory
from app.models.medicine import Medicine
from app.models.recommendation import RedistributionRecommendation
from app.models.transaction import InventoryTransaction
from app.schemas.inventory import TransactionCreate
from app.services.inventory_service import InventoryService
from app.services.redistribution_service import RedistributionService


def _seed_facility_pair_and_med(db_session: Session, suffix: str):
    donor = Facility(
        code=f"ETH-INT-DONOR-{suffix}",
        name=f"Integrity Donor {suffix}",
        facility_type="Referral Hospital",
        region="Addis Ababa",
        latitude=9.01,
        longitude=38.75,
        is_active=True,
    )
    recip = Facility(
        code=f"ETH-INT-RECIP-{suffix}",
        name=f"Integrity Recipient {suffix}",
        facility_type="General Hospital",
        region="Addis Ababa",
        latitude=9.04,
        longitude=38.73,
        is_active=True,
    )
    med = Medicine(
        code=f"MED-INT-{suffix}",
        name=f"Integrity Medicine {suffix}",
        category="Antibiotics",
        dosage_form="Tablet",
        strength="500mg",
        unit_of_measure="Pack",
        is_essential=True,
        vital_classification="Vital",
        minimum_stock_level=100.0,
        reorder_point=200.0,
        lead_time_days=14,
    )
    db_session.add_all([donor, recip, med])
    db_session.commit()
    db_session.refresh(donor)
    db_session.refresh(recip)
    db_session.refresh(med)
    return donor, recip, med


def test_inventory_transaction_atomicity_validation_and_audit_history(
    client: TestClient, db_session: Session, admin_token_headers: dict
):
    fac, _, med = _seed_facility_pair_and_med(db_session, "ATOM1")

    # 1. Invalid quantity & unknown transaction_type return 400 with zero side effects
    bad_qty = client.post(
        "/api/v1/inventory/transactions",
        headers=admin_token_headers,
        json={
            "facility_id": fac.id,
            "medicine_id": med.id,
            "transaction_type": "Receipt",
            "quantity": 0.0,
        },
    )
    assert bad_qty.status_code == 400

    bad_type = client.post(
        "/api/v1/inventory/transactions",
        headers=admin_token_headers,
        json={
            "facility_id": fac.id,
            "medicine_id": med.id,
            "transaction_type": "UNKNOWN_MOVEMENT",
            "quantity": 10.0,
        },
    )
    assert bad_type.status_code == 400
    assert (
        db_session.query(Inventory)
        .filter(Inventory.facility_id == fac.id, Inventory.medicine_id == med.id)
        .first()
        is None
    )

    # 2. Failed mid-transaction step rolls back Inventory + Batch + InventoryTransaction atomically
    batch = Batch(
        facility_id=fac.id,
        medicine_id=med.id,
        batch_number="ATOM-LOT-01",
        expiry_date=date.today() + timedelta(days=180),
        quantity_initial=100.0,
        quantity_remaining=100.0,
        unit_cost_etb=10.0,
        status="Active",
    )
    inv = Inventory(
        facility_id=fac.id,
        medicine_id=med.id,
        current_stock=100.0,
        reserved_stock=0.0,
        usable_stock=100.0,
        average_monthly_consumption=50.0,
    )
    db_session.add_all([batch, inv])
    db_session.commit()

    inv_svc = InventoryService(db_session)
    with patch("app.services.inventory_service.AuditLog", side_effect=RuntimeError("Simulated audit write failure")):
        with pytest.raises(RuntimeError, match="Simulated audit write failure"):
            inv_svc.record_transaction(
                TransactionCreate(
                    facility_id=fac.id,
                    medicine_id=med.id,
                    batch_id=batch.id,
                    transaction_type="Issue",
                    quantity=25.0,
                    reference_number="ROLLBACK-TX-1",
                ),
                user_id=1,
            )

    db_session.expire_all()
    db_session.refresh(inv)
    db_session.refresh(batch)
    assert inv.current_stock == 100.0
    assert inv.usable_stock == 100.0
    assert batch.quantity_remaining == 100.0
    assert (
        db_session.query(InventoryTransaction)
        .filter(InventoryTransaction.reference_number == "ROLLBACK-TX-1")
        .first()
        is None
    )

    # 3. Valid transaction persists stock, batch, ledger row, and queryable audit log with IP
    ok_res = client.post(
        "/api/v1/inventory/transactions",
        headers={**admin_token_headers, "X-Forwarded-For": "10.20.30.40"},
        json={
            "facility_id": fac.id,
            "medicine_id": med.id,
            "batch_id": batch.id,
            "transaction_type": "Issue",
            "quantity": 40.0,
            "reference_number": "VALID-TX-1",
        },
    )
    assert ok_res.status_code == 201
    tx_id = ok_res.json()["id"]

    logs_res = client.get(
        f"/api/v1/audit-logs/?action=RECORD_INVENTORY_TRANSACTION&entity_type=inventory_transactions&entity_id={tx_id}",
        headers=admin_token_headers,
    )
    assert logs_res.status_code == 200
    logs = logs_res.json()
    assert len(logs) == 1
    assert logs[0]["ip_address"] == "10.20.30.40"
    details = json.loads(logs[0]["details"])
    assert details["stock_before"] == 100.0
    assert details["stock_after"] == 60.0
    assert details["batch_id"] == batch.id


def test_batch_consistency_fefo_expiry_and_batch_crud_reconciliation(
    client: TestClient, db_session: Session, admin_token_headers: dict
):
    fac_a, fac_b, med = _seed_facility_pair_and_med(db_session, "BATCH1")

    # 1. Create active batch via API -> reconciles Inventory + Receipt tx + AuditLog
    b1_res = client.post(
        "/api/v1/batches/",
        headers=admin_token_headers,
        json={
            "facility_id": fac_a.id,
            "medicine_id": med.id,
            "batch_number": "CONSIST-EARLY",
            "expiry_date": (date.today() + timedelta(days=45)).isoformat(),
            "quantity_initial": 50.0,
            "quantity_remaining": 50.0,
            "unit_cost_etb": 15.0,
            "status": "Active",
        },
    )
    assert b1_res.status_code == 201
    b1_id = b1_res.json()["id"]

    b2_res = client.post(
        "/api/v1/batches/",
        headers=admin_token_headers,
        json={
            "facility_id": fac_a.id,
            "medicine_id": med.id,
            "batch_number": "CONSIST-LATE",
            "expiry_date": (date.today() + timedelta(days=200)).isoformat(),
            "quantity_initial": 80.0,
            "quantity_remaining": 80.0,
            "unit_cost_etb": 15.0,
            "status": "Active",
        },
    )
    assert b2_res.status_code == 201
    b2_id = b2_res.json()["id"]

    # Create an already-expired batch -> excluded from usable/current inventory
    exp_res = client.post(
        "/api/v1/batches/",
        headers=admin_token_headers,
        json={
            "facility_id": fac_a.id,
            "medicine_id": med.id,
            "batch_number": "CONSIST-EXPIRED",
            "expiry_date": (date.today() - timedelta(days=5)).isoformat(),
            "quantity_initial": 30.0,
            "quantity_remaining": 30.0,
            "unit_cost_etb": 10.0,
            "status": "Active",
        },
    )
    assert exp_res.status_code == 201
    assert exp_res.json()["status"] == "Expired"
    exp_id = exp_res.json()["id"]

    db_session.expire_all()
    inv_a = (
        db_session.query(Inventory)
        .filter(Inventory.facility_id == fac_a.id, Inventory.medicine_id == med.id)
        .first()
    )
    assert inv_a.current_stock == 130.0
    assert inv_a.usable_stock == 130.0

    # 2. Foreign batch_id on fac_b rejected (409)
    wrong_fac_tx = client.post(
        "/api/v1/inventory/transactions",
        headers=admin_token_headers,
        json={
            "facility_id": fac_b.id,
            "medicine_id": med.id,
            "batch_id": b1_id,
            "transaction_type": "Issue",
            "quantity": 10.0,
        },
    )
    assert wrong_fac_tx.status_code == 409

    # 3. Issuing from expired batch rejected (409); Disposal of expired batch depletes it without draining active stock
    issue_exp = client.post(
        "/api/v1/inventory/transactions",
        headers=admin_token_headers,
        json={
            "facility_id": fac_a.id,
            "medicine_id": med.id,
            "batch_id": exp_id,
            "transaction_type": "Issue",
            "quantity": 10.0,
        },
    )
    assert issue_exp.status_code == 409

    dispose_exp = client.post(
        "/api/v1/inventory/transactions",
        headers=admin_token_headers,
        json={
            "facility_id": fac_a.id,
            "medicine_id": med.id,
            "batch_id": exp_id,
            "transaction_type": "Disposal",
            "quantity": 30.0,
        },
    )
    assert dispose_exp.status_code == 201
    db_session.expire_all()
    assert db_session.get(Batch, exp_id).status == "Depleted"
    assert db_session.get(Inventory, inv_a.id).usable_stock == 130.0

    # 4. Outbound transaction without batch_id deducts FEFO (b1 completely -> Depleted, b2 partially)
    fefo_issue = client.post(
        "/api/v1/inventory/transactions",
        headers=admin_token_headers,
        json={
            "facility_id": fac_a.id,
            "medicine_id": med.id,
            "transaction_type": "Issue",
            "quantity": 65.0,
            "reference_number": "FEFO-OUT-1",
        },
    )
    assert fefo_issue.status_code == 201
    db_session.expire_all()
    b1_after = db_session.get(Batch, b1_id)
    b2_after = db_session.get(Batch, b2_id)
    inv_after = db_session.get(Inventory, inv_a.id)
    assert b1_after.quantity_remaining == 0.0
    assert b1_after.status == "Depleted"
    assert b2_after.quantity_remaining == 65.0
    assert inv_after.current_stock == 65.0
    assert inv_after.usable_stock == 65.0

    # 5. Receiving back into Depleted non-expired batch reactivates it
    restock = client.post(
        "/api/v1/inventory/transactions",
        headers=admin_token_headers,
        json={
            "facility_id": fac_a.id,
            "medicine_id": med.id,
            "batch_id": b1_id,
            "transaction_type": "Receipt",
            "quantity": 20.0,
        },
    )
    assert restock.status_code == 201
    db_session.expire_all()
    assert db_session.get(Batch, b1_id).status == "Active"
    assert db_session.get(Batch, b1_id).quantity_remaining == 20.0
    assert db_session.get(Inventory, inv_a.id).current_stock == 85.0

    # 6. Deleting a batch with transaction history is rejected (409)
    del_res = client.delete(f"/api/v1/batches/{b1_id}", headers=admin_token_headers)
    assert del_res.status_code == 409


def test_redistribution_approval_batch_transfer_execution_and_audit_trail(
    client: TestClient, db_session: Session, admin_token_headers: dict
):
    donor, recip, med = _seed_facility_pair_and_med(db_session, "REDIST1")

    batch_a = Batch(
        facility_id=donor.id,
        medicine_id=med.id,
        batch_number="REDIST-LOT-A",
        expiry_date=date.today() + timedelta(days=150),
        quantity_initial=100.0,
        quantity_remaining=100.0,
        unit_cost_etb=20.0,
        status="Active",
    )
    batch_b = Batch(
        facility_id=donor.id,
        medicine_id=med.id,
        batch_number="REDIST-LOT-B",
        expiry_date=date.today() + timedelta(days=250),
        quantity_initial=400.0,
        quantity_remaining=400.0,
        unit_cost_etb=20.0,
        status="Active",
    )
    donor_inv = Inventory(
        facility_id=donor.id,
        medicine_id=med.id,
        current_stock=500.0,
        reserved_stock=0.0,
        usable_stock=500.0,
        average_monthly_consumption=50.0,
    )
    recip_inv = Inventory(
        facility_id=recip.id,
        medicine_id=med.id,
        current_stock=10.0,
        reserved_stock=0.0,
        usable_stock=10.0,
        average_monthly_consumption=50.0,
        stock_status="Understocked",
    )
    db_session.add_all([batch_a, batch_b, donor_inv, recip_inv])
    db_session.flush()

    rec1 = RedistributionRecommendation(
        source_facility_id=donor.id,
        target_facility_id=recip.id,
        medicine_id=med.id,
        batch_id=batch_a.id,
        quantity_recommended=70.0,
        transport_distance_km=5.0,
        estimated_transfer_cost_etb=35.0,
        prevented_wastage_cost_etb=1400.0,
        status="Pending",
        priority="High",
        rationale="Batch A transfer 1",
    )
    rec2 = RedistributionRecommendation(
        source_facility_id=donor.id,
        target_facility_id=recip.id,
        medicine_id=med.id,
        batch_id=batch_a.id,
        quantity_recommended=70.0,
        transport_distance_km=5.0,
        estimated_transfer_cost_etb=35.0,
        prevented_wastage_cost_etb=1400.0,
        status="Pending",
        priority="High",
        rationale="Competing Batch A transfer 2",
    )
    rec_over = RedistributionRecommendation(
        source_facility_id=donor.id,
        target_facility_id=recip.id,
        medicine_id=med.id,
        batch_id=batch_b.id,
        quantity_recommended=900.0,
        transport_distance_km=5.0,
        estimated_transfer_cost_etb=100.0,
        prevented_wastage_cost_etb=2000.0,
        status="Pending",
        priority="High",
        rationale="Exceeds donor stock even without approved_quantity override",
    )
    db_session.add_all([rec1, rec2, rec_over])
    db_session.commit()

    # 1. Default approval without approved_quantity still enforces donor usable_stock
    over_resp = client.patch(
        f"/api/v1/redistribution/recommendations/{rec_over.id}/approve",
        headers=admin_token_headers,
    )
    assert over_resp.status_code == 409

    # 2. Approve rec1 -> succeeds, reserves 70 units on donor_inv and locks batch_a capacity
    app1 = client.patch(
        f"/api/v1/redistribution/recommendations/{rec1.id}/approve",
        headers=admin_token_headers,
        json={"rationale": "Approve Batch A first slice"},
    )
    assert app1.status_code == 200
    assert app1.json()["status"] == "Approved"

    # Competing rec2 against SAME batch_a (only 30 unreserved left) must fail (409) even though donor_inv usable is 430
    app2 = client.patch(
        f"/api/v1/redistribution/recommendations/{rec2.id}/approve",
        headers=admin_token_headers,
        json={"rationale": "Should not over-reserve batch A"},
    )
    assert app2.status_code == 409

    # Issuing 40 units directly from batch_a must fail (only 30 unreserved left), while issuing 30 succeeds
    blocked_issue = client.post(
        "/api/v1/inventory/transactions",
        headers=admin_token_headers,
        json={
            "facility_id": donor.id,
            "medicine_id": med.id,
            "batch_id": batch_a.id,
            "transaction_type": "Issue",
            "quantity": 40.0,
        },
    )
    assert blocked_issue.status_code == 409

    # 3. Execute rec1 -> creates recipient Batch lot + updates both inventories + links TXs + audits
    exec_res = client.post(
        f"/api/v1/redistribution/recommendations/{rec1.id}/execute",
        headers=admin_token_headers,
    )
    assert exec_res.status_code == 200
    assert exec_res.json()["status"] == "Completed"

    # Re-executing completed recommendation is rejected (409)
    re_exec = client.post(
        f"/api/v1/redistribution/recommendations/{rec1.id}/execute",
        headers=admin_token_headers,
    )
    assert re_exec.status_code == 409

    db_session.expire_all()
    donor_batch_after = db_session.get(Batch, batch_a.id)
    recip_batch = (
        db_session.query(Batch)
        .filter(
            Batch.facility_id == recip.id,
            Batch.medicine_id == med.id,
            Batch.batch_number == "REDIST-LOT-A",
        )
        .first()
    )
    assert donor_batch_after.quantity_remaining == 30.0
    assert recip_batch is not None
    assert recip_batch.quantity_remaining == 70.0
    assert recip_batch.expiry_date == batch_a.expiry_date
    assert recip_batch.unit_cost_etb == 20.0

    tx_in = (
        db_session.query(InventoryTransaction)
        .filter(
            InventoryTransaction.reference_number == f"TRANSFER-REC-{rec1.id}",
            InventoryTransaction.transaction_type == "TRANSFER_IN",
        )
        .first()
    )
    tx_out = (
        db_session.query(InventoryTransaction)
        .filter(
            InventoryTransaction.reference_number == f"TRANSFER-REC-{rec1.id}",
            InventoryTransaction.transaction_type == "TRANSFER_OUT",
        )
        .first()
    )
    assert tx_out.batch_id == donor_batch_after.id
    assert tx_in.batch_id == recip_batch.id

    recip_inv_after = db_session.get(Inventory, recip_inv.id)
    assert recip_inv_after.current_stock == 80.0
    assert recip_inv_after.usable_stock == 80.0

    # 4. Approve then reject rec2 adjusted down to remaining 30 units -> releases reservation
    app2_ok = client.patch(
        f"/api/v1/redistribution/recommendations/{rec2.id}/approve",
        headers=admin_token_headers,
        json={"approved_quantity": 30.0, "rationale": "Adjust down to remaining 30"},
    )
    assert app2_ok.status_code == 200
    db_session.expire_all()
    assert db_session.get(Inventory, donor_inv.id).reserved_stock == 30.0

    rej_ok = client.patch(
        f"/api/v1/redistribution/recommendations/{rec2.id}/reject",
        headers=admin_token_headers,
        json={"rationale": "Recipient clinical team cancelled request"},
    )
    assert rej_ok.status_code == 200
    assert rej_ok.json()["status"] == "Rejected"
    db_session.expire_all()
    assert db_session.get(Inventory, donor_inv.id).reserved_stock == 0.0

    # Audit log history check for rec1 & rec2
    rec1_audits = client.get(
        f"/api/v1/audit-logs/?entity_type=redistribution_recommendations&entity_id={rec1.id}",
        headers=admin_token_headers,
    ).json()
    assert {entry["action"] for entry in rec1_audits} == {
        "APPROVE_REDISTRIBUTION",
        "EXECUTE_REDISTRIBUTION",
    }

    rec2_audits = client.get(
        f"/api/v1/audit-logs/?entity_type=redistribution_recommendations&entity_id={rec2.id}",
        headers=admin_token_headers,
    ).json()
    assert {entry["action"] for entry in rec2_audits} == {
        "APPROVE_REDISTRIBUTION",
        "REJECT_REDISTRIBUTION",
    }
    reject_details = json.loads(
        next(e["details"] for e in rec2_audits if e["action"] == "REJECT_REDISTRIBUTION")
    )
    assert reject_details["previous_status"] == "Approved"
    assert reject_details["released_reserved_stock"] == 30.0


def test_concurrent_transactions_approvals_and_transfer_executions(tmp_path: Path):
    """Uses independent SQLite file connections across worker threads to verify race safety."""
    db_file = tmp_path / "concurrency_integrity.db"
    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 30.0},
    )
    Base.metadata.create_all(bind=engine)
    SessionMaker = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    with SessionMaker() as seed_db:
        donor, recip, med = _seed_facility_pair_and_med(seed_db, "CONC")
        batch = Batch(
            facility_id=donor.id,
            medicine_id=med.id,
            batch_number="CONC-LOT-01",
            expiry_date=date.today() + timedelta(days=180),
            quantity_initial=100.0,
            quantity_remaining=100.0,
            unit_cost_etb=12.0,
            status="Active",
        )
        inv = Inventory(
            facility_id=donor.id,
            medicine_id=med.id,
            current_stock=100.0,
            reserved_stock=0.0,
            usable_stock=100.0,
            average_monthly_consumption=20.0,
        )
        seed_db.add_all([batch, inv])
        seed_db.flush()

        rec_a = RedistributionRecommendation(
            source_facility_id=donor.id,
            target_facility_id=recip.id,
            medicine_id=med.id,
            batch_id=batch.id,
            quantity_recommended=70.0,
            transport_distance_km=4.0,
            estimated_transfer_cost_etb=20.0,
            prevented_wastage_cost_etb=500.0,
            status="Pending",
            priority="High",
            rationale="Concurrent approval race A",
        )
        rec_b = RedistributionRecommendation(
            source_facility_id=donor.id,
            target_facility_id=recip.id,
            medicine_id=med.id,
            batch_id=batch.id,
            quantity_recommended=70.0,
            transport_distance_km=4.0,
            estimated_transfer_cost_etb=20.0,
            prevented_wastage_cost_etb=500.0,
            status="Pending",
            priority="High",
            rationale="Concurrent approval race B",
        )
        seed_db.add_all([rec_a, rec_b])
        seed_db.commit()
        donor_id, recip_id, med_id, batch_id = donor.id, recip.id, med.id, batch.id
        rec_a_id, rec_b_id = rec_a.id, rec_b.id

    # 1. Two competing recommendations for 70 units each on 100-unit stock: max 1 succeeds
    def _approve_worker(rec_id: int) -> str:
        with SessionMaker() as session:
            try:
                RedistributionService(session).approve_recommendation(
                    rec_id, user_id=1, rationale=f"Worker {rec_id}"
                )
                return "approved"
            except (ConcurrentModificationException, UnauthorizedActionException):
                return "conflict"

    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(_approve_worker, [rec_a_id, rec_b_id, rec_a_id, rec_a_id]))

    assert outcomes.count("approved") == 1
    assert outcomes.count("conflict") == 3

    with SessionMaker() as check_db:
        winning_rec = (
            check_db.query(RedistributionRecommendation)
            .filter(RedistributionRecommendation.status == "Approved")
            .one()
        )
        winner_id = winning_rec.id
        donor_inv = (
            check_db.query(Inventory)
            .filter(Inventory.facility_id == donor_id, Inventory.medicine_id == med_id)
            .one()
        )
        assert donor_inv.reserved_stock == 70.0
        assert donor_inv.usable_stock == 30.0

    # 2. Race 4 threads executing the same Approved transfer -> exactly 1 executes
    def _execute_worker(_: int) -> str:
        with SessionMaker() as session:
            try:
                RedistributionService(session).execute_transfer(winner_id, user_id=1)
                return "executed"
            except (ConcurrentModificationException, UnauthorizedActionException):
                return "conflict"

    with ThreadPoolExecutor(max_workers=4) as pool:
        exec_outcomes = list(pool.map(_execute_worker, range(4)))

    assert exec_outcomes.count("executed") == 1
    assert exec_outcomes.count("conflict") == 3

    with SessionMaker() as check_db:
        donor_inv = (
            check_db.query(Inventory)
            .filter(Inventory.facility_id == donor_id, Inventory.medicine_id == med_id)
            .one()
        )
        recip_inv = (
            check_db.query(Inventory)
            .filter(Inventory.facility_id == recip_id, Inventory.medicine_id == med_id)
            .one()
        )
        assert donor_inv.current_stock == 30.0
        assert donor_inv.reserved_stock == 0.0
        assert recip_inv.current_stock == 70.0
        assert (
            check_db.query(InventoryTransaction)
            .filter(InventoryTransaction.reference_number == f"TRANSFER-REC-{winner_id}")
            .count()
            == 2
        )

    # 3. Race 4 threads issuing 10 units each against remaining 30 units -> exactly 3 succeed, 1 rejected
    def _issue_worker(idx: int) -> str:
        with SessionMaker() as session:
            try:
                InventoryService(session).record_transaction(
                    TransactionCreate(
                        facility_id=donor_id,
                        medicine_id=med_id,
                        batch_id=batch_id,
                        transaction_type="Issue",
                        quantity=10.0,
                        reference_number=f"CONC-ISSUE-{idx}",
                    ),
                    user_id=1,
                )
                return "issued"
            except (
                ConcurrentModificationException,
                DataQualityValidationError,
                UnauthorizedActionException,
                PharmaIntelligenceException,
            ):
                return "rejected"

    with ThreadPoolExecutor(max_workers=4) as pool:
        issue_outcomes = list(pool.map(_issue_worker, range(4)))

    assert issue_outcomes.count("issued") == 3
    assert issue_outcomes.count("rejected") == 1

    with SessionMaker() as final_db:
        final_inv = (
            final_db.query(Inventory)
            .filter(Inventory.facility_id == donor_id, Inventory.medicine_id == med_id)
            .one()
        )
        final_batch = final_db.get(Batch, batch_id)
        assert final_inv.current_stock == 0.0
        assert final_inv.usable_stock == 0.0
        assert final_batch.quantity_remaining == 0.0
        assert final_batch.status == "Depleted"

    engine.dispose()
