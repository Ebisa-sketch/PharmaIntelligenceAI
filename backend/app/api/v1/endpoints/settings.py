from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.api.dependencies import get_client_ip, get_current_admin, get_current_user
from app.database.session import get_db
from app.models.system_setting import SystemConfiguration
from app.models.user import User
from app.schemas.system_setting import SystemSettingsResponse, SystemSettingsUpdate
from app.services.audit_service import AuditService

router = APIRouter()


def get_or_create_settings(db: Session) -> SystemConfiguration:
    config = db.query(SystemConfiguration).order_by(SystemConfiguration.id.asc()).first()
    if not config:
        config = SystemConfiguration()
        db.add(config)
        db.commit()
        db.refresh(config)
    return config


@router.get("/", response_model=SystemSettingsResponse, summary="Retrieve global system settings")
def get_system_settings(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Returns global MILP solver constraints, FEFO policy flags, and notification thresholds."""
    return get_or_create_settings(db)


@router.put("/", response_model=SystemSettingsResponse, summary="Update global system settings")
def update_system_settings(
    settings_in: SystemSettingsUpdate,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    """Updates operational policy parameters and records an immutable audit event."""
    config = get_or_create_settings(db)
    update_data = settings_in.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(config, field, value)
    db.commit()
    db.refresh(config)

    AuditService.log_action(
        db,
        action="SYSTEM_SETTINGS_UPDATE",
        entity_type="SystemConfiguration",
        user_id=admin.id,
        entity_id=str(config.id),
        ip_address=get_client_ip(request),
        details=update_data,
    )
    return config
