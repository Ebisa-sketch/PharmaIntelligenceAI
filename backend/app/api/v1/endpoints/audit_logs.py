import csv
import io
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, Response
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.database.session import get_db
from app.models.audit_log import AuditLog
from app.api.dependencies import get_current_user, has_cross_facility_access
from app.core.security import sanitize_csv_cell
from app.models.user import User

router = APIRouter()


@router.get("/")
def list_audit_logs(
    action: Optional[str] = None,
    entity_type: Optional[str] = None,
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    stmt = select(AuditLog)
    if not has_cross_facility_access(current_user):
        stmt = stmt.where(AuditLog.user_id == current_user.id)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    stmt = stmt.order_by(AuditLog.timestamp.desc()).offset(skip).limit(limit)
    logs = db.scalars(stmt).all()

    return [
        {
            "id": log.id,
            "user_id": log.user_id,
            "action": log.action,
            "entity_type": log.entity_type,
            "entity_id": log.entity_id,
            "details": log.details,
            "ip_address": log.ip_address,
            "timestamp": log.timestamp.isoformat(),
        }
        for log in logs
    ]


@router.get("/export")
def export_audit_logs_csv(
    action: Optional[str] = None,
    entity_type: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    stmt = select(AuditLog)
    if not has_cross_facility_access(current_user):
        stmt = stmt.where(AuditLog.user_id == current_user.id)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    stmt = stmt.order_by(AuditLog.timestamp.desc()).limit(1000)
    logs = db.scalars(stmt).all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Log ID",
        "Timestamp",
        "User ID",
        "Action",
        "Entity Type",
        "Entity ID",
        "IP Address",
        "Details",
    ])

    for log in logs:
        writer.writerow([
            sanitize_csv_cell(col)
            for col in (
                log.id,
                log.timestamp.isoformat() if log.timestamp else "",
                log.user_id or "",
                log.action,
                log.entity_type,
                log.entity_id or "",
                log.ip_address or "",
                log.details or "",
            )
        ])

    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=audit_logs_compliance.csv"},
    )

