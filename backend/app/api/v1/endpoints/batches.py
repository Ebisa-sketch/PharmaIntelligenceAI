from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session
from app.database.session import get_db
from app.repositories.medicine_repository import MedicineRepository
from app.services.inventory_service import InventoryService
from app.schemas.medicine import BatchCreate, BatchResponse, BatchUpdate
from app.api.dependencies import (
    get_client_ip,
    get_current_user,
    check_facility_access,
    require_roles,
    resolve_scoped_facility_id,
)
from app.models.user import User

router = APIRouter()


@router.get("/", response_model=List[BatchResponse])
def list_batches(
    facility_id: Optional[int] = None,
    medicine_id: Optional[int] = None,
    status: Optional[str] = None,
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    scoped_facility_id = resolve_scoped_facility_id(current_user, facility_id)
    repo = MedicineRepository(db)
    return repo.get_batches(facility_id=scoped_facility_id, medicine_id=medicine_id, status=status, skip=skip, limit=limit)


@router.post("/", response_model=BatchResponse, status_code=status.HTTP_201_CREATED)
def create_batch(
    batch_in: BatchCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["admin", "pharmacy_manager"])),
):
    if not check_facility_access(current_user, batch_in.facility_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to specified facility")
    service = InventoryService(db)
    return service.create_batch(batch_in, user_id=current_user.id, ip_address=get_client_ip(request))


@router.get("/{batch_id}", response_model=BatchResponse)
def get_batch(
    batch_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    repo = MedicineRepository(db)
    batch = repo.get_batch(batch_id)
    if not batch:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Batch not found")
    if not check_facility_access(current_user, batch.facility_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    return batch


@router.put("/{batch_id}", response_model=BatchResponse)
def update_batch(
    batch_id: int,
    batch_in: BatchUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["admin", "pharmacy_manager"])),
):
    repo = MedicineRepository(db)
    batch = repo.get_batch(batch_id)
    if not batch:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Batch not found")
    if not check_facility_access(current_user, batch.facility_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    service = InventoryService(db)
    return service.update_batch(batch_id, batch_in, user_id=current_user.id, ip_address=get_client_ip(request))


@router.delete("/{batch_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_batch(
    batch_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["admin", "pharmacy_manager"])),
):
    repo = MedicineRepository(db)
    batch = repo.get_batch(batch_id)
    if not batch:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Batch not found")
    if not check_facility_access(current_user, batch.facility_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    service = InventoryService(db)
    service.delete_batch(batch_id, user_id=current_user.id, ip_address=get_client_ip(request))
    return None
