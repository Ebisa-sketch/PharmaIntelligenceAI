from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session
from app.database.session import get_db
from app.repositories.medicine_repository import MedicineRepository
from app.schemas.medicine import MedicineCreate, MedicineResponse, MedicineUpdate
from app.api.dependencies import get_client_ip, get_current_user, get_current_admin
from app.models.user import User
from app.services.audit_service import AuditService

router = APIRouter()


@router.get("/", response_model=List[MedicineResponse])
def list_medicines(
    category: Optional[str] = None,
    is_essential: Optional[bool] = None,
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    repo = MedicineRepository(db)
    return repo.list(category=category, is_essential=is_essential, skip=skip, limit=limit)


@router.post("/", response_model=MedicineResponse, status_code=status.HTTP_201_CREATED)
def create_medicine(
    med_in: MedicineCreate,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    repo = MedicineRepository(db)
    existing = repo.get_by_code(med_in.code)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Medicine code '{med_in.code}' already exists.",
        )
    created = repo.create(med_in)
    AuditService.log_action(
        db,
        action="CREATE_MEDICINE",
        entity_type="Medicine",
        user_id=admin.id,
        entity_id=str(created.id),
        ip_address=get_client_ip(request),
        details={"code": created.code, "name": created.name},
    )
    return created


@router.get("/{medicine_id}", response_model=MedicineResponse)
def get_medicine(
    medicine_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    repo = MedicineRepository(db)
    med = repo.get(medicine_id)
    if not med:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Medicine not found")
    return med


@router.put("/{medicine_id}", response_model=MedicineResponse)
def update_medicine(
    medicine_id: int,
    med_in: MedicineUpdate,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    repo = MedicineRepository(db)
    med = repo.get(medicine_id)
    if not med:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Medicine not found")
    if med_in.code and med_in.code != med.code:
        existing = repo.get_by_code(med_in.code)
        if existing:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Medicine code '{med_in.code}' is already used by another medicine.",
            )
    updated = repo.update(med, med_in)
    AuditService.log_action(
        db,
        action="UPDATE_MEDICINE",
        entity_type="Medicine",
        user_id=admin.id,
        entity_id=str(updated.id),
        ip_address=get_client_ip(request),
        details=med_in.model_dump(exclude_unset=True),
    )
    return updated


@router.delete("/{medicine_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_medicine(
    medicine_id: int,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    from sqlalchemy import func, select
    from app.models.batch import Batch
    from app.models.inventory import Inventory
    from app.models.transaction import InventoryTransaction

    repo = MedicineRepository(db)
    med = repo.get(medicine_id)
    if not med:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Medicine not found")
    has_refs = any(
        (db.scalar(select(func.count(model.id)).where(model.medicine_id == medicine_id)) or 0) > 0
        for model in (Inventory, Batch, InventoryTransaction)
    )
    if has_refs:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete medicine with existing inventory, batches, or transaction history.",
        )
    med_code, med_name = med.code, med.name
    repo.delete(med)
    AuditService.log_action(
        db,
        action="DELETE_MEDICINE",
        entity_type="Medicine",
        user_id=admin.id,
        entity_id=str(medicine_id),
        ip_address=get_client_ip(request),
        details={"code": med_code, "name": med_name},
    )
    return None

