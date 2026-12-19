import json
import random
import time
from datetime import date, datetime, timedelta, timezone
from typing import Callable, List, Optional, Tuple, TypeVar
from sqlalchemy import case, func, select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.core.exceptions import (
    ConcurrentModificationException,
    DataQualityValidationError,
    DuplicateEntityException,
    EntityNotFoundException,
    PharmaIntelligenceException,
    UnauthorizedActionException,
)
from app.models.audit_log import AuditLog
from app.models.batch import Batch
from app.models.facility import Facility
from app.models.inventory import Inventory
from app.models.medicine import Medicine
from app.models.recommendation import RedistributionRecommendation
from app.models.transaction import InventoryTransaction
from app.schemas.inventory import TransactionCreate
from app.schemas.medicine import BatchCreate, BatchUpdate

T = TypeVar("T")

INBOUND_TRANSACTION_TYPES = {"receipt", "adjustment_positive", "transfer_in"}
OUTBOUND_TRANSACTION_TYPES = {"issue", "adjustment_negative", "transfer_out", "disposal"}
ALLOWED_TRANSACTION_TYPES = INBOUND_TRANSACTION_TYPES | OUTBOUND_TRANSACTION_TYPES
VALID_BATCH_STATUSES = {"Active", "Quarantined", "Expired", "Depleted"}
ACTIVE_RESERVATION_STATUSES = ("Approved", "In_Transit")


def is_sqlite_lock_error(exc: OperationalError) -> bool:
    """Detect transient SQLite/PostgreSQL lock, busy, or serialization errors eligible for retry."""
    msg = str(exc).lower()
    return any(
        token in msg
        for token in (
            "database is locked",
            "database table is locked",
            "busy",
            "snapshot",
            "deadlock detected",
            "could not serialize",
            "lock timeout",
        )
    )


def run_with_concurrency_retry(db: Session, operation: Callable[[], T], max_attempts: int = 4) -> T:
    """Execute a transactional callable, retrying only on transient lock/serialization contention."""
    for attempt in range(max_attempts):
        try:
            return operation()
        except OperationalError as exc:
            db.rollback()
            if is_sqlite_lock_error(exc):
                if attempt < max_attempts - 1:
                    time.sleep(0.015 * (attempt + 1) + random.uniform(0.0, 0.015))
                    continue
                raise ConcurrentModificationException(
                    "Concurrent modification conflict on inventory operation; please retry."
                ) from exc
            raise
    raise ConcurrentModificationException("Concurrent modification conflict; please retry.")


def compute_inventory_metrics(inventory: Inventory, medicine: Optional[Medicine]) -> None:
    """Recompute usable stock, months of stock, and stock categorization consistently."""
    inventory.usable_stock = max(0.0, round(inventory.current_stock - inventory.reserved_stock, 6))
    if inventory.average_monthly_consumption > 0:
        inventory.months_of_stock = round(
            inventory.usable_stock / inventory.average_monthly_consumption, 2
        )
    else:
        inventory.months_of_stock = 999.0 if inventory.usable_stock > 0 else 0.0

    min_level = medicine.minimum_stock_level if medicine else 0.0
    if inventory.usable_stock <= 0:
        inventory.stock_status = "Stockout"
    elif inventory.usable_stock < min_level:
        inventory.stock_status = "Understocked"
    elif min_level > 0 and inventory.usable_stock > (min_level * 3):
        inventory.stock_status = "Overstocked"
    else:
        inventory.stock_status = "Adequate"


def get_reserved_batch_quantity(
    db: Session, batch_id: int, exclude_recommendation_id: Optional[int] = None
) -> float:
    """Sum reserved quantities from Approved / In_Transit recommendations referencing batch_id."""
    stmt = select(func.coalesce(func.sum(RedistributionRecommendation.quantity_recommended), 0.0)).where(
        RedistributionRecommendation.batch_id == batch_id,
        RedistributionRecommendation.status.in_(ACTIVE_RESERVATION_STATUSES),
    )
    if exclude_recommendation_id is not None:
        stmt = stmt.where(RedistributionRecommendation.id != exclude_recommendation_id)
    return float(db.scalar(stmt) or 0.0)


