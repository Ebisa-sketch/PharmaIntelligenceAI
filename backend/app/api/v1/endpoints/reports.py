import csv
import io
from datetime import date, datetime, timezone
from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session
from app.database.session import get_db
from app.models.facility import Facility
from app.models.medicine import Medicine
from app.models.inventory import Inventory
from app.models.batch import Batch
from app.models.recommendation import RedistributionRecommendation
from app.api.dependencies import (
    check_facility_access,
    get_client_ip,
    get_current_user,
    get_user_region,
    has_global_access,
    is_regional_manager,
    resolve_scoped_facility_ids,
)
from app.models.user import User
from app.core.security import sanitize_csv_cell
from app.services.data_quality_service import DataQualityService
from app.services.audit_service import AuditService
from app.services.pdf_export import build_executive_pdf

router = APIRouter()


@router.get("/summary")
def get_system_summary(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    scoped_ids = resolve_scoped_facility_ids(current_user, None, db=db)

    fac_query = db.query(Facility)
    inv_query = db.query(Inventory)
    batch_query = db.query(Batch).filter(Batch.status == "Active")
    rec_query = db.query(RedistributionRecommendation).filter(
        RedistributionRecommendation.status == "Pending"
    )

    if scoped_ids is not None:
        if not scoped_ids:
            return {
                "total_facilities": 0,
                "total_inventory_items": 0,
                "critical_stockouts": 0,
                "active_monitored_batches": 0,
                "pending_redistribution_recommendations": 0,
                "average_dqi_score": 100.0,
            }
        fac_query = fac_query.filter(Facility.id.in_(scoped_ids))
        inv_query = inv_query.filter(Inventory.facility_id.in_(scoped_ids))
        batch_query = batch_query.filter(Batch.facility_id.in_(scoped_ids))
        if is_regional_manager(current_user):
            rec_query = rec_query.filter(
                RedistributionRecommendation.source_facility_id.in_(scoped_ids),
                RedistributionRecommendation.target_facility_id.in_(scoped_ids),
            )
        else:
            rec_query = rec_query.filter(
                RedistributionRecommendation.source_facility_id.in_(scoped_ids)
                | RedistributionRecommendation.target_facility_id.in_(scoped_ids)
            )

    facilities = fac_query.all()
    total_facilities = len(facilities)
    total_inventories = inv_query.count()
    stockout_count = inv_query.filter(Inventory.stock_status == "Stockout").count()
    active_batches = batch_query.count()
    pending_redistributions = rec_query.count()

    dq_service = DataQualityService(db)
    dqi_scores = [
        dq_service.assess_facility_data_quality(fac.id, persist_issues=False)["dqi_score"]
        for fac in facilities
    ]
    average_dqi = round(sum(dqi_scores) / len(dqi_scores), 1) if dqi_scores else 100.0

    return {
        "total_facilities": total_facilities,
        "total_inventory_items": total_inventories,
        "critical_stockouts": stockout_count,
        "active_monitored_batches": active_batches,
        "pending_redistribution_recommendations": pending_redistributions,
        "average_dqi_score": average_dqi,
    }


@router.get("/facility/{facility_id}")
def get_facility_report(
    facility_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    if not check_facility_access(current_user, facility_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    facility = db.get(Facility, facility_id)
    if not facility:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Facility not found")

    inventories = db.query(Inventory).filter(Inventory.facility_id == facility_id).all()
    batches = db.query(Batch).filter(Batch.facility_id == facility_id).all()

    stockouts = [inv for inv in inventories if inv.stock_status == "Stockout"]
    understocked = [inv for inv in inventories if inv.stock_status == "Understocked"]

    return {
        "facility_id": facility.id,
        "facility_name": facility.name,
        "region": facility.region,
        "total_tracked_medicines": len(inventories),
        "stockout_count": len(stockouts),
        "understocked_count": len(understocked),
        "total_active_batches": len([b for b in batches if b.status == "Active"]),
    }


@router.get("/export/inventory")
def export_inventory_csv(
    facility_id: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    scoped_ids = resolve_scoped_facility_ids(current_user, facility_id, db=db)

    query = db.query(Inventory).join(Facility).join(Medicine)
    if scoped_ids is not None:
        query = query.filter(Inventory.facility_id.in_(scoped_ids)) if scoped_ids else query.filter(Inventory.facility_id == -1)
    inventories = query.all()
    AuditService.log_action(
        db,
        action="EXPORT_REPORT_CSV",
        entity_type="InventoryReport",
        user_id=current_user.id,
        details={"report": "inventory", "facility_id": facility_id, "rows": len(inventories)},
    )

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Facility Code",
        "Facility Name",
        "Region",
        "Medicine Code",
        "Medicine Name",
        "Category",
        "Current Stock",
        "Reserved Stock",
        "Usable Stock",
        "Months of Stock",
        "DSR (Days)",
        "Stock Status",
        "Average Monthly Consumption",
    ])

    for inv in inventories:
        dsr = round(inv.months_of_stock * 30.0, 1) if inv.months_of_stock else 0.0
        writer.writerow([
            sanitize_csv_cell(col)
            for col in (
                inv.facility.code if inv.facility else "",
                inv.facility.name if inv.facility else "",
                inv.facility.region if inv.facility else "",
                inv.medicine.code if inv.medicine else "",
                inv.medicine.name if inv.medicine else "",
                inv.medicine.category if inv.medicine else "",
                inv.current_stock,
                inv.reserved_stock,
                inv.usable_stock,
                inv.months_of_stock,
                dsr,
                inv.stock_status,
                inv.average_monthly_consumption,
            )
        ])

    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=inventory_report.csv"},
    )


@router.get("/export/stockouts")
def export_stockouts_csv(
    facility_id: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    scoped_ids = resolve_scoped_facility_ids(current_user, facility_id, db=db)

    query = db.query(Inventory).join(Facility).join(Medicine)
    if scoped_ids is not None:
        query = query.filter(Inventory.facility_id.in_(scoped_ids)) if scoped_ids else query.filter(Inventory.facility_id == -1)
    inventories = query.all()
    AuditService.log_action(
        db,
        action="EXPORT_REPORT_CSV",
        entity_type="StockoutReport",
        user_id=current_user.id,
        details={"report": "stockouts", "facility_id": facility_id, "rows": len(inventories)},
    )

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Facility Code",
        "Facility Name",
        "Region",
        "Medicine Code",
        "Medicine Name",
        "Category",
        "Vital Classification",
        "Usable Stock",
        "Safety Stock",
        "Lead Time (Days)",
        "DSR (Days)",
        "Months of Stock",
        "Stock Status",
        "Risk Priority",
    ])

    for inv in inventories:
        dsr = round(inv.months_of_stock * 30.0, 1) if inv.months_of_stock else 0.0
        priority = "High" if inv.stock_status in ["Stockout", "Understocked"] else "Normal"
        writer.writerow([
            sanitize_csv_cell(col)
            for col in (
                inv.facility.code if inv.facility else "",
                inv.facility.name if inv.facility else "",
                inv.facility.region if inv.facility else "",
                inv.medicine.code if inv.medicine else "",
                inv.medicine.name if inv.medicine else "",
                inv.medicine.category if inv.medicine else "",
                inv.medicine.vital_classification if inv.medicine else "",
                inv.usable_stock,
                inv.medicine.minimum_stock_level if inv.medicine else 0.0,
                inv.medicine.lead_time_days if inv.medicine else 30,
                dsr,
                inv.months_of_stock,
                inv.stock_status,
                priority,
            )
        ])

    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=stockout_risk_report.csv"},
    )


