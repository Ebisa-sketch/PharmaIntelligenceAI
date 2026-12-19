from typing import List, Optional
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models.user import User
from app.models.role import Role
from app.schemas.user import UserCreate, UserUpdate
from app.core.security import get_password_hash


ROLE_ALIASES = {
    "pharmacist": "pharmacy_manager",
    "inventory_manager": "pharmacy_manager",
    "facility_pharmacy_manager": "pharmacy_manager",
    "clinical_director": "regional_manager",
    "regional_supply_chain_manager": "regional_manager",
    "data_officer": "data_analyst",
    "researcher": "data_analyst",
    "system_admin": "admin",
}


class UserRepository:
    def __init__(self, db: Session):
        self.db = db

    def get(self, user_id: int) -> Optional[User]:
        return self.db.get(User, user_id)

    def get_by_email(self, email: str) -> Optional[User]:
        normalized = (email or "").strip().lower()
        stmt = select(User).where(User.email == normalized)
        return self.db.scalars(stmt).first()

    def list(self, skip: int = 0, limit: int = 100) -> List[User]:
        stmt = select(User).offset(skip).limit(limit)
        return list(self.db.scalars(stmt).all())

    def list_roles(self) -> List[Role]:
        stmt = select(Role)
        return list(self.db.scalars(stmt).all())

    def create(self, user_in: UserCreate) -> User:
        resolved_role_id = user_in.role_id
        if not resolved_role_id and user_in.role:
            role_name_clean = user_in.role.lower().strip()
            role_name_clean = ROLE_ALIASES.get(role_name_clean, role_name_clean)
            role_obj = self.get_role_by_name(role_name_clean)
            if not role_obj:
                raise ValueError(f"Unknown RBAC role '{user_in.role}'.")
            resolved_role_id = role_obj.id

        if not resolved_role_id:
            raise ValueError("A valid role_id or role name must be provided.")

        db_user = User(
            email=str(user_in.email).strip().lower(),
            hashed_password=get_password_hash(user_in.password),
            full_name=user_in.full_name,
            role_id=resolved_role_id,
            facility_id=user_in.facility_id,
            is_active=user_in.is_active,
        )
        self.db.add(db_user)
        self.db.commit()
        self.db.refresh(db_user)
        return db_user

    def update(self, db_user: User, user_in: UserUpdate) -> User:
        update_data = user_in.model_dump(exclude_unset=True)
        if "password" in update_data and update_data["password"]:
            update_data["hashed_password"] = get_password_hash(update_data.pop("password"))
        for field, value in update_data.items():
            setattr(db_user, field, value)
        self.db.commit()
        self.db.refresh(db_user)
        return db_user

    def delete(self, db_user: User) -> None:
        self.db.delete(db_user)
        self.db.commit()

    def get_role_by_name(self, name: str) -> Optional[Role]:
        stmt = select(Role).where(Role.name == name)
        return self.db.scalars(stmt).first()