def lock_inventory_row(
    db: Session,
    facility_id: int,
    medicine_id: int,
    create_if_missing: bool = False,
) -> Optional[Inventory]:
    """Fetch an inventory row with a row-level lock (and safe upsert if missing)."""
    stmt = (
        select(Inventory)
        .where(Inventory.facility_id == facility_id, Inventory.medicine_id == medicine_id)
        .with_for_update()
    )
    inv = db.scalars(stmt).first()
    if inv is not None or not create_if_missing:
        return inv

    try:
        with db.begin_nested():
            inv = Inventory(
                facility_id=facility_id,
                medicine_id=medicine_id,
                current_stock=0.0,
                reserved_stock=0.0,
                usable_stock=0.0,
            )
            db.add(inv)
            db.flush()
    except IntegrityError:
        pass
    return db.scalars(stmt).first()


def lock_batch_row(db: Session, batch_id: int) -> Optional[Batch]:
    """Fetch a batch row with a row-level lock."""
    stmt = select(Batch).where(Batch.id == batch_id).with_for_update()
    return db.scalars(stmt).first()


def atomic_adjust_inventory_stock(
    db: Session, inventory_id: int, delta: float, now: datetime
) -> None:
    """Atomically increment or decrement inventory balances, guarding usable/current non-negativity."""
    if delta >= 0:
        new_usable_expr = (Inventory.current_stock + delta) - Inventory.reserved_stock
        stmt = (
            update(Inventory)
            .where(Inventory.id == inventory_id)
            .values(
                current_stock=Inventory.current_stock + delta,
                usable_stock=case(
                    (new_usable_expr <= 1e-9, 0.0),
                    else_=new_usable_expr,
                ),
                last_counted_date=now,
                updated_at=now,
            )
        )
    else:
        qty = abs(delta)
        stmt = (
            update(Inventory)
            .where(
                Inventory.id == inventory_id,
                Inventory.current_stock >= qty,
                Inventory.usable_stock >= qty,
                (Inventory.current_stock - Inventory.reserved_stock) >= qty,
            )
            .values(
                current_stock=case(
                    (Inventory.current_stock - qty <= 1e-9, 0.0),
                    else_=Inventory.current_stock - qty,
                ),
                usable_stock=case(
                    ((Inventory.current_stock - qty) - Inventory.reserved_stock <= 1e-9, 0.0),
                    else_=(Inventory.current_stock - qty) - Inventory.reserved_stock,
                ),
                last_counted_date=now,
                updated_at=now,
            )
        )
    result = db.execute(stmt)
    if result.rowcount != 1:
        raise ConcurrentModificationException(
            "Insufficient usable stock or concurrent inventory modification detected."
        )


def atomic_deduct_batch_stock(
    db: Session,
    batch_id: int,
    facility_id: int,
    medicine_id: int,
    qty: float,
    allowed_statuses: Tuple[str, ...] = ("Active",),
    now: Optional[datetime] = None,
) -> None:
    """Atomically deduct stock from a batch and mark it Depleted when remaining reaches zero."""
    ts = now or datetime.now(timezone.utc)
    stmt = (
        update(Batch)
        .where(
            Batch.id == batch_id,
            Batch.facility_id == facility_id,
            Batch.medicine_id == medicine_id,
            Batch.status.in_(allowed_statuses),
            Batch.quantity_remaining >= qty,
        )
        .values(
            quantity_remaining=case(
                (Batch.quantity_remaining - qty <= 1e-9, 0.0),
                else_=Batch.quantity_remaining - qty,
            ),
            status=case(
                (Batch.quantity_remaining - qty <= 1e-9, "Depleted"),
                else_=Batch.status,
            ),
            updated_at=ts,
        )
    )
    result = db.execute(stmt)
    if result.rowcount != 1:
        raise ConcurrentModificationException(
            f"Batch #{batch_id} has insufficient available stock or was modified concurrently."
        )


def atomic_credit_batch_stock(
    db: Session,
    batch_id: int,
    facility_id: int,
    medicine_id: int,
    qty: float,
    now: Optional[datetime] = None,
) -> None:
    """Atomically credit stock back to an Active or Depleted batch."""
    ts = now or datetime.now(timezone.utc)
    stmt = (
        update(Batch)
        .where(
            Batch.id == batch_id,
            Batch.facility_id == facility_id,
            Batch.medicine_id == medicine_id,
            Batch.status.in_(("Active", "Depleted")),
        )
        .values(
            quantity_remaining=Batch.quantity_remaining + qty,
            status="Active",
            updated_at=ts,
        )
    )
    result = db.execute(stmt)
    if result.rowcount != 1:
        raise ConcurrentModificationException(
            f"Batch #{batch_id} could not be credited due to status or concurrent update."
        )