@router.get("/export/expiries")
def export_expiries_csv(
    facility_id: Optional[int] = None,
    status_filter: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    scoped_ids = resolve_scoped_facility_ids(current_user, facility_id, db=db)

    query = db.query(Batch).join(Facility).join(Medicine)
    if scoped_ids is not None:
        query = query.filter(Batch.facility_id.in_(scoped_ids)) if scoped_ids else query.filter(Batch.facility_id == -1)
    if status_filter:
        query = query.filter(Batch.status == status_filter)
    batches = query.all()
    AuditService.log_action(
        db,
        action="EXPORT_REPORT_CSV",
        entity_type="ExpiryReport",
        user_id=current_user.id,
        details={"report": "expiries", "facility_id": facility_id, "rows": len(batches)},
    )

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Facility Code",
        "Facility Name",
        "Medicine Code",
        "Medicine Name",
        "Batch Number",
        "Expiry Date",
        "Days Remaining",
        "Quantity Initial",
        "Quantity Remaining",
        "Unit Cost (ETB)",
        "Total Value (ETB)",
        "Batch Status",
    ])

    today = date.today()
    for batch in batches:
        days_remaining = (batch.expiry_date - today).days if batch.expiry_date else 0
        total_value = round(batch.quantity_remaining * (batch.unit_cost_etb or 0.0), 2)
        writer.writerow([
            sanitize_csv_cell(col)
            for col in (
                batch.facility.code if batch.facility else "",
                batch.facility.name if batch.facility else "",
                batch.medicine.code if batch.medicine else "",
                batch.medicine.name if batch.medicine else "",
                batch.batch_number,
                batch.expiry_date.isoformat() if batch.expiry_date else "",
                days_remaining,
                batch.quantity_initial,
                batch.quantity_remaining,
                batch.unit_cost_etb,
                total_value,
                batch.status,
            )
        ])

    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=expiry_risk_report.csv"},
    )


