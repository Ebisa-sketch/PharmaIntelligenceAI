from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session
from app.database.session import get_db
from app.services.expiry_service import ExpiryService
from app.services.inventory_service import InventoryService
from app.schemas.forecasting import ExpiryRiskResponse
from app.api.dependencies import (
    check_facility_access,
    get_client_ip,
    get_current_user,
    require_roles,
    resolve_scoped_facility_id,
)
from app.models.user import User

router = APIRouter()


@router.get(
    "/facilities/{facility_id}",
    response_model=List[ExpiryRiskResponse],
    summary="Evaluate batch expiry risks under FEFO",
)
def get_facility_expiry_risks(
    facility_id: int,
    risk_level: Optional[str] = Query(None, description="Filter by risk level (Critical, High, Medium, Low)"),
    persist: bool = Query(True, description="Persist evaluated predictions to database"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Evaluates batch expiration risks using mathematical FEFO queue simulation:
    - Calculates Projected Unused Stock at Expiry (PUSE)
    - Computes Financial Value at Risk (FVR in ETB)
    - Returns plain-language XAI summaries and action recommendations
    """
    if not check_facility_access(current_user, facility_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied to requested facility.",
        )

    service = ExpiryService(db)
    risks = service.evaluate_expiry_risks(facility_id, persist=persist)

    if risk_level:
        risks = [r for r in risks if r.risk_level.lower() == risk_level.lower()]

    return risks


@router.post(
    "/reconcile",
    summary="Reconcile expired batches and adjust usable inventory",
)
def reconcile_expired_batches(
    request: Request,
    facility_id: Optional[int] = Query(None, description="Optional facility scope"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["admin", "pharmacy_manager"])),
) -> Dict[str, Any]:
    """Marks expired Active batches as Expired, deducts unreserved stock, and logs bin-card audit records."""
    scoped_facility_id = resolve_scoped_facility_id(current_user, facility_id)
    service = InventoryService(db)
    return service.reconcile_expired_batches(
        facility_id=scoped_facility_id,
        user_id=current_user.id,
        ip_address=get_client_ip(request),
    )