class InventoryService:
    def __init__(self, db: Session):
        self.db = db

    def record_transaction(
        self,
        tx_in: TransactionCreate,
        user_id: Optional[int] = None,
        ip_address: Optional[str] = None,
    ) -> InventoryTransaction:
        if tx_in.quantity is None or tx_in.quantity <= 0:
            raise DataQualityValidationError("Transaction quantity must be greater than zero.")

        tx_type_raw = (tx_in.transaction_type or "").strip()
        tx_type = tx_type_raw.lower()
        if tx_type not in ALLOWED_TRANSACTION_TYPES:
            raise DataQualityValidationError(
                f"Unsupported transaction type '{tx_in.transaction_type}'."
            )

        def _execute() -> InventoryTransaction:
            try:
                facility = self.db.get(Facility, tx_in.facility_id)
                if not facility:
                    raise EntityNotFoundException(f"Facility with ID {tx_in.facility_id} not found.")

                medicine = self.db.get(Medicine, tx_in.medicine_id)
                if not medicine:
                    raise EntityNotFoundException(f"Medicine with ID {tx_in.medicine_id} not found.")

                inventory = lock_inventory_row(
                    self.db, tx_in.facility_id, tx_in.medicine_id, create_if_missing=True
                )
                if inventory is None:
                    raise ConcurrentModificationException("Unable to acquire inventory row lock.")

                self.db.refresh(inventory)
                stock_before = inventory.current_stock
                usable_before = inventory.usable_stock
                qty = float(tx_in.quantity)
                now = datetime.now(timezone.utc)
                today = date.today()
                resolved_batch_id = tx_in.batch_id
                fefo_allocations: List[dict] = []
                adjust_inventory = True

                if tx_in.batch_id is not None:
                    batch = lock_batch_row(self.db, tx_in.batch_id)
                    if not batch:
                        raise EntityNotFoundException(f"Batch with ID {tx_in.batch_id} not found.")
                    if batch.facility_id != tx_in.facility_id or batch.medicine_id != tx_in.medicine_id:
                        raise UnauthorizedActionException(
                            f"Batch #{batch.id} does not belong to Facility #{tx_in.facility_id} and Medicine #{tx_in.medicine_id}."
                        )

                    if tx_type in INBOUND_TRANSACTION_TYPES:
                        if batch.status in ("Expired", "Quarantined") or batch.expiry_date < today:
                            raise UnauthorizedActionException(
                                f"Cannot receive inbound stock into {batch.status} or expired batch #{batch.id}."
                            )
                        atomic_credit_batch_stock(
                            self.db, batch.id, tx_in.facility_id, tx_in.medicine_id, qty, now=now
                        )
                    else:
                        reserved_for_batch = get_reserved_batch_quantity(self.db, batch.id)
                        available_batch_qty = max(0.0, batch.quantity_remaining - reserved_for_batch)
                        if tx_type != "disposal":
                            if batch.status != "Active" or batch.expiry_date < today:
                                raise UnauthorizedActionException(
                                    f"Cannot execute '{tx_in.transaction_type}' on non-active or expired batch #{batch.id}."
                                )
                            if available_batch_qty < qty:
                                raise UnauthorizedActionException(
                                    f"Insufficient unreserved stock in batch #{batch.id} ({available_batch_qty:.2f} available, {qty:.2f} requested)."
                                )
                            if inventory.usable_stock < qty:
                                raise PharmaIntelligenceException(
                                    f"Insufficient usable stock ({inventory.usable_stock}) for requested quantity ({qty})."
                                )
                            atomic_deduct_batch_stock(
                                self.db,
                                batch.id,
                                tx_in.facility_id,
                                tx_in.medicine_id,
                                qty,
                                allowed_statuses=("Active",),
                                now=now,
                            )
                        else:
                            if batch.status == "Depleted":
                                raise UnauthorizedActionException(f"Batch #{batch.id} is already Depleted.")
                            if available_batch_qty < qty:
                                raise UnauthorizedActionException(
                                    f"Insufficient unreserved stock in batch #{batch.id} for disposal ({available_batch_qty:.2f} available)."
                                )
                            if batch.status == "Active":
                                if inventory.usable_stock < qty:
                                    raise PharmaIntelligenceException(
                                        f"Insufficient usable stock ({inventory.usable_stock}) for disposal ({qty})."
                                    )
                            else:
                                adjust_inventory = False
                            atomic_deduct_batch_stock(
                                self.db,
                                batch.id,
                                tx_in.facility_id,
                                tx_in.medicine_id,
                                qty,
                                allowed_statuses=("Active", "Expired", "Quarantined"),
                                now=now,
                            )
                else:
                    if tx_type in OUTBOUND_TRANSACTION_TYPES:
                        if inventory.usable_stock < qty:
                            raise PharmaIntelligenceException(
                                f"Insufficient usable stock ({inventory.usable_stock}) for requested quantity ({qty})."
                            )

                        # Maintain batch consistency via FEFO allocation when active batches exist
                        candidate_batches = list(
                            self.db.scalars(
                                select(Batch)
                                .where(
                                    Batch.facility_id == tx_in.facility_id,
                                    Batch.medicine_id == tx_in.medicine_id,
                                    Batch.status == "Active",
                                    Batch.quantity_remaining > 0,
                                )
                                .order_by(Batch.expiry_date.asc(), Batch.id.asc())
                                .with_for_update()
                            ).all()
                        )
                        valid_batches = [
                            b for b in candidate_batches if tx_type == "disposal" or b.expiry_date >= today
                        ]
                        any_batches_exist = (
                            self.db.scalar(
                                select(func.count(Batch.id)).where(
                                    Batch.facility_id == tx_in.facility_id,
                                    Batch.medicine_id == tx_in.medicine_id,
                                )
                            )
                            or 0
                        ) > 0

                        if any_batches_exist:
                            remaining_to_allocate = qty
                            for b in valid_batches:
                                if remaining_to_allocate <= 1e-9:
                                    break
                                reserved_b = get_reserved_batch_quantity(self.db, b.id)
                                avail_b = max(0.0, b.quantity_remaining - reserved_b)
                                if avail_b <= 0:
                                    continue
                                take = min(avail_b, remaining_to_allocate)
                                atomic_deduct_batch_stock(
                                    self.db,
                                    b.id,
                                    tx_in.facility_id,
                                    tx_in.medicine_id,
                                    take,
                                    allowed_statuses=("Active",),
                                    now=now,
                                )
                                fefo_allocations.append({"batch_id": b.id, "batch_number": b.batch_number, "quantity": take})
                                remaining_to_allocate -= take

                            if remaining_to_allocate > 1e-6:
                                raise UnauthorizedActionException(
                                    f"Insufficient non-expired unreserved batch stock to fulfill {qty:.2f} units."
                                )
                            if len(fefo_allocations) == 1:
                                resolved_batch_id = fefo_allocations[0]["batch_id"]

                if adjust_inventory:
                    delta = qty if tx_type in INBOUND_TRANSACTION_TYPES else -qty
                    atomic_adjust_inventory_stock(self.db, inventory.id, delta, now)

                self.db.refresh(inventory)
                compute_inventory_metrics(inventory, medicine)
                self.db.flush()

                tx = InventoryTransaction(
                    facility_id=tx_in.facility_id,
                    medicine_id=tx_in.medicine_id,
                    batch_id=resolved_batch_id,
                    transaction_type=tx_in.transaction_type,
                    quantity=qty,
                    reference_number=tx_in.reference_number,
                    notes=tx_in.notes,
                    created_by=user_id,
                )
                self.db.add(tx)
                self.db.flush()

                self.db.add(
                    AuditLog(
                        user_id=user_id,
                        action="RECORD_INVENTORY_TRANSACTION",
                        entity_type="inventory_transactions",
                        entity_id=str(tx.id),
                        ip_address=ip_address,
                        details=json.dumps(
                            {
                                "facility_id": tx_in.facility_id,
                                "medicine_id": tx_in.medicine_id,
                                "batch_id": resolved_batch_id,
                                "fefo_allocations": fefo_allocations or None,
                                "transaction_type": tx_in.transaction_type,
                                "quantity": qty,
                                "reference_number": tx_in.reference_number,
                                "stock_before": stock_before,
                                "stock_after": inventory.current_stock,
                                "usable_before": usable_before,
                                "usable_after": inventory.usable_stock,
                            }
                        ),
                    )
                )

                self.db.commit()
                self.db.refresh(tx)
                return tx
            except Exception:
                self.db.rollback()
                raise

        return run_with_concurrency_retry(self.db, _execute)

    def create_batch(
        self,
        batch_in: BatchCreate,
        user_id: Optional[int] = None,
        ip_address: Optional[str] = None,
    ) -> Batch:
        if batch_in.quantity_initial < 0 or batch_in.quantity_remaining < 0:
            raise DataQualityValidationError("Batch quantities cannot be negative.")
        if batch_in.quantity_remaining > batch_in.quantity_initial:
            raise DataQualityValidationError("Batch quantity_remaining cannot exceed quantity_initial.")
        if batch_in.unit_cost_etb < 0:
            raise DataQualityValidationError("Batch unit_cost_etb cannot be negative.")
        if batch_in.status not in VALID_BATCH_STATUSES:
            raise DataQualityValidationError(f"Unsupported batch status '{batch_in.status}'.")

        def _execute() -> Batch:
            try:
                facility = self.db.get(Facility, batch_in.facility_id)
                if not facility:
                    raise EntityNotFoundException(f"Facility with ID {batch_in.facility_id} not found.")
                medicine = self.db.get(Medicine, batch_in.medicine_id)
                if not medicine:
                    raise EntityNotFoundException(f"Medicine with ID {batch_in.medicine_id} not found.")

                existing = self.db.scalars(
                    select(Batch).where(
                        Batch.facility_id == batch_in.facility_id,
                        Batch.medicine_id == batch_in.medicine_id,
                        Batch.batch_number == batch_in.batch_number,
                    )
                ).first()
                if existing:
                    raise DuplicateEntityException(
                        f"Batch '{batch_in.batch_number}' already exists for Facility #{batch_in.facility_id} and Medicine #{batch_in.medicine_id}."
                    )

                effective_status = batch_in.status
                if batch_in.expiry_date < date.today() and effective_status == "Active":
                    effective_status = "Expired"
                elif batch_in.quantity_remaining == 0 and effective_status == "Active":
                    effective_status = "Depleted"

                payload = batch_in.model_dump()
                payload["status"] = effective_status
                batch = Batch(**payload)
                self.db.add(batch)
                self.db.flush()

                now = datetime.now(timezone.utc)
                inventory = lock_inventory_row(
                    self.db, batch.facility_id, batch.medicine_id, create_if_missing=True
                )
                if inventory is None:
                    raise ConcurrentModificationException("Unable to lock inventory record.")

                active_qty = batch.quantity_remaining if effective_status == "Active" else 0.0
                if active_qty > 0:
                    atomic_adjust_inventory_stock(self.db, inventory.id, active_qty, now)
                    self.db.add(
                        InventoryTransaction(
                            facility_id=batch.facility_id,
                            medicine_id=batch.medicine_id,
                            batch_id=batch.id,
                            transaction_type="Receipt",
                            quantity=active_qty,
                            reference_number=f"BATCH-CREATE-{batch.batch_number}",
                            notes=f"Initial receipt for batch {batch.batch_number}",
                            created_by=user_id,
                        )
                    )

                self.db.refresh(inventory)
                compute_inventory_metrics(inventory, medicine)
                self.db.add(
                    AuditLog(
                        user_id=user_id,
                        action="CREATE_BATCH",
                        entity_type="batches",
                        entity_id=str(batch.id),
                        ip_address=ip_address,
                        details=json.dumps(
                            {
                                "facility_id": batch.facility_id,
                                "medicine_id": batch.medicine_id,
                                "batch_number": batch.batch_number,
                                "quantity_remaining": batch.quantity_remaining,
                                "status": batch.status,
                            }
                        ),
                    )
                )
                self.db.commit()
                self.db.refresh(batch)
                return batch
            except IntegrityError as exc:
                self.db.rollback()
                raise DuplicateEntityException(
                    f"Batch '{batch_in.batch_number}' conflicts with an existing lot."
                ) from exc
            except Exception:
                self.db.rollback()
                raise

        return run_with_concurrency_retry(self.db, _execute)

    def update_batch(
        self,
        batch_id: int,
        batch_in: BatchUpdate,
        user_id: Optional[int] = None,
        ip_address: Optional[str] = None,
    ) -> Batch:
        update_data = batch_in.model_dump(exclude_unset=True)
        if "quantity_initial" in update_data and update_data["quantity_initial"] < 0:
            raise DataQualityValidationError("Batch quantity_initial cannot be negative.")
        if "quantity_remaining" in update_data and update_data["quantity_remaining"] < 0:
            raise DataQualityValidationError("Batch quantity_remaining cannot be negative.")
        if "unit_cost_etb" in update_data and update_data["unit_cost_etb"] < 0:
            raise DataQualityValidationError("Batch unit_cost_etb cannot be negative.")
        if "status" in update_data and update_data["status"] not in VALID_BATCH_STATUSES:
            raise DataQualityValidationError(f"Unsupported batch status '{update_data['status']}'.")

        def _execute() -> Batch:
            try:
                batch = lock_batch_row(self.db, batch_id)
                if not batch:
                    raise EntityNotFoundException("Batch not found")

                old_status = batch.status
                old_qty = batch.quantity_remaining
                old_active_qty = old_qty if old_status == "Active" else 0.0

                new_qty = float(update_data.get("quantity_remaining", old_qty))
                new_status = str(update_data.get("status", old_status))
                new_expiry = update_data.get("expiry_date", batch.expiry_date)

                if new_expiry < date.today() and new_status == "Active":
                    new_status = "Expired"
                elif new_qty == 0 and new_status == "Active":
                    new_status = "Depleted"

                update_data["status"] = new_status
                new_active_qty = new_qty if new_status == "Active" else 0.0
                delta = new_active_qty - old_active_qty

                reserved_for_batch = get_reserved_batch_quantity(self.db, batch.id)
                if reserved_for_batch > 0 and (new_status != "Active" or new_qty < reserved_for_batch):
                    raise UnauthorizedActionException(
                        f"Cannot reduce or deactivate batch #{batch.id} below {reserved_for_batch:.2f} reserved units."
                    )

                medicine = self.db.get(Medicine, batch.medicine_id)
                inventory = lock_inventory_row(
                    self.db, batch.facility_id, batch.medicine_id, create_if_missing=(delta != 0)
                )
                now = datetime.now(timezone.utc)

                if delta != 0 and inventory is not None:
                    atomic_adjust_inventory_stock(self.db, inventory.id, delta, now)
                    tx_type = "Adjustment_Positive" if delta > 0 else "Adjustment_Negative"
                    self.db.add(
                        InventoryTransaction(
                            facility_id=batch.facility_id,
                            medicine_id=batch.medicine_id,
                            batch_id=batch.id,
                            transaction_type=tx_type,
                            quantity=abs(delta),
                            reference_number=f"BATCH-UPDATE-{batch.id}",
                            notes=f"Batch {batch.batch_number} reconciled ({old_status}:{old_qty} -> {new_status}:{new_qty})",
                            created_by=user_id,
                        )
                    )
                    self.db.refresh(inventory)
                    compute_inventory_metrics(inventory, medicine)

                for field, value in update_data.items():
                    setattr(batch, field, value)

                self.db.add(
                    AuditLog(
                        user_id=user_id,
                        action="UPDATE_BATCH",
                        entity_type="batches",
                        entity_id=str(batch.id),
                        ip_address=ip_address,
                        details=json.dumps(
                            {
                                "facility_id": batch.facility_id,
                                "medicine_id": batch.medicine_id,
                                "old_status": old_status,
                                "new_status": new_status,
                                "old_quantity_remaining": old_qty,
                                "new_quantity_remaining": new_qty,
                            }
                        ),
                    )
                )
                self.db.commit()
                self.db.refresh(batch)
                return batch
            except IntegrityError as exc:
                self.db.rollback()
                raise DuplicateEntityException("Batch update conflicts with an existing batch number.") from exc
            except Exception:
                self.db.rollback()
                raise

        return run_with_concurrency_retry(self.db, _execute)

    def delete_batch(
        self,
        batch_id: int,
        user_id: Optional[int] = None,
        ip_address: Optional[str] = None,
    ) -> None:
        def _execute() -> None:
            try:
                batch = lock_batch_row(self.db, batch_id)
                if not batch:
                    raise EntityNotFoundException("Batch not found")

                active_recs = (
                    self.db.scalar(
                        select(func.count(RedistributionRecommendation.id)).where(
                            RedistributionRecommendation.batch_id == batch.id,
                            RedistributionRecommendation.status.in_(("Pending", "Approved", "In_Transit")),
                        )
                    )
                    or 0
                )
                if active_recs > 0:
                    raise UnauthorizedActionException(
                        f"Cannot delete batch #{batch.id} while referenced by active redistribution recommendations."
                    )

                tx_count = (
                    self.db.scalar(
                        select(func.count(InventoryTransaction.id)).where(InventoryTransaction.batch_id == batch.id)
                    )
                    or 0
                )
                if tx_count > 0:
                    raise UnauthorizedActionException(
                        f"Cannot delete batch #{batch.id} with existing bin-card transactions; dispose or adjust stock instead."
                    )

                old_active_qty = batch.quantity_remaining if batch.status == "Active" else 0.0
                if old_active_qty > 0:
                    inventory = lock_inventory_row(self.db, batch.facility_id, batch.medicine_id)
                    if inventory is not None:
                        now = datetime.now(timezone.utc)
                        atomic_adjust_inventory_stock(self.db, inventory.id, -old_active_qty, now)
                        self.db.refresh(inventory)
                        medicine = self.db.get(Medicine, batch.medicine_id)
                        compute_inventory_metrics(inventory, medicine)

                batch_snapshot = {
                    "facility_id": batch.facility_id,
                    "medicine_id": batch.medicine_id,
                    "batch_number": batch.batch_number,
                    "quantity_remaining": batch.quantity_remaining,
                    "status": batch.status,
                }
                self.db.delete(batch)
                self.db.add(
                    AuditLog(
                        user_id=user_id,
                        action="DELETE_BATCH",
                        entity_type="batches",
                        entity_id=str(batch_id),
                        ip_address=ip_address,
                        details=json.dumps(batch_snapshot),
                    )
                )
                self.db.commit()
            except Exception:
                self.db.rollback()
                raise

        run_with_concurrency_retry(self.db, _execute)

    def reconcile_expired_batches(
        self,
        facility_id: Optional[int] = None,
        user_id: Optional[int] = None,
        ip_address: Optional[str] = None,
        facility_ids: Optional[List[int]] = None,
    ) -> dict:
        """
        Transitions past-expiry Active batches to Expired atomically, cancels unexecuted
        transfer reservations referencing those batches, deducts unreserved inventory balances,
        and logs Expiry bin-card transactions + audit entries.
        """
        def _execute() -> dict:
            try:
                today = date.today()
                now = datetime.now(timezone.utc)
                stmt = (
                    select(Batch)
                    .where(Batch.status == "Active", Batch.expiry_date < today)
                    .order_by(Batch.id.asc())
                    .with_for_update()
                )
                if facility_id is not None:
                    stmt = stmt.where(Batch.facility_id == facility_id)
                elif facility_ids is not None:
                    if not facility_ids:
                        return {
                            "batches_expired": 0,
                            "units_expired": 0.0,
                            "estimated_value_lost_etb": 0.0,
                            "recommendations_cancelled": 0,
                            "expired_batch_ids": [],
                        }
                    stmt = stmt.where(Batch.facility_id.in_(facility_ids))
                expired_batches = list(self.db.scalars(stmt).all())

                expired_ids: List[int] = []
                units_expired = 0.0
                value_lost = 0.0
                recs_cancelled = 0

                for batch in expired_batches:
                    qty = float(batch.quantity_remaining or 0.0)
                    # Cancel unexecuted Pending/Approved recommendations referencing this expired batch
                    stale_recs = list(
                        self.db.scalars(
                            select(RedistributionRecommendation)
                            .where(
                                RedistributionRecommendation.batch_id == batch.id,
                                RedistributionRecommendation.status.in_(("Pending", "Approved", "In_Transit")),
                            )
                            .with_for_update()
                        ).all()
                    )
                    inv = lock_inventory_row(self.db, batch.facility_id, batch.medicine_id)
                    medicine = self.db.get(Medicine, batch.medicine_id)

                    for rec in stale_recs:
                        prev_status = rec.status
                        rec.status = "Rejected"
                        rec.reviewed_at = now
                        rec.rationale = (
                            f"{rec.rationale} | Auto-Rejected: source batch #{batch.batch_number} expired on {batch.expiry_date}."
                        )
                        if prev_status in ACTIVE_RESERVATION_STATUSES and inv is not None:
                            rel_qty = min(float(rec.quantity_recommended), float(inv.reserved_stock))
                            inv.reserved_stock = max(0.0, inv.reserved_stock - rel_qty)
                            inv.usable_stock = max(0.0, inv.current_stock - inv.reserved_stock)
                        recs_cancelled += 1

                    if inv is not None and qty > 0:
                        deduct = min(qty, max(0.0, inv.usable_stock))
                        if deduct > 0:
                            inv.current_stock = max(0.0, inv.current_stock - deduct)
                            inv.usable_stock = max(0.0, inv.current_stock - inv.reserved_stock)
                            inv.last_counted_date = now
                            compute_inventory_metrics(inv, medicine)

                    batch.status = "Expired"
                    expired_ids.append(batch.id)
                    units_expired += qty
                    value_lost += round(qty * float(batch.unit_cost_etb or 0.0), 2)

                    if qty > 0:
                        self.db.add(
                            InventoryTransaction(
                                facility_id=batch.facility_id,
                                medicine_id=batch.medicine_id,
                                batch_id=batch.id,
                                transaction_type="Expiry",
                                quantity=qty,
                                reference_number=f"AUTO-EXPIRE-{batch.id}",
                                notes=f"Batch {batch.batch_number} automatically expired (expiry_date={batch.expiry_date}).",
                                created_by=user_id,
                            )
                        )
                    self.db.add(
                        AuditLog(
                            user_id=user_id,
                            action="AUTO_EXPIRE_BATCH",
                            entity_type="batches",
                            entity_id=str(batch.id),
                            ip_address=ip_address,
                            details=json.dumps(
                                {
                                    "facility_id": batch.facility_id,
                                    "medicine_id": batch.medicine_id,
                                    "batch_number": batch.batch_number,
                                    "expiry_date": batch.expiry_date.isoformat(),
                                    "quantity_remaining": qty,
                                }
                            ),
                        )
                    )

                self.db.commit()
                return {
                    "batches_expired": len(expired_ids),
                    "units_expired": round(units_expired, 2),
                    "estimated_value_lost_etb": round(value_lost, 2),
                    "recommendations_cancelled": recs_cancelled,
                    "expired_batch_ids": expired_ids,
                }
            except Exception:
                self.db.rollback()
                raise

        return run_with_concurrency_retry(self.db, _execute)

    def recalculate_consumption_rates(
        self,
        facility_id: Optional[int] = None,
        window_days: int = 90,
        user_id: Optional[int] = None,
        ip_address: Optional[str] = None,
        facility_ids: Optional[List[int]] = None,
    ) -> dict:
        """Recomputes rolling monthly consumption velocity from historical outbound ledger transactions."""
        if window_days <= 0:
            raise DataQualityValidationError("window_days must be greater than zero.")

        try:
            cutoff = datetime.now(timezone.utc) - timedelta(days=window_days)
            months = max(1.0, window_days / 30.0)
            inv_query = select(Inventory)
            if facility_id is not None:
                inv_query = inv_query.where(Inventory.facility_id == facility_id)
            elif facility_ids is not None:
                if not facility_ids:
                    return {"inventories_updated": 0, "window_days": window_days}
                inv_query = inv_query.where(Inventory.facility_id.in_(facility_ids))
            inventories = list(self.db.scalars(inv_query).all())

            updated_count = 0
            outbound_labels = ("issue", "dispensation", "transfer_out")
            for inv in inventories:
                tx_stmt = select(func.coalesce(func.sum(InventoryTransaction.quantity), 0.0)).where(
                    InventoryTransaction.facility_id == inv.facility_id,
                    InventoryTransaction.medicine_id == inv.medicine_id,
                    InventoryTransaction.transaction_date >= cutoff,
                    func.lower(InventoryTransaction.transaction_type).in_(outbound_labels),
                )
                total_out = float(self.db.scalar(tx_stmt) or 0.0)
                if total_out <= 0:
                    continue
                new_amc = round(total_out / months, 2)
                if abs(new_amc - inv.average_monthly_consumption) > 1e-4:
                    inv.average_monthly_consumption = new_amc
                    compute_inventory_metrics(inv, self.db.get(Medicine, inv.medicine_id))
                    updated_count += 1

            if updated_count > 0:
                self.db.add(
                    AuditLog(
                        user_id=user_id,
                        action="RECALCULATE_CONSUMPTION_RATES",
                        entity_type="inventories",
                        entity_id=str(facility_id) if facility_id is not None else "all",
                        ip_address=ip_address,
                        details=json.dumps(
                            {
                                "facility_id": facility_id,
                                "window_days": window_days,
                                "inventories_updated": updated_count,
                            }
                        ),
                    )
                )
            self.db.commit()
            return {"inventories_updated": updated_count, "window_days": window_days}
        except Exception:
            self.db.rollback()
            raise
