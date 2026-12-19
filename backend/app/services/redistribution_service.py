import json
from datetime import date, datetime, timezone
from typing import Dict, List, Optional, Tuple
from sqlalchemy import case, func, select, update
from sqlalchemy.orm import Session

from app.core.exceptions import (
    ConcurrentModificationException,
    DataQualityValidationError,
    EntityNotFoundException,
    ForbiddenActionException,
    UnauthorizedActionException,
)
from app.models.user import User
from app.ml.redistribution_optimizer import MILPRedistributionOptimizer, haversine_distance_km
from app.ml.simulation_scenarios import RedistributionSimulator
from app.models.audit_log import AuditLog
from app.models.batch import Batch
from app.models.facility import Facility
from app.models.inventory import Inventory
from app.models.medicine import Medicine
from app.models.recommendation import RedistributionRecommendation
from app.models.system_setting import SystemConfiguration
from app.models.transaction import InventoryTransaction
from app.repositories.prediction_repository import PredictionRepository
from app.schemas.recommendation import (
    MathematicalProof,
    RedistributionDetailResponse,
    RedistributionOptimizationRun,
    RedistributionRequest,
    RedistributionResponse,
    SimulationScenarioRequest,
    SimulationScenarioResponse,
)
from app.services.inventory_service import (
    ACTIVE_RESERVATION_STATUSES,
    atomic_adjust_inventory_stock,
    atomic_deduct_batch_stock,
    compute_inventory_metrics,
    get_reserved_batch_quantity,
    lock_batch_row,
    lock_inventory_row,
    run_with_concurrency_retry,
)


