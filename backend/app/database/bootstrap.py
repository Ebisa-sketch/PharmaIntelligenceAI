"""Idempotent production database bootstrap for foundational roles, hub facility, and admin user."""

from __future__ import annotations

from typing import Dict
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import get_password_hash
from app.models.facility import Facility
from app.models.role import Role
from app.models.user import User

DEFAULT_ROLES = [
    ("admin", "System Administrator with full management access"),
    ("pharmacy_manager", "Facility Pharmacy Manager for facility inventory & batch management"),
    ("regional_manager", "Regional Supply Chain Manager for cross-facility oversight & redistribution"),
    ("data_analyst", "Data Analyst / Researcher for data quality and AI experiments"),
    ("auditor", "Auditor with read-only compliance access to audit logs and actions"),
]


def bootstrap_initial_data(db: Session) -> Dict[str, int]:
    """Ensure foundational RBAC roles and an initial admin exist on an empty database."""
    roles_created = 0
    facilities_created = 0
    users_created = 0

    roles_by_name: Dict[str, Role] = {}
    for role_name, role_desc in DEFAULT_ROLES:
        role = db.query(Role).filter_by(name=role_name).first()
        if not role:
            role = Role(name=role_name, description=role_desc)
            db.add(role)
            db.flush()
            roles_created += 1
        roles_by_name[role_name] = role

    if db.query(Facility).count() == 0:
        primary_facility = Facility(
            code="ETH-ADD-TASH",
            name="Tikur Anbessa (Black Lion) Specialized Hospital",
            facility_type="Specialized Referral Hospital",
            region="Addis Ababa",
            zone="Addis Ababa",
            woreda="Lideta",
            latitude=9.0142,
            longitude=38.7525,
            storage_capacity_m3=1200.0,
            is_active=True,
        )
        db.add(primary_facility)
        db.flush()
        facilities_created += 1
    else:
        primary_facility = db.query(Facility).order_by(Facility.id.asc()).first()

    if db.query(User).count() == 0:
        admin_user = User(
            email=settings.INITIAL_ADMIN_EMAIL,
            full_name="National System Administrator",
            hashed_password=get_password_hash(settings.INITIAL_ADMIN_PASSWORD),
            is_active=True,
            role_id=roles_by_name["admin"].id,
            facility_id=primary_facility.id if primary_facility else None,
        )
        db.add(admin_user)
        users_created += 1

    db.commit()
    return {
        "roles_created": roles_created,
        "facilities_created": facilities_created,
        "users_created": users_created,
    }


def main() -> None:
    from sqlalchemy import inspect
    from app.database.connection import SessionLocal, engine
    import app.models  # noqa: F401

    settings.validate_production_security()

    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    required_tables = {"roles", "facilities", "users"}
    missing_tables = required_tables - existing_tables
    if missing_tables:
        missing_list = ", ".join(sorted(missing_tables))
        raise RuntimeError(
            f"Database schema incomplete (missing tables: {missing_list}). "
            "Run 'alembic upgrade head' before invoking database bootstrap."
        )

    db = SessionLocal()
    try:
        summary = bootstrap_initial_data(db)
        print(f"Database bootstrap completed: {summary}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