@router.get("/export/transfers")
def export_transfers_csv(
    status_filter: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = db.query(RedistributionRecommendation).join(
        Medicine, RedistributionRecommendation.medicine_id == Medicine.id
    )
    scoped_ids = resolve_scoped_facility_ids(current_user, None, db=db)
    if not has_global_access(current_user):
        if not scoped_ids:
            query = query.filter(RedistributionRecommendation.id == -1)
        elif is_regional_manager(current_user):
            query = query.filter(
                RedistributionRecommendation.source_facility_id.in_(scoped_ids),
                RedistributionRecommendation.target_facility_id.in_(scoped_ids),
            )
        else:
            query = query.filter(
                RedistributionRecommendation.source_facility_id.in_(scoped_ids)
                | RedistributionRecommendation.target_facility_id.in_(scoped_ids)
            )
    if status_filter:
        query = query.filter(RedistributionRecommendation.status == status_filter)
    recs = query.order_by(RedistributionRecommendation.created_at.desc()).all()
    AuditService.log_action(
        db,
        action="EXPORT_REPORT_CSV",
        entity_type="TransferReport",
        user_id=current_user.id,
        details={"report": "transfers", "rows": len(recs)},
    )

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Recommendation ID",
        "Source Facility",
        "Target Facility",
        "Medicine Code",
        "Medicine Name",
        "Batch Number",
        "Quantity Recommended",
        "Transfer Cost (ETB)",
        "Prevented Wastage (ETB)",
        "Status",
        "Priority",
        "Created Date",
    ])

    for rec in recs:
        writer.writerow([
            sanitize_csv_cell(col)
            for col in (
                rec.id,
                rec.source_facility.name if rec.source_facility else rec.source_facility_id,
                rec.target_facility.name if rec.target_facility else rec.target_facility_id,
                rec.medicine.code if rec.medicine else "",
                rec.medicine.name if rec.medicine else "",
                rec.batch.batch_number if rec.batch else "",
                rec.quantity_recommended,
                rec.estimated_transfer_cost_etb or 0.0,
                rec.prevented_wastage_cost_etb or 0.0,
                rec.status,
                rec.priority,
                rec.created_at.isoformat() if rec.created_at else "",
            )
        ])

    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=lateral_transfers_report.csv"},
    )


