from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session
from app.database.session import get_db
from app.repositories.facility_repository import FacilityRepository
from app.schemas.facility import FacilityCreate, FacilityResponse, FacilityUpdate
from app.api.dependencies import get_client_ip, get_current_user, get_current_admin
from app.models.user import User
from app.services.audit_service import AuditService

router = APIRouter()


@router.get("/", response_model=List[FacilityResponse])
def list_facilities(
    region: Optional[str] = None,
    facility_type: Optional[str] = None,
    is_active: Optional[bool] = None,
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    repo = FacilityRepository(db)
    return repo.list(region=region, facility_type=facility_type, is_active=is_active, skip=skip, limit=limit)


@router.post("/", response_model=FacilityResponse, status_code=status.HTTP_201_CREATED)
def create_facility(
    facility_in: FacilityCreate,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    repo = FacilityRepository(db)
    existing = repo.get_by_code(facility_in.code)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Facility code '{facility_in.code}' already registered.",
        )
    created = repo.create(facility_in)
    AuditService.log_action(
        db,
        action="CREATE_FACILITY",
        entity_type="Facility",
        user_id=admin.id,
        entity_id=str(created.id),
        ip_address=get_client_ip(request),
        details={"code": created.code, "name": created.name},
    )
    return created


@router.get("/{facility_id}", response_model=FacilityResponse)
def get_facility(
    facility_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    repo = FacilityRepository(db)
    facility = repo.get(facility_id)
    if not facility:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Facility not found")
    return facility


@router.put("/{facility_id}", response_model=FacilityResponse)
def update_facility(
    facility_id: int,
    facility_in: FacilityUpdate,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    repo = FacilityRepository(db)
    facility = repo.get(facility_id)
    if not facility:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Facility not found")
    if facility_in.code and facility_in.code != facility.code:
        existing = repo.get_by_code(facility_in.code)
        if existing:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Facility code '{facility_in.code}' is already used by another facility.",
            )
    updated = repo.update(facility, facility_in)
    AuditService.log_action(
        db,
        action="UPDATE_FACILITY",
        entity_type="Facility",
        user_id=admin.id,
        entity_id=str(updated.id),
        ip_address=get_client_ip(request),
        details=facility_in.model_dump(exclude_unset=True),
    )
    return updated


@router.delete("/{facility_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Deactivate facility")
def delete_facility(
    facility_id: int,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    """Soft-deactivates a facility to preserve historical inventory and audit integrity (NFR-02.3)."""
    repo = FacilityRepository(db)
    facility = repo.get(facility_id)
    if not facility:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Facility not found")
    facility.is_active = False
    db.commit()
    AuditService.log_action(
        db,
        action="DEACTIVATE_FACILITY",
        entity_type="Facility",
        user_id=admin.id,
        entity_id=str(facility.id),
        ip_address=get_client_ip(request),
        details={"code": facility.code, "name": facility.name},
    )
    return None

