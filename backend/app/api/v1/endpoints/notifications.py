from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.services.notification_service import NotificationService
from app.api.dependencies import get_current_user, resolve_scoped_facility_id
from app.models.auth_persistence import NotificationRead
from app.models.user import User

router = APIRouter()


@router.get("/", summary="List active clinical and supply chain notifications")
def get_notifications(
    facility_id: Optional[int] = Query(None, description="Optional facility filter"),
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    """
    Returns real-time aggregated clinical notifications across stockout risk,
    batch expiry, redistribution proposals, and data quality anomalies,
    enriched with DB-persisted per-user read status.
    """
    scoped_facility_id = resolve_scoped_facility_id(current_user, facility_id)
    service = NotificationService(db)
    items = service.get_active_notifications(facility_id=scoped_facility_id, limit=limit)

    read_keys = set(
        db.scalars(
            select(NotificationRead.notification_key).where(NotificationRead.user_id == current_user.id)
        ).all()
    )
    for item in items:
        if item["id"] in read_keys:
            item["isRead"] = True

    return items


@router.post("/{notification_id}/read", summary="Mark notification as read")
def mark_notification_read(
    notification_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """Persists individual notification read receipt for the current user."""
    existing = db.scalars(
        select(NotificationRead).where(
            NotificationRead.user_id == current_user.id,
            NotificationRead.notification_key == notification_id,
        )
    ).first()
    if existing is None:
        db.add(
            NotificationRead(
                user_id=current_user.id,
                notification_key=notification_id,
                read_at=datetime.now(timezone.utc),
            )
        )
        db.commit()
    return {"status": "success", "id": notification_id, "isRead": True}


@router.post("/read-all", summary="Mark all notifications as read")
def mark_all_notifications_read(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """Persists read receipts for all active notifications in the user's scope."""
    scoped_facility_id = resolve_scoped_facility_id(current_user, None)
    service = NotificationService(db)
    items = service.get_active_notifications(facility_id=scoped_facility_id, limit=100)

    existing_keys = set(
        db.scalars(
            select(NotificationRead.notification_key).where(NotificationRead.user_id == current_user.id)
        ).all()
    )
    now = datetime.now(timezone.utc)
    new_rows = [
        NotificationRead(user_id=current_user.id, notification_key=item["id"], read_at=now)
        for item in items
        if item["id"] not in existing_keys
    ]
    if new_rows:
        db.add_all(new_rows)
        db.commit()
    return {"status": "success", "count": len(items)}
