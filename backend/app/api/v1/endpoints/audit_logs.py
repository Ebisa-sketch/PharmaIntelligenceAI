import csv
import io
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, Response
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.database.session import get_db
from app.models.audit_log import AuditLog
from app.api.dependencies import get_current_user
from app.core.security import sanitize_csv_cell
from app.models.user import User

router = APIRouter()

_AUDIT_FULL_VISIBILITY_ROLES = {"admin", "system_admin", "auditor"}


def _can_view_all_audit_logs(current_user: User) -> bool:
    role_name = current_user.role.name if current_user.role else ""
    return role_name in _AUDIT_FULL_VISIBILITY_ROLES


@router.get("/")
def list_audit_logs(
    action: Optional[str] = None,
    entity_type: Optional[str] = None,
    entity_id: Optional[str] = None,
    user_id: Optional[int] = None,
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    stmt = select(AuditLog)
    if not _can_view_all_audit_logs(current_user):
        stmt = stmt.where(AuditLog.user_id == current_user.id)
    elif user_id is not None:
        stmt = stmt.where(AuditLog.user_id == user_id)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if entity_id is not None:
        stmt = stmt.where(AuditLog.entity_id == str(entity_id))
    stmt = stmt.order_by(AuditLog.timestamp.desc(), AuditLog.id.desc()).offset(skip).limit(limit)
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
    entity_id: Optional[str] = None,
    user_id: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    stmt = select(AuditLog)
    if not _can_view_all_audit_logs(current_user):
        stmt = stmt.where(AuditLog.user_id == current_user.id)
    elif user_id is not None:
        stmt = stmt.where(AuditLog.user_id == user_id)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if entity_id is not None:
        stmt = stmt.where(AuditLog.entity_id == str(entity_id))
    stmt = stmt.order_by(AuditLog.timestamp.desc(), AuditLog.id.desc()).limit(1000)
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