@router.get("/export/pdf")
def export_executive_pdf(
    request: Request,
    facility_id: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Exports an executive pharmaceutical supply-chain PDF summary (FR-11.1, FR-11.2)."""
    scoped_ids = resolve_scoped_facility_ids(current_user, facility_id, db=db)

    fac_query = db.query(Facility)
    inv_query = db.query(Inventory)
    batch_query = db.query(Batch).filter(Batch.status == "Active")
    rec_query = db.query(RedistributionRecommendation).filter(
        RedistributionRecommendation.status == "Pending"
    )

    scope_label = "National Multi-Facility Network"
    if facility_id is not None:
        fac = db.get(Facility, facility_id)
        scope_label = f"{fac.name} ({fac.region})" if fac else f"Facility #{facility_id}"
    elif is_regional_manager(current_user):
        region = get_user_region(current_user, db=db)
        scope_label = f"{region} Regional Network" if region else "Regional Network"

    if scoped_ids is not None:
        if not scoped_ids:
            fac_query = fac_query.filter(Facility.id == -1)
            inv_query = inv_query.filter(Inventory.facility_id == -1)
            batch_query = batch_query.filter(Batch.facility_id == -1)
            rec_query = rec_query.filter(RedistributionRecommendation.id == -1)
        else:
            fac_query = fac_query.filter(Facility.id.in_(scoped_ids))
            inv_query = inv_query.filter(Inventory.facility_id.in_(scoped_ids))
            batch_query = batch_query.filter(Batch.facility_id.in_(scoped_ids))
            if is_regional_manager(current_user):
                rec_query = rec_query.filter(
                    RedistributionRecommendation.source_facility_id.in_(scoped_ids),
                    RedistributionRecommendation.target_facility_id.in_(scoped_ids),
                )
            else:
                rec_query = rec_query.filter(
                    RedistributionRecommendation.source_facility_id.in_(scoped_ids)
                    | RedistributionRecommendation.target_facility_id.in_(scoped_ids)
                )

    facilities = fac_query.all()
    inventories = inv_query.all()
    batches = batch_query.all()
    pending_recs = rec_query.all()

    stockouts = [i for i in inventories if i.stock_status == "Stockout"]
    understocked = [i for i in inventories if i.stock_status == "Understocked"]
    near_expiry = [
        b for b in batches
        if b.expiry_date and (b.expiry_date - date.today()).days <= 90 and b.quantity_remaining > 0
    ]

    dq_service = DataQualityService(db)
    dqi_scores = [
        dq_service.assess_facility_data_quality(f.id, persist_issues=False)["dqi_score"]
        for f in facilities
    ]
    avg_dqi = round(sum(dqi_scores) / len(dqi_scores), 1) if dqi_scores else 100.0
    generated_at = datetime.now(timezone.utc).isoformat()

    lines = [
        f"Scope: {scope_label}",
        f"Generated UTC: {generated_at}",
        f"Authorized User: {current_user.email}",
        "",
        "1. OBSERVED INVENTORY & DATA QUALITY METRICS",
        f"   - Monitored Facilities: {len(facilities)}",
        f"   - Total Tracked SKU-Facility Lines: {len(inventories)}",
        f"   - Active Monitored Batches: {len(batches)}",
        f"   - Average Data Quality Index (DQI): {avg_dqi}%",
        "",
        "2. ADVISORY RISK & REDISTRIBUTION INDICATORS (MODEL-ASSISTED)",
        f"   - Critical Stockout Lines: {len(stockouts)}",
        f"   - Understocked Watchlist Lines: {len(understocked)}",
        f"   - Batches Expiring <= 90 Days: {len(near_expiry)}",
        f"   - Pending Redistribution Proposals: {len(pending_recs)}",
        "",
        "3. GOVERNANCE & CONFIDENTIALITY NOTICE (FR-11.2)",
        "   Decision-support analytics distinguish observed bin-card records from",
        "   advisory ML estimates. All transfer proposals require pharmacist sign-off.",
        "   Handle according to regional MoH / EPSS facility data confidentiality rules.",
    ]

    pdf_bytes = build_executive_pdf(
        title="PharmaIntelligence AI - Executive Supply Dossier",
        lines=lines,
    )

    AuditService.log_action(
        db,
        action="EXPORT_REPORT_PDF",
        entity_type="ExecutiveReport",
        user_id=current_user.id,
        ip_address=get_client_ip(request),
        details={"facility_id": facility_id, "dqi": avg_dqi},
    )

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": "attachment; filename=executive_supply_dossier.pdf"},
    )

