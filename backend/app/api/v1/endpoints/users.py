from typing import Any, Dict, List
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session
from app.database.session import get_db
from app.repositories.user_repository import UserRepository
from app.schemas.user import RoleResponse, UserCreate, UserResponse, UserUpdate
from app.api.dependencies import get_client_ip, get_current_admin, get_current_user
from app.models.user import User
from app.services.audit_service import AuditService

router = APIRouter()


@router.get("/roles", response_model=List[RoleResponse], summary="List all system RBAC roles")
def list_roles(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Retrieves all defined roles and permission descriptions in the system."""
    repo = UserRepository(db)
    return repo.list_roles()


@router.get("/", response_model=List[UserResponse])
def list_users(
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    repo = UserRepository(db)
    return repo.list(skip=skip, limit=limit)


@router.post("/", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def create_user(
    user_in: UserCreate,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    repo = UserRepository(db)
    existing = repo.get_by_email(user_in.email)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A user with this email already exists.",
        )
    created = repo.create(user_in)
    AuditService.log_action(
        db,
        action="CREATE_USER",
        entity_type="User",
        user_id=admin.id,
        entity_id=str(created.id),
        ip_address=get_client_ip(request),
        details={"email": created.email, "role_id": created.role_id, "facility_id": created.facility_id},
    )
    return created


@router.get("/{user_id}", response_model=UserResponse)
def get_user(
    user_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    repo = UserRepository(db)
    user = repo.get(user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return user


@router.put("/{user_id}", response_model=UserResponse, summary="Update user profile and roles")
def update_user(
    user_id: int,
    user_in: UserUpdate,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    """Updates user information, credentials, active status, and facility tenancy."""
    repo = UserRepository(db)
    db_user = repo.get(user_id)
    if not db_user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    updated = repo.update(db_user, user_in)
    AuditService.log_action(
        db,
        action="UPDATE_USER",
        entity_type="User",
        user_id=admin.id,
        entity_id=str(updated.id),
        ip_address=get_client_ip(request),
        details=user_in.model_dump(exclude_unset=True, exclude={"password"}),
    )
    return updated


@router.delete("/{user_id}", summary="Deactivate user account")
def delete_user(
    user_id: int,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
) -> Dict[str, Any]:
    """Deactivates a user account to preserve audit integrity."""
    repo = UserRepository(db)
    db_user = repo.get(user_id)
    if not db_user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    db_user.is_active = False
    db.commit()
    AuditService.log_action(
        db,
        action="DEACTIVATE_USER",
        entity_type="User",
        user_id=admin.id,
        entity_id=str(db_user.id),
        ip_address=get_client_ip(request),
        details={"email": db_user.email},
    )
    return {"status": "success", "message": f"User '{db_user.email}' deactivated successfully."}

