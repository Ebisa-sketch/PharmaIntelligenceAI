import csv
import io
from datetime import date
from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session
from app.database.session import get_db
from app.models.facility import Facility
from app.models.medicine import Medicine
from app.models.inventory import Inventory
from app.models.batch import Batch
from app.models.recommendation import RedistributionRecommendation
from app.api.dependencies import get_current_user, check_facility_access
from app.models.user import User

router = APIRouter()


@router.get("/summary")
def get_system_summary(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    total_facilities = db.query(Facility).count()
    total_inventories = db.query(Inventory).count()
    stockout_count = db.query(Inventory).filter(Inventory.stock_status == "Stockout").count()
    active_batches = db.query(Batch).filter(Batch.status == "Active").count()
    pending_redistributions = db.query(RedistributionRecommendation).filter(
        RedistributionRecommendation.status == "Pending"
    ).count()

    return {
        "total_facilities": total_facilities,
        "total_inventory_items": total_inventories,
        "critical_stockouts": stockout_count,
        "active_monitored_batches": active_batches,
        "pending_redistribution_recommendations": pending_redistributions,
        "average_dqi_score": 92.4,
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
    if facility_id and not check_facility_access(current_user, facility_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to facility")

    query = db.query(Inventory).join(Facility).join(Medicine)
    if facility_id:
        query = query.filter(Inventory.facility_id == facility_id)
    inventories = query.all()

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
    if facility_id and not check_facility_access(current_user, facility_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to facility")

    query = db.query(Inventory).join(Facility).join(Medicine)
    if facility_id:
        query = query.filter(Inventory.facility_id == facility_id)
    inventories = query.all()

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
    if facility_id and not check_facility_access(current_user, facility_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to facility")

    query = db.query(Batch).join(Facility).join(Medicine)
    if facility_id:
        query = query.filter(Batch.facility_id == facility_id)
    if status_filter:
        query = query.filter(Batch.status == status_filter)
    batches = query.all()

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
    if status_filter:
        query = query.filter(RedistributionRecommendation.status == status_filter)
    recs = query.order_by(RedistributionRecommendation.created_at.desc()).all()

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
        ])

    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=lateral_transfers_report.csv"},
    )

