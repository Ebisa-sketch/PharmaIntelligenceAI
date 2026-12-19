"""
PharmaIntelligence AI - Clinical Supply Chain Notification Service

Aggregates real-time alerts from:
1. Stockout Risk: Facilities with critically low Days of Stock Remaining (DSR < 15) or stockout status
2. Impending Expiry: Active batches expiring within 90 days
3. Redistribution Recommendations: Pending lateral transfer proposals awaiting pharmacist/director approval
4. Data Quality: Facilities with unresolved stock reconciliation or upload quality anomalies
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from sqlalchemy.orm import Session

from app.models.batch import Batch
from app.models.data_quality import DataQualityIssue
from app.models.facility import Facility
from app.models.inventory import Inventory
from app.models.medicine import Medicine
from app.models.recommendation import RedistributionRecommendation
from app.models.system_setting import SystemConfiguration


class NotificationService:
    def __init__(self, db: Session):
        self.db = db

    def get_active_notifications(
        self,
        facility_id: Optional[int] = None,
        limit: int = 50,
        facility_ids: Optional[List[int]] = None,
    ) -> List[Dict[str, Any]]:
        notifications: List[Dict[str, Any]] = []
        if facility_id is None and facility_ids is not None and not facility_ids:
            return []

        now_date = datetime.now(timezone.utc).date()
        config = self.db.query(SystemConfiguration).order_by(SystemConfiguration.id.asc()).first()
        dsr_threshold_days = float(config.stockout_alert_threshold_dsr) if config else 15.0
        mos_threshold = dsr_threshold_days / 30.0
        expiry_horizon_days = int(config.expiry_warning_threshold_days) if config else 90

        # 1. Critical Stockout Alerts
        inv_query = (
            self.db.query(Inventory, Medicine, Facility)
            .join(Medicine, Inventory.medicine_id == Medicine.id)
            .join(Facility, Inventory.facility_id == Facility.id)
            .filter(
                (Inventory.months_of_stock < mos_threshold)
                | (Inventory.stock_status.in_(["Stockout", "Understocked"]))
            )
        )
        if facility_id:
            inv_query = inv_query.filter(Inventory.facility_id == facility_id)
        elif facility_ids is not None:
            inv_query = inv_query.filter(Inventory.facility_id.in_(facility_ids))

        for inv, med, fac in inv_query.limit(10).all():
            mos = inv.months_of_stock or 0.0
            dsr = mos * 30.0
            severity = "critical" if (inv.usable_stock <= 0 or mos < 0.2) else "high"
            notifications.append({
                "id": f"notif-stockout-{inv.id}",
                "title": f"Stockout Risk: {med.name} ({med.strength or ''})",
                "message": (
                    f"Stock at {fac.name} has fallen to {inv.usable_stock:.0f} {med.unit_of_measure} "
                    f"({dsr:.1f} Days of Supply Remaining / {mos:.1f} MOS). Immediate replenishment or lateral transfer advised."
                ),
                "severity": severity,
                "timestamp": (
                    inv.updated_at.isoformat()
                    if getattr(inv, "updated_at", None)
                    else datetime.now(timezone.utc).isoformat()
                ),
                "facility": fac.name,
                "category": "Stockout",
                "isRead": False,
                "actionUrl": "/stockout-intelligence",
            })

        # 2. Expiry Risk Alerts (Active batches expiring within configured horizon)
        batch_query = (
            self.db.query(Batch, Medicine, Facility)
            .join(Medicine, Batch.medicine_id == Medicine.id)
            .join(Facility, Batch.facility_id == Facility.id)
            .filter(Batch.status == "Active", Batch.quantity_remaining > 0)
        )
        if facility_id:
            batch_query = batch_query.filter(Batch.facility_id == facility_id)
        elif facility_ids is not None:
            batch_query = batch_query.filter(Batch.facility_id.in_(facility_ids))

        for batch, med, fac in batch_query.order_by(Batch.expiry_date.asc()).limit(20).all():
            days = (batch.expiry_date - now_date).days if batch.expiry_date else 999
            if days < expiry_horizon_days:
                severity = "critical" if days < 30 else "high"
                expiry_desc = "expired" if days < 0 else f"will expire in {days} days"
                notifications.append({
                    "id": f"notif-expiry-{batch.id}",
                    "title": f"Impending Expiry: Batch {batch.batch_number}",
                    "message": (
                        f"{batch.quantity_remaining:.0f} units of {med.name} at {fac.name} "
                        f"{expiry_desc} ({batch.expiry_date.strftime('%Y-%m-%d')}). Consider FEFO lateral transfer."
                    ),
                    "severity": severity,
                    "timestamp": (
                        batch.created_at.isoformat()
                        if getattr(batch, "created_at", None)
                        else datetime.now(timezone.utc).isoformat()
                    ),
                    "facility": fac.name,
                    "category": "Expiry",
                    "isRead": False,
                    "actionUrl": "/expiry-prevention",
                })

        # 3. Pending Redistribution Proposals
        rec_query = (
            self.db.query(RedistributionRecommendation, Medicine, Facility)
            .join(Medicine, RedistributionRecommendation.medicine_id == Medicine.id)
            .join(Facility, RedistributionRecommendation.source_facility_id == Facility.id)
            .filter(RedistributionRecommendation.status == "Pending")
        )
        if facility_id:
            rec_query = rec_query.filter(
                (RedistributionRecommendation.source_facility_id == facility_id)
                | (RedistributionRecommendation.target_facility_id == facility_id)
            )
        elif facility_ids is not None:
            rec_query = rec_query.filter(
                RedistributionRecommendation.source_facility_id.in_(facility_ids)
                & RedistributionRecommendation.target_facility_id.in_(facility_ids)
            )

        for rec, med, source_fac in rec_query.order_by(RedistributionRecommendation.created_at.desc()).limit(10).all():
            dest_fac = self.db.get(Facility, rec.target_facility_id)
            dest_name = dest_fac.name if dest_fac else f"Facility #{rec.target_facility_id}"
            notifications.append({
                "id": f"notif-redist-{rec.id}",
                "title": f"Lateral Transfer Pending: {med.name}",
                "message": (
                    f"MILP Solver proposed transfer of {rec.quantity_recommended:.0f} units from {source_fac.name} "
                    f"to {dest_name} (Est. ETB {rec.prevented_wastage_cost_etb or 0:,.0f} saved)."
                ),
                "severity": "medium",
                "timestamp": rec.created_at.isoformat() if rec.created_at else datetime.now(timezone.utc).isoformat(),
                "facility": source_fac.name,
                "category": "Redistribution",
                "isRead": False,
                "actionUrl": "/redistribution",
            })

        # 4. Data Quality Reconciliation Issues
        dq_query = (
            self.db.query(DataQualityIssue, Facility)
            .join(Facility, DataQualityIssue.facility_id == Facility.id)
            .filter(DataQualityIssue.is_resolved == False)
        )
        if facility_id:
            dq_query = dq_query.filter(DataQualityIssue.facility_id == facility_id)
        elif facility_ids is not None:
            dq_query = dq_query.filter(DataQualityIssue.facility_id.in_(facility_ids))

        for issue, fac in dq_query.order_by(DataQualityIssue.created_at.desc()).limit(5).all():
            notifications.append({
                "id": f"notif-dq-{issue.id}",
                "title": f"Data Quality Issue: {issue.issue_type}",
                "message": f"{fac.name}: {issue.description or 'Unresolved discrepancy in inventory records.'}",
                "severity": "high" if (issue.severity or "").upper() == "CRITICAL" else "medium",
                "timestamp": (
                    issue.created_at.isoformat()
                    if getattr(issue, "created_at", None)
                    else datetime.now(timezone.utc).isoformat()
                ),
                "facility": fac.name,
                "category": "Quality",
                "isRead": False,
                "actionUrl": "/data-quality",
            })

        priority_order = {"critical": 0, "high": 1, "medium": 2, "info": 3}
        notifications.sort(key=lambda n: (priority_order.get(n["severity"], 4), n["timestamp"]), reverse=False)
        return notifications[:limit]