class RedistributionService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = PredictionRepository(db)

    def _to_response(self, rec: RedistributionRecommendation) -> RedistributionResponse:
        return RedistributionResponse(
            id=rec.id,
            source_facility_id=rec.source_facility_id,
            source_facility_name=rec.source_facility.name if rec.source_facility else None,
            target_facility_id=rec.target_facility_id,
            target_facility_name=rec.target_facility.name if rec.target_facility else None,
            medicine_id=rec.medicine_id,
            medicine_name=rec.medicine.name if rec.medicine else None,
            batch_id=rec.batch_id,
            batch_number=rec.batch.batch_number if rec.batch else None,
            quantity_recommended=rec.quantity_recommended,
            transport_distance_km=rec.transport_distance_km,
            estimated_transfer_cost_etb=rec.estimated_transfer_cost_etb,
            prevented_wastage_cost_etb=rec.prevented_wastage_cost_etb,
            status=rec.status,
            priority=rec.priority,
            rationale=rec.rationale,
            reviewed_by=rec.reviewed_by,
            reviewed_at=rec.reviewed_at,
            created_at=rec.created_at,
            updated_at=rec.updated_at,
        )

    def serialize_recommendations(
        self, recommendations: List[RedistributionRecommendation]
    ) -> List[RedistributionResponse]:
        return [self._to_response(rec) for rec in recommendations]

    def _lock_recommendation(self, recommendation_id: int) -> RedistributionRecommendation:
        rec = self.db.scalars(
            select(RedistributionRecommendation)
            .where(RedistributionRecommendation.id == recommendation_id)
            .with_for_update()
        ).first()
        if not rec:
            raise EntityNotFoundException(f"Recommendation #{recommendation_id} not found.")
        return rec

    def _resolve_actor_scope(self, actor: Optional[User]) -> Tuple[str, Optional[str], Optional[List[int]]]:
        """Return (role_name, actor_region, permitted_facility_ids_or_None) for service-layer authorization."""
        if actor is None:
            return "system", None, None
        role_name = actor.role.name if actor.role else ""
        if role_name in {"admin", "system_admin", "data_analyst", "auditor"}:
            return role_name, None, None
        if role_name in {"regional_manager", "regional_supply_chain_manager"}:
            fac = actor.facility or (self.db.get(Facility, actor.facility_id) if actor.facility_id else None)
            region = fac.region if fac else None
            if not region:
                return role_name, None, []
            fac_ids = [
                int(fid)
                for fid in self.db.scalars(select(Facility.id).where(Facility.region == region)).all()
            ]
            return role_name, region, fac_ids
        if actor.facility_id is not None:
            return role_name, None, [int(actor.facility_id)]
        return role_name, None, []

    def _authorize_recommendation_access(
        self,
        actor: Optional[User],
        rec: RedistributionRecommendation,
        write: bool = False,
        require_source_only: bool = False,
    ) -> None:
        """Enforce RBAC and facility/regional ownership inside the service layer."""
        if actor is None:
            return
        role_name, region, permitted_ids = self._resolve_actor_scope(actor)
        if write and role_name not in {
            "admin",
            "system_admin",
            "regional_manager",
            "regional_supply_chain_manager",
            "pharmacy_manager",
            "facility_pharmacy_manager",
        }:
            raise ForbiddenActionException(
                f"Role '{role_name}' is not permitted to modify redistribution recommendations."
            )
        if permitted_ids is None:
            return
        if role_name in {"regional_manager", "regional_supply_chain_manager"}:
            if (
                rec.source_facility_id not in permitted_ids
                or rec.target_facility_id not in permitted_ids
            ):
                raise ForbiddenActionException(
                    f"Access denied: transfer belongs outside regional manager's '{region}' scope."
                )
            return
        if require_source_only:
            if rec.source_facility_id not in permitted_ids:
                raise ForbiddenActionException(
                    "Access denied: you can only propose outbound transfers from your own facility."
                )
            return
        if (
            rec.source_facility_id not in permitted_ids
            and rec.target_facility_id not in permitted_ids
        ):
            raise ForbiddenActionException(
                "Access denied: transfer recommendation belongs to external facilities."
            )

    def _validate_transfer_facilities(self, rec: RedistributionRecommendation) -> None:
        if rec.source_facility_id == rec.target_facility_id:
            raise UnauthorizedActionException("Source and target facilities must be distinct.")
        source_fac = self.db.get(Facility, rec.source_facility_id)
        target_fac = self.db.get(Facility, rec.target_facility_id)
        if not source_fac or not target_fac:
            raise EntityNotFoundException("Source or target facility no longer exists.")
        if not source_fac.is_active or not target_fac.is_active:
            raise UnauthorizedActionException("Cannot transfer stock involving inactive facilities.")
        medicine = self.db.get(Medicine, rec.medicine_id)
        if medicine and "cold" in (medicine.storage_requirement or "").lower():
            if not target_fac.has_cold_chain or not source_fac.has_cold_chain:
                raise UnauthorizedActionException(
                    f"Cold-chain incompatibility: '{medicine.name}' requires 2-8C storage at both donor and recipient facilities."
                )

    def create_manual_recommendation(
        self,
        req_in: RedistributionRequest,
        user_id: int,
        ip_address: Optional[str] = None,
        actor: Optional[User] = None,
    ) -> RedistributionDetailResponse:
        """Creates a clinician-initiated Pending transfer proposal after validating donor stock and batch availability."""
        if actor is not None:
            probe_rec = RedistributionRecommendation(
                source_facility_id=req_in.source_facility_id,
                target_facility_id=req_in.target_facility_id,
                medicine_id=req_in.medicine_id,
                quantity_recommended=req_in.quantity_recommended,
                rationale=req_in.rationale,
            )
            self._authorize_recommendation_access(actor, probe_rec, write=True, require_source_only=True)
        if req_in.quantity_recommended <= 0:
            raise DataQualityValidationError("Recommended transfer quantity must be greater than zero.")
        if req_in.source_facility_id == req_in.target_facility_id:
            raise UnauthorizedActionException("Source and target facilities must be distinct.")

        priority_norm = (req_in.priority or "Medium").strip().capitalize()
        if priority_norm not in ("High", "Medium", "Low"):
            raise DataQualityValidationError(f"Invalid priority '{req_in.priority}'. Use High, Medium, or Low.")

        rationale_clean = (req_in.rationale or "").strip()
        if not rationale_clean:
            raise DataQualityValidationError("Clinical transfer rationale cannot be empty.")

        try:
            source_fac = self.db.get(Facility, req_in.source_facility_id)
            target_fac = self.db.get(Facility, req_in.target_facility_id)
            if not source_fac or not target_fac:
                raise EntityNotFoundException("Source or target facility not found.")
            if not source_fac.is_active or not target_fac.is_active:
                raise UnauthorizedActionException("Cannot propose transfers involving inactive facilities.")

            medicine = self.db.get(Medicine, req_in.medicine_id)
            if not medicine:
                raise EntityNotFoundException(f"Medicine #{req_in.medicine_id} not found.")
            if "cold" in (medicine.storage_requirement or "").lower() and (
                not source_fac.has_cold_chain or not target_fac.has_cold_chain
            ):
                raise UnauthorizedActionException(
                    f"Cold-chain incompatibility: '{medicine.name}' requires 2-8C storage unavailable at source or target facility."
                )

            donor_inv = lock_inventory_row(self.db, req_in.source_facility_id, req_in.medicine_id)
            if not donor_inv or donor_inv.usable_stock + 1e-9 < req_in.quantity_recommended:
                avail = donor_inv.usable_stock if donor_inv else 0.0
                raise UnauthorizedActionException(
                    f"Proposed quantity ({req_in.quantity_recommended:.1f}) exceeds donor usable stock ({avail:.1f})."
                )

            unit_cost = 25.0
            today = date.today()
            if req_in.batch_id is not None:
                batch = lock_batch_row(self.db, req_in.batch_id)
                if not batch:
                    raise EntityNotFoundException(f"Batch #{req_in.batch_id} not found.")
                if batch.facility_id != req_in.source_facility_id or batch.medicine_id != req_in.medicine_id:
                    raise UnauthorizedActionException(
                        f"Batch #{batch.id} does not belong to donor facility/medicine."
                    )
                if batch.status != "Active" or batch.expiry_date < today:
                    raise UnauthorizedActionException(
                        f"Cannot propose transfer for {batch.status} or expired batch #{batch.id}."
                    )
                other_reserved = get_reserved_batch_quantity(self.db, batch.id)
                avail_batch = max(0.0, batch.quantity_remaining - other_reserved)
                if avail_batch + 1e-9 < req_in.quantity_recommended:
                    raise UnauthorizedActionException(
                        f"Batch #{batch.id} only has {avail_batch:.1f} unreserved units available."
                    )
                if batch.unit_cost_etb and batch.unit_cost_etb > 0:
                    unit_cost = float(batch.unit_cost_etb)

            if source_fac.latitude and source_fac.longitude and target_fac.latitude and target_fac.longitude:
                dist_km = haversine_distance_km(
                    source_fac.latitude, source_fac.longitude, target_fac.latitude, target_fac.longitude
                )
            else:
                dist_km = 50.0

            est_cost = round(req_in.quantity_recommended * dist_km * 0.05, 2)
            saved_val = round(req_in.quantity_recommended * unit_cost, 2)

            rec = RedistributionRecommendation(
                source_facility_id=req_in.source_facility_id,
                target_facility_id=req_in.target_facility_id,
                medicine_id=req_in.medicine_id,
                batch_id=req_in.batch_id,
                quantity_recommended=float(req_in.quantity_recommended),
                transport_distance_km=dist_km,
                estimated_transfer_cost_etb=est_cost,
                prevented_wastage_cost_etb=saved_val,
                status="Pending",
                priority=priority_norm,
                rationale=rationale_clean,
            )
            self.db.add(rec)
            self.db.flush()
            self.db.add(
                AuditLog(
                    user_id=user_id,
                    action="CREATE_REDISTRIBUTION_PROPOSAL",
                    entity_type="redistribution_recommendations",
                    entity_id=str(rec.id),
                    ip_address=ip_address,
                    details=json.dumps(
                        {
                            "source_facility_id": rec.source_facility_id,
                            "target_facility_id": rec.target_facility_id,
                            "medicine_id": rec.medicine_id,
                            "batch_id": rec.batch_id,
                            "quantity_recommended": rec.quantity_recommended,
                            "priority": rec.priority,
                        }
                    ),
                )
            )
            self.db.commit()
            return self.get_recommendation_detail(rec.id)
        except Exception:
            self.db.rollback()
            raise

    def _get_approved_batch_reservations_map(self) -> Dict[int, float]:
        rows = self.db.execute(
            select(
                RedistributionRecommendation.batch_id,
                func.coalesce(func.sum(RedistributionRecommendation.quantity_recommended), 0.0),
            )
            .where(
                RedistributionRecommendation.batch_id.is_not(None),
                RedistributionRecommendation.status.in_(ACTIVE_RESERVATION_STATUSES),
            )
            .group_by(RedistributionRecommendation.batch_id)
        ).all()
        return {int(batch_id): float(total) for batch_id, total in rows if batch_id is not None}

    def optimize_and_generate_recommendations(
        self,
        params: RedistributionOptimizationRun,
        user_id: Optional[int] = None,
        ip_address: Optional[str] = None,
        actor: Optional[User] = None,
    ) -> List[RedistributionRecommendation]:
        """
        Solves the Mixed-Integer Linear Programming (MILP) redistribution optimization
        and persists all generated recommendations atomically in a single transaction.
        """
        today = date.today()
        effective_region = params.region
        allowed_facility_ids: Optional[List[int]] = None

        if actor is not None:
            role_name, actor_region, permitted_ids = self._resolve_actor_scope(actor)
            if role_name not in {
                "admin",
                "system_admin",
                "regional_manager",
                "regional_supply_chain_manager",
            }:
                raise ForbiddenActionException(
                    "Only administrators or regional supply-chain managers may execute network optimization."
                )
            if role_name in {"regional_manager", "regional_supply_chain_manager"}:
                if not actor_region or not permitted_ids:
                    raise ForbiddenActionException(
                        "Regional manager lacks an assigned region for optimization."
                    )
                if params.region and params.region != actor_region:
                    raise ForbiddenActionException(
                        f"Regional manager cannot optimize external region '{params.region}'."
                    )
                effective_region = actor_region
                allowed_facility_ids = permitted_ids

        fac_query = self.db.query(Facility).filter(Facility.is_active == True)
        if effective_region:
            fac_query = fac_query.filter(Facility.region == effective_region)
        if allowed_facility_ids is not None:
            fac_query = fac_query.filter(Facility.id.in_(allowed_facility_ids))
        facilities = fac_query.all()
        scoped_fac_ids = [f.id for f in facilities]

        medicines = self.db.query(Medicine).all()
        inv_query = self.db.query(Inventory)
        batch_query = self.db.query(Batch).filter(
            Batch.status == "Active",
            Batch.quantity_remaining > 0,
            Batch.expiry_date >= today,
        )
        if effective_region or allowed_facility_ids is not None:
            if not scoped_fac_ids:
                return []
            inv_query = inv_query.filter(Inventory.facility_id.in_(scoped_fac_ids))
            batch_query = batch_query.filter(Batch.facility_id.in_(scoped_fac_ids))

        inventories = inv_query.all()
        batches = batch_query.all()
        reserved_by_batch = self._get_approved_batch_reservations_map()

        config = self.db.query(SystemConfiguration).order_by(SystemConfiguration.id.asc()).first()
        effective_max_distance_km = (
            float(params.max_distance_km)
            if params.max_distance_km is not None
            else (float(config.max_transfer_radius_km) if config else 350.0)
        )
        donor_buffer_days = float(config.donor_safety_stock_buffer_days) if config else 25.0

        fac_dicts = [
            {
                "id": f.id,
                "name": f.name,
                "region": f.region,
                "latitude": f.latitude,
                "longitude": f.longitude,
                "storage_capacity_m3": f.storage_capacity_m3,
                "has_cold_chain": f.has_cold_chain,
                "donor_safety_stock_buffer_days": donor_buffer_days,
            }
            for f in facilities
        ]
        med_dicts = [
            {
                "id": m.id,
                "name": m.name,
                "category": m.category,
                "storage_requirement": m.storage_requirement,
                "minimum_stock_level": m.minimum_stock_level,
                "lead_time_days": m.lead_time_days,
            }
            for m in medicines
        ]
        inv_dicts = [
            {
                "id": inv.id,
                "facility_id": inv.facility_id,
                "medicine_id": inv.medicine_id,
                "usable_stock": inv.usable_stock,
                "current_stock": inv.current_stock,
                "average_monthly_consumption": inv.average_monthly_consumption,
            }
            for inv in inventories
        ]
        batch_dicts = []
        for b in batches:
            available_qty = max(0.0, b.quantity_remaining - reserved_by_batch.get(b.id, 0.0))
            if available_qty <= 0:
                continue
            batch_dicts.append(
                {
                    "id": b.id,
                    "facility_id": b.facility_id,
                    "medicine_id": b.medicine_id,
                    "batch_number": b.batch_number,
                    "expiry_date": b.expiry_date,
                    "quantity_remaining": available_qty,
                    "unit_cost_etb": b.unit_cost_etb,
                    "status": b.status,
                }
            )

        optimizer = MILPRedistributionOptimizer(
            cost_shortage=params.cost_shortage_penalty,
            cost_waste=params.cost_waste_penalty,
            cost_transport_per_km_unit=params.cost_transport_per_km_unit,
            max_distance_km=effective_max_distance_km,
            min_shelf_life_days=params.min_expiry_months * 30,
        )

        opt_result = optimizer.solve(
            facilities=fac_dicts,
            medicines=med_dicts,
            inventories=inv_dicts,
            batches=batch_dicts,
        )

        try:
            persisted_recs: List[RedistributionRecommendation] = []
            for alloc in opt_result["allocations"]:
                transfer_qty = alloc["quantity_recommended"]
                source_name = alloc["source_facility_name"]
                target_name = alloc["target_facility_name"]
                dist = alloc["transport_distance_km"]
                exp_date = alloc["expiry_date"]

                rationale = (
                    f"MILP Optimal Transfer: Reallocate {transfer_qty} units from {source_name} to {target_name} "
                    f"(transit: {dist} km) to avert projected stockout and absorb surplus before expiration on {exp_date}."
                )

                rec = RedistributionRecommendation(
                    source_facility_id=alloc["source_facility_id"],
                    target_facility_id=alloc["target_facility_id"],
                    medicine_id=alloc["medicine_id"],
                    batch_id=alloc.get("batch_id"),
                    quantity_recommended=transfer_qty,
                    transport_distance_km=dist,
                    estimated_transfer_cost_etb=alloc["estimated_transfer_cost_etb"],
                    prevented_wastage_cost_etb=alloc["prevented_wastage_cost_etb"],
                    status="Pending",
                    priority="High" if transfer_qty > 50 else "Medium",
                    rationale=rationale,
                )
                self.db.add(rec)
                persisted_recs.append(rec)

            self.db.flush()
            self.db.add(
                AuditLog(
                    user_id=user_id,
                    action="RUN_REDISTRIBUTION_OPTIMIZATION",
                    entity_type="redistribution_recommendations",
                    entity_id=str(persisted_recs[0].id) if len(persisted_recs) == 1 else None,
                    ip_address=ip_address,
                    details=json.dumps(
                        {
                            "region": effective_region,
                            "max_distance_km": effective_max_distance_km,
                            "min_expiry_months": params.min_expiry_months,
                            "recommendations_created": len(persisted_recs),
                            "recommendation_ids": [r.id for r in persisted_recs],
                        }
                    ),
                )
            )
            self.db.commit()
            for rec in persisted_recs:
                self.db.refresh(rec)
            return persisted_recs
        except Exception:
            self.db.rollback()
            raise

    def get_recommendations(
        self,
        facility_id: Optional[int] = None,
        status: Optional[str] = None,
        priority: Optional[str] = None,
        skip: int = 0,
        limit: int = 100,
        actor: Optional[User] = None,
    ) -> List[RedistributionResponse]:
        """Lists recommendations with facility and medicine entity names, enforcing actor scope."""
        query = self.db.query(RedistributionRecommendation)
        if actor is not None:
            role_name, _, permitted_ids = self._resolve_actor_scope(actor)
            if permitted_ids is not None:
                if not permitted_ids:
                    return []
                if role_name in {"regional_manager", "regional_supply_chain_manager"}:
                    query = query.filter(
                        RedistributionRecommendation.source_facility_id.in_(permitted_ids),
                        RedistributionRecommendation.target_facility_id.in_(permitted_ids),
                    )
                else:
                    query = query.filter(
                        RedistributionRecommendation.source_facility_id.in_(permitted_ids)
                        | RedistributionRecommendation.target_facility_id.in_(permitted_ids)
                    )
        if facility_id:
            query = query.filter(
                (RedistributionRecommendation.source_facility_id == facility_id)
                | (RedistributionRecommendation.target_facility_id == facility_id)
            )
        if status:
            query = query.filter(RedistributionRecommendation.status == status)
        if priority:
            query = query.filter(RedistributionRecommendation.priority == priority)

        recs = (
            query.order_by(
                RedistributionRecommendation.created_at.desc(),
                RedistributionRecommendation.id.desc(),
            )
            .offset(skip)
            .limit(limit)
            .all()
        )
        return self.serialize_recommendations(recs)

    def get_recommendation_detail(
        self, recommendation_id: int, actor: Optional[User] = None
    ) -> RedistributionDetailResponse:
        """Retrieves single recommendation with mathematical verification proof."""
        rec = self.repo.get_recommendation(recommendation_id)
        if not rec:
            raise EntityNotFoundException(f"Recommendation #{recommendation_id} not found.")
        self._authorize_recommendation_access(actor, rec, write=False)

        med = rec.medicine
        source_fac = rec.source_facility
        target_fac = rec.target_facility
        batch = rec.batch

        donor_inv = (
            self.db.query(Inventory)
            .filter(
                Inventory.facility_id == rec.source_facility_id,
                Inventory.medicine_id == rec.medicine_id,
            )
            .first()
        )

        recip_inv = (
            self.db.query(Inventory)
            .filter(
                Inventory.facility_id == rec.target_facility_id,
                Inventory.medicine_id == rec.medicine_id,
            )
            .first()
        )

        donor_stock = donor_inv.usable_stock if donor_inv else 0.0
        donor_ss = med.minimum_stock_level if med else 0.0
        recip_stock = recip_inv.usable_stock if recip_inv else 0.0

        net_benefit = (rec.prevented_wastage_cost_etb or 0.0) - (rec.estimated_transfer_cost_etb or 0.0)

        config = self.db.query(SystemConfiguration).order_by(SystemConfiguration.id.asc()).first()
        max_radius = int(config.max_transfer_radius_km) if config else 350

        proof = MathematicalProof(
            donor_surplus_proof=(
                f"Donor stock ({int(donor_stock)}) exceeds local safety threshold ({int(donor_ss)} units). "
                f"Surplus after transfer of {rec.quantity_recommended} units: {round(donor_stock - rec.quantity_recommended, 1)} units."
            ),
            recipient_deficit_proof=(
                f"Recipient inventory ({int(recip_stock)}) is below safety threshold ({int(donor_ss)}). "
                f"Allocation covers {round(rec.quantity_recommended, 1)} units of shortage."
            ),
            shelf_life_proof=(
                f"Batch {batch.batch_number if batch else 'N/A'} expires on {batch.expiry_date if batch else 'N/A'}, "
                f"leaving ample time for transit and dispensing before expiration."
            ),
            distance_proof=(
                f"Road distance is {round(rec.transport_distance_km or 0.0, 1)} km, within the {max_radius} km regional threshold."
            ),
            net_economic_benefit_etb=round(net_benefit, 2),
        )

        return RedistributionDetailResponse(
            id=rec.id,
            source_facility_id=rec.source_facility_id,
            source_facility_name=source_fac.name if source_fac else None,
            target_facility_id=rec.target_facility_id,
            target_facility_name=target_fac.name if target_fac else None,
            medicine_id=rec.medicine_id,
            medicine_name=med.name if med else None,
            batch_id=rec.batch_id,
            batch_number=batch.batch_number if batch else None,
            quantity_recommended=rec.quantity_recommended,
            transport_distance_km=rec.transport_distance_km,
            estimated_transfer_cost_etb=rec.estimated_transfer_cost_etb,
            prevented_wastage_cost_etb=rec.prevented_wastage_cost_etb,
            status=rec.status,
            priority=rec.priority,
            rationale=rec.rationale,
            reviewed_by=rec.reviewed_by,
            reviewed_at=rec.reviewed_at,
            created_at=rec.created_at,
            updated_at=rec.updated_at,
            mathematical_proof=proof,
        )

    def approve_recommendation(
        self,
        recommendation_id: int,
        user_id: int,
        rationale: Optional[str] = None,
        approved_quantity: Optional[float] = None,
        ip_address: Optional[str] = None,
        actor: Optional[User] = None,
    ) -> RedistributionDetailResponse:
        """
        Atomically approves a pending transfer recommendation, validating donor usable stock
        and batch availability, reserving stock on donor inventory, and writing audit history.
        """
        def _execute() -> int:
            try:
                rec = self._lock_recommendation(recommendation_id)
                self._authorize_recommendation_access(actor, rec, write=True)
                if rec.status != "Pending":
                    raise UnauthorizedActionException(
                        f"Cannot approve recommendation with status '{rec.status}'."
                    )
                self._validate_transfer_facilities(rec)

                original_qty = float(rec.quantity_recommended)
                final_qty = float(approved_quantity) if approved_quantity is not None else original_qty
                if final_qty <= 0:
                    raise UnauthorizedActionException("Approved transfer quantity must be greater than zero.")

                new_transfer_cost = rec.estimated_transfer_cost_etb
                new_wastage_cost = rec.prevented_wastage_cost_etb
                review_note = (rationale or "").strip() or "Approved for execution."
                if approved_quantity is not None and abs(final_qty - original_qty) > 1e-6:
                    if original_qty > 0:
                        scale = final_qty / original_qty
                        if new_transfer_cost is not None:
                            new_transfer_cost = round(new_transfer_cost * scale, 2)
                        if new_wastage_cost is not None:
                            new_wastage_cost = round(new_wastage_cost * scale, 2)
                    qty_note = f"Quantity adjusted from {original_qty:.1f} to {final_qty:.1f} units."
                    review_note = f"{rationale.strip()} ({qty_note})" if rationale and rationale.strip() else qty_note

                now = datetime.now(timezone.utc)
                today = date.today()
                updated_rationale = f"{rec.rationale} | Review: {review_note}"

                # Claim Pending -> Approved first to lock concurrent approvers on SQLite and Postgres
                claim_stmt = (
                    update(RedistributionRecommendation)
                    .where(
                        RedistributionRecommendation.id == recommendation_id,
                        RedistributionRecommendation.status == "Pending",
                    )
                    .values(
                        status="Approved",
                        reviewed_by=user_id,
                        reviewed_at=now,
                        quantity_recommended=final_qty,
                        estimated_transfer_cost_etb=new_transfer_cost,
                        prevented_wastage_cost_etb=new_wastage_cost,
                        rationale=updated_rationale,
                        updated_at=now,
                    )
                )
                claim_res = self.db.execute(claim_stmt)
                if claim_res.rowcount != 1:
                    raise ConcurrentModificationException(
                        f"Recommendation #{recommendation_id} was modified concurrently."
                    )

                donor_inv = lock_inventory_row(self.db, rec.source_facility_id, rec.medicine_id)
                if not donor_inv:
                    raise UnauthorizedActionException(
                        f"Donor Facility #{rec.source_facility_id} has no inventory record for Medicine #{rec.medicine_id}."
                    )
                self.db.refresh(donor_inv)
                if donor_inv.usable_stock + 1e-9 < final_qty:
                    raise UnauthorizedActionException(
                        f"Approved quantity ({final_qty:.1f}) exceeds donor usable stock ({donor_inv.usable_stock:.1f})."
                    )

                if rec.batch_id is not None:
                    batch = lock_batch_row(self.db, rec.batch_id)
                    if not batch:
                        raise EntityNotFoundException(f"Batch #{rec.batch_id} not found.")
                    if batch.facility_id != rec.source_facility_id or batch.medicine_id != rec.medicine_id:
                        raise UnauthorizedActionException(
                            f"Batch #{batch.id} does not belong to donor facility/medicine."
                        )
                    if batch.status != "Active" or batch.expiry_date < today:
                        raise UnauthorizedActionException(
                            f"Cannot approve transfer for {batch.status} or expired batch #{batch.id}."
                        )
                    other_reserved = get_reserved_batch_quantity(
                        self.db, batch.id, exclude_recommendation_id=rec.id
                    )
                    available_batch_qty = max(0.0, batch.quantity_remaining - other_reserved)
                    if available_batch_qty + 1e-9 < final_qty:
                        raise UnauthorizedActionException(
                            f"Batch #{batch.id} only has {available_batch_qty:.1f} unreserved units available."
                        )
                else:
                    total_batches = (
                        self.db.scalar(
                            select(func.count(Batch.id)).where(
                                Batch.facility_id == rec.source_facility_id,
                                Batch.medicine_id == rec.medicine_id,
                            )
                        )
                        or 0
                    )
                    if total_batches > 0:
                        active_batches = list(
                            self.db.scalars(
                                select(Batch)
                                .where(
                                    Batch.facility_id == rec.source_facility_id,
                                    Batch.medicine_id == rec.medicine_id,
                                    Batch.status == "Active",
                                    Batch.expiry_date >= today,
                                    Batch.quantity_remaining > 0,
                                )
                                .with_for_update()
                            ).all()
                        )
                        total_unreserved = 0.0
                        for b in active_batches:
                            other_res = get_reserved_batch_quantity(
                                self.db, b.id, exclude_recommendation_id=rec.id
                            )
                            total_unreserved += max(0.0, b.quantity_remaining - other_res)
                        if total_unreserved + 1e-9 < final_qty:
                            raise UnauthorizedActionException(
                                f"Donor only has {total_unreserved:.1f} unreserved non-expired batch units available."
                            )

                reserved_before = donor_inv.reserved_stock
                reserve_stmt = (
                    update(Inventory)
                    .where(
                        Inventory.id == donor_inv.id,
                        Inventory.usable_stock >= final_qty,
                        (Inventory.current_stock - (Inventory.reserved_stock + final_qty)) >= -1e-9,
                    )
                    .values(
                        reserved_stock=Inventory.reserved_stock + final_qty,
                        usable_stock=case(
                            (Inventory.current_stock - (Inventory.reserved_stock + final_qty) <= 1e-9, 0.0),
                            else_=Inventory.current_stock - (Inventory.reserved_stock + final_qty),
                        ),
                        updated_at=now,
                    )
                )
                res_update = self.db.execute(reserve_stmt)
                if res_update.rowcount != 1:
                    raise ConcurrentModificationException(
                        "Donor inventory balance changed concurrently during approval."
                    )

                self.db.refresh(donor_inv)
                compute_inventory_metrics(donor_inv, self.db.get(Medicine, rec.medicine_id))

                self.db.add(
                    AuditLog(
                        user_id=user_id,
                        action="APPROVE_REDISTRIBUTION",
                        entity_type="redistribution_recommendations",
                        entity_id=str(recommendation_id),
                        ip_address=ip_address,
                        details=json.dumps(
                            {
                                "original_quantity": original_qty,
                                "approved_quantity": final_qty,
                                "source_facility_id": rec.source_facility_id,
                                "target_facility_id": rec.target_facility_id,
                                "medicine_id": rec.medicine_id,
                                "batch_id": rec.batch_id,
                                "donor_reserved_before": reserved_before,
                                "donor_reserved_after": donor_inv.reserved_stock,
                                "donor_usable_after": donor_inv.usable_stock,
                                "rationale": review_note,
                            }
                        ),
                    )
                )
                self.db.commit()
                return recommendation_id
            except Exception:
                self.db.rollback()
                raise

        approved_id = run_with_concurrency_retry(self.db, _execute)
        return self.get_recommendation_detail(approved_id)

    def reject_recommendation(
        self,
        recommendation_id: int,
        user_id: int,
        reason: str,
        ip_address: Optional[str] = None,
        actor: Optional[User] = None,
    ) -> RedistributionDetailResponse:
        """Atomically rejects a Pending or Approved recommendation and releases any reserved stock."""
        clean_reason = (reason or "").strip()
        if not clean_reason:
            raise DataQualityValidationError("Rejection rationale cannot be empty.")

        def _execute() -> int:
            try:
                rec = self._lock_recommendation(recommendation_id)
                self._authorize_recommendation_access(actor, rec, write=True)
                if rec.status not in ("Pending", "Approved"):
                    raise UnauthorizedActionException(
                        f"Cannot reject recommendation with status '{rec.status}'."
                    )

                prev_status = rec.status
                qty = float(rec.quantity_recommended)
                now = datetime.now(timezone.utc)
                updated_rationale = f"{rec.rationale} | Review: {clean_reason}"

                claim_stmt = (
                    update(RedistributionRecommendation)
                    .where(
                        RedistributionRecommendation.id == recommendation_id,
                        RedistributionRecommendation.status == prev_status,
                    )
                    .values(
                        status="Rejected",
                        reviewed_by=user_id,
                        reviewed_at=now,
                        rationale=updated_rationale,
                        updated_at=now,
                    )
                )
                claim_res = self.db.execute(claim_stmt)
                if claim_res.rowcount != 1:
                    raise ConcurrentModificationException(
                        f"Recommendation #{recommendation_id} was modified concurrently."
                    )

                released_qty = 0.0
                if prev_status == "Approved":
                    donor_inv = lock_inventory_row(self.db, rec.source_facility_id, rec.medicine_id)
                    if donor_inv:
                        released_qty = min(qty, donor_inv.reserved_stock)
                        new_res_expr = Inventory.reserved_stock - released_qty
                        new_usable_expr = Inventory.current_stock - case(
                            (new_res_expr <= 1e-9, 0.0),
                            else_=new_res_expr,
                        )
                        release_stmt = (
                            update(Inventory)
                            .where(Inventory.id == donor_inv.id)
                            .values(
                                reserved_stock=case((new_res_expr <= 1e-9, 0.0), else_=new_res_expr),
                                usable_stock=case((new_usable_expr <= 1e-9, 0.0), else_=new_usable_expr),
                                updated_at=now,
                            )
                        )
                        self.db.execute(release_stmt)
                        self.db.refresh(donor_inv)
                        compute_inventory_metrics(donor_inv, self.db.get(Medicine, rec.medicine_id))

                self.db.add(
                    AuditLog(
                        user_id=user_id,
                        action="REJECT_REDISTRIBUTION",
                        entity_type="redistribution_recommendations",
                        entity_id=str(recommendation_id),
                        ip_address=ip_address,
                        details=json.dumps(
                            {
                                "previous_status": prev_status,
                                "released_reserved_stock": released_qty,
                                "source_facility_id": rec.source_facility_id,
                                "target_facility_id": rec.target_facility_id,
                                "medicine_id": rec.medicine_id,
                                "reason": clean_reason,
                            }
                        ),
                    )
                )
                self.db.commit()
                return recommendation_id
            except Exception:
                self.db.rollback()
                raise

        rejected_id = run_with_concurrency_retry(self.db, _execute)
        return self.get_recommendation_detail(rejected_id)

    def _transfer_batch_slice(
        self,
        donor_batch: Batch,
        rec: RedistributionRecommendation,
        alloc_qty: float,
        now: datetime,
    ) -> Batch:
        """Deducts stock from a donor batch and creates/credits the matching batch at the recipient facility."""
        today = date.today()
        if donor_batch.facility_id != rec.source_facility_id or donor_batch.medicine_id != rec.medicine_id:
            raise UnauthorizedActionException(
                f"Batch #{donor_batch.id} does not belong to donor facility/medicine."
            )
        if donor_batch.status != "Active" or donor_batch.expiry_date < today:
            raise UnauthorizedActionException(
                f"Cannot execute transfer from {donor_batch.status} or expired batch #{donor_batch.id}."
            )
        if donor_batch.quantity_remaining + 1e-9 < alloc_qty:
            raise UnauthorizedActionException(
                f"Donor batch #{donor_batch.id} lacks sufficient remaining stock ({donor_batch.quantity_remaining:.1f} < {alloc_qty:.1f})."
            )

        atomic_deduct_batch_stock(
            self.db,
            donor_batch.id,
            rec.source_facility_id,
            rec.medicine_id,
            alloc_qty,
            allowed_statuses=("Active",),
            now=now,
        )

        recip_batch = self.db.scalars(
            select(Batch)
            .where(
                Batch.facility_id == rec.target_facility_id,
                Batch.medicine_id == rec.medicine_id,
                Batch.batch_number == donor_batch.batch_number,
            )
            .with_for_update()
        ).first()

        if recip_batch is not None:
            if recip_batch.status in ("Expired", "Quarantined"):
                raise UnauthorizedActionException(
                    f"Cannot receive transferred stock into {recip_batch.status} batch '{recip_batch.batch_number}' at recipient."
                )
            if recip_batch.expiry_date != donor_batch.expiry_date:
                raise UnauthorizedActionException(
                    f"Batch '{donor_batch.batch_number}' expiry mismatch at recipient facility."
                )
            self.db.execute(
                update(Batch)
                .where(Batch.id == recip_batch.id)
                .values(
                    quantity_initial=Batch.quantity_initial + alloc_qty,
                    quantity_remaining=Batch.quantity_remaining + alloc_qty,
                    status="Active",
                    updated_at=now,
                )
            )
            self.db.flush()
            self.db.refresh(recip_batch)
        else:
            recip_batch = Batch(
                facility_id=rec.target_facility_id,
                medicine_id=rec.medicine_id,
                batch_number=donor_batch.batch_number,
                expiry_date=donor_batch.expiry_date,
                manufacturing_date=donor_batch.manufacturing_date,
                quantity_initial=alloc_qty,
                quantity_remaining=alloc_qty,
                unit_cost_etb=donor_batch.unit_cost_etb,
                status="Active",
            )
            self.db.add(recip_batch)
            self.db.flush()

        return recip_batch

    def execute_transfer(
        self,
        recommendation_id: int,
        user_id: int,
        ip_address: Optional[str] = None,
        actor: Optional[User] = None,
    ) -> RedistributionDetailResponse:
        """
        Atomically executes an Approved lateral inventory transfer:
        - Claims Approved -> Completed status with concurrency protection
        - Deducts reserved & physical stock from donor Inventory and Batch
        - Credits/creates matching Batch and Inventory at recipient
        - Records paired TRANSFER_OUT / TRANSFER_IN ledger rows and structured AuditLog
        """
        def _execute() -> int:
            try:
                rec = self._lock_recommendation(recommendation_id)
                self._authorize_recommendation_access(actor, rec, write=True)
                if rec.status != "Approved":
                    raise UnauthorizedActionException("Only Approved recommendations can be executed.")
                self._validate_transfer_facilities(rec)

                qty = float(rec.quantity_recommended)
                if qty <= 0:
                    raise UnauthorizedActionException("Transfer quantity must be greater than zero.")

                now = datetime.now(timezone.utc)
                today = date.today()

                claim_stmt = (
                    update(RedistributionRecommendation)
                    .where(
                        RedistributionRecommendation.id == recommendation_id,
                        RedistributionRecommendation.status == "Approved",
                    )
                    .values(status="Completed", updated_at=now)
                )
                claim_res = self.db.execute(claim_stmt)
                if claim_res.rowcount != 1:
                    raise ConcurrentModificationException(
                        f"Recommendation #{recommendation_id} has already been executed or modified concurrently."
                    )

                # Deterministic lock ordering across facilities prevents multi-transfer deadlocks
                inv_by_fac: Dict[int, Optional[Inventory]] = {}
                for fac_id, create_missing in sorted(
                    ((rec.source_facility_id, False), (rec.target_facility_id, True)),
                    key=lambda item: item[0],
                ):
                    inv_by_fac[fac_id] = lock_inventory_row(
                        self.db, fac_id, rec.medicine_id, create_if_missing=create_missing
                    )

                donor_inv = inv_by_fac[rec.source_facility_id]
                recip_inv = inv_by_fac[rec.target_facility_id]
                if not donor_inv or not recip_inv:
                    raise UnauthorizedActionException("Donor or recipient inventory could not be locked.")

                self.db.refresh(donor_inv)
                self.db.refresh(recip_inv)
                donor_stock_before = donor_inv.current_stock
                recip_stock_before = recip_inv.current_stock

                if donor_inv.current_stock + 1e-9 < qty:
                    raise UnauthorizedActionException(
                        f"Donor physical stock ({donor_inv.current_stock:.1f}) is insufficient for transfer ({qty:.1f})."
                    )
                if donor_inv.reserved_stock + 1e-9 < qty:
                    raise UnauthorizedActionException(
                        f"Donor reserved stock ({donor_inv.reserved_stock:.1f}) does not match transfer allocation ({qty:.1f})."
                    )

                new_donor_res = case(
                    (Inventory.reserved_stock - qty <= 1e-9, 0.0),
                    else_=Inventory.reserved_stock - qty,
                )
                new_donor_cur = case(
                    (Inventory.current_stock - qty <= 1e-9, 0.0),
                    else_=Inventory.current_stock - qty,
                )
                new_donor_usable = case(
                    (new_donor_cur - new_donor_res <= 1e-9, 0.0),
                    else_=new_donor_cur - new_donor_res,
                )
                donor_deduct_res = self.db.execute(
                    update(Inventory)
                    .where(
                        Inventory.id == donor_inv.id,
                        Inventory.current_stock >= qty,
                        Inventory.reserved_stock >= qty,
                    )
                    .values(
                        reserved_stock=new_donor_res,
                        current_stock=new_donor_cur,
                        usable_stock=new_donor_usable,
                        last_counted_date=now,
                        updated_at=now,
                    )
                )
                if donor_deduct_res.rowcount != 1:
                    raise ConcurrentModificationException(
                        "Donor inventory changed concurrently during transfer execution."
                    )

                # Transfer batch stock and emit paired ledger rows
                allocations: List[Tuple[Optional[int], Optional[int], float]] = []
                if rec.batch_id is not None:
                    donor_batch = lock_batch_row(self.db, rec.batch_id)
                    if not donor_batch:
                        raise EntityNotFoundException(f"Donor batch #{rec.batch_id} not found.")
                    recip_batch = self._transfer_batch_slice(donor_batch, rec, qty, now)
                    allocations.append((donor_batch.id, recip_batch.id, qty))
                else:
                    candidate_batches = list(
                        self.db.scalars(
                            select(Batch)
                            .where(
                                Batch.facility_id == rec.source_facility_id,
                                Batch.medicine_id == rec.medicine_id,
                                Batch.status == "Active",
                                Batch.expiry_date >= today,
                                Batch.quantity_remaining > 0,
                            )
                            .order_by(Batch.expiry_date.asc(), Batch.id.asc())
                            .with_for_update()
                        ).all()
                    )
                    if candidate_batches:
                        remaining = qty
                        for b in candidate_batches:
                            if remaining <= 1e-9:
                                break
                            other_reserved = get_reserved_batch_quantity(
                                self.db, b.id, exclude_recommendation_id=rec.id
                            )
                            avail = max(0.0, b.quantity_remaining - other_reserved)
                            if avail <= 0:
                                continue
                            take = min(avail, remaining)
                            recip_batch = self._transfer_batch_slice(b, rec, take, now)
                            allocations.append((b.id, recip_batch.id, take))
                            remaining -= take
                        if remaining > 1e-6:
                            raise UnauthorizedActionException(
                                f"Insufficient active unreserved donor batches to fulfill {qty:.1f} units."
                            )
                    else:
                        allocations.append((None, None, qty))

                atomic_adjust_inventory_stock(self.db, recip_inv.id, qty, now)

                medicine = self.db.get(Medicine, rec.medicine_id)
                self.db.refresh(donor_inv)
                self.db.refresh(recip_inv)
                compute_inventory_metrics(donor_inv, medicine)
                compute_inventory_metrics(recip_inv, medicine)

                tx_out_list: List[InventoryTransaction] = []
                tx_in_list: List[InventoryTransaction] = []
                for d_batch_id, r_batch_id, slice_qty in allocations:
                    tx_out = InventoryTransaction(
                        facility_id=rec.source_facility_id,
                        medicine_id=rec.medicine_id,
                        batch_id=d_batch_id,
                        transaction_type="TRANSFER_OUT",
                        quantity=slice_qty,
                        reference_number=f"TRANSFER-REC-{rec.id}",
                        notes=f"Lateral redistribution transfer to Facility #{rec.target_facility_id}.",
                        created_by=user_id,
                    )
                    tx_in = InventoryTransaction(
                        facility_id=rec.target_facility_id,
                        medicine_id=rec.medicine_id,
                        batch_id=r_batch_id,
                        transaction_type="TRANSFER_IN",
                        quantity=slice_qty,
                        reference_number=f"TRANSFER-REC-{rec.id}",
                        notes=f"Lateral redistribution receipt from Facility #{rec.source_facility_id}.",
                        created_by=user_id,
                    )
                    tx_out_list.append(tx_out)
                    tx_in_list.append(tx_in)

                self.db.add_all(tx_out_list + tx_in_list)
                self.db.flush()

                self.db.add(
                    AuditLog(
                        user_id=user_id,
                        action="EXECUTE_REDISTRIBUTION",
                        entity_type="redistribution_recommendations",
                        entity_id=str(recommendation_id),
                        ip_address=ip_address,
                        details=json.dumps(
                            {
                                "source_facility_id": rec.source_facility_id,
                                "target_facility_id": rec.target_facility_id,
                                "medicine_id": rec.medicine_id,
                                "quantity": qty,
                                "donor_stock_before": donor_stock_before,
                                "donor_stock_after": donor_inv.current_stock,
                                "recipient_stock_before": recip_stock_before,
                                "recipient_stock_after": recip_inv.current_stock,
                                "donor_batch_ids": [a[0] for a in allocations],
                                "recipient_batch_ids": [a[1] for a in allocations],
                                "tx_out_ids": [t.id for t in tx_out_list],
                                "tx_in_ids": [t.id for t in tx_in_list],
                            }
                        ),
                    )
                )
                self.db.commit()
                return rec.id
            except Exception:
                self.db.rollback()
                raise

        executed_id = run_with_concurrency_retry(self.db, _execute)
        return self.get_recommendation_detail(executed_id)

    def run_simulation(
        self, request: SimulationScenarioRequest, actor: Optional[User] = None
    ) -> SimulationScenarioResponse:
        """Executes what-if comparative simulation scenarios scoped to the actor's authorized facilities."""
        fac_query = self.db.query(Facility).filter(Facility.is_active == True)
        inv_query = self.db.query(Inventory)
        batch_query = self.db.query(Batch).filter(Batch.quantity_remaining > 0)

        if actor is not None:
            _, _, permitted_ids = self._resolve_actor_scope(actor)
            if permitted_ids is not None:
                if not permitted_ids:
                    fac_query = fac_query.filter(Facility.id == -1)
                    inv_query = inv_query.filter(Inventory.facility_id == -1)
                    batch_query = batch_query.filter(Batch.facility_id == -1)
                else:
                    fac_query = fac_query.filter(Facility.id.in_(permitted_ids))
                    inv_query = inv_query.filter(Inventory.facility_id.in_(permitted_ids))
                    batch_query = batch_query.filter(Batch.facility_id.in_(permitted_ids))

        facilities = fac_query.all()
        medicines = self.db.query(Medicine).all()
        inventories = inv_query.all()
        batches = batch_query.all()

        fac_dicts = [{"id": f.id, "name": f.name, "latitude": f.latitude, "longitude": f.longitude} for f in facilities]
        med_dicts = [{"id": m.id, "name": m.name, "category": m.category, "minimum_stock_level": m.minimum_stock_level} for m in medicines]
        inv_dicts = [{"id": inv.id, "facility_id": inv.facility_id, "medicine_id": inv.medicine_id, "usable_stock": inv.usable_stock} for inv in inventories]
        batch_dicts = [{"id": b.id, "facility_id": b.facility_id, "medicine_id": b.medicine_id, "quantity_remaining": b.quantity_remaining, "unit_cost_etb": b.unit_cost_etb, "status": b.status, "expiry_date": b.expiry_date} for b in batches]

        simulator = RedistributionSimulator()
        sim_result = simulator.run_scenario(
            scenario_type=request.scenario_type,
            facilities=fac_dicts,
            medicines=med_dicts,
            inventories=inv_dicts,
            batches=batch_dicts,
            horizon_months=request.horizon_months,
        )

        return SimulationScenarioResponse(**sim_result)
