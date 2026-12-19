from typing import Callable, List, Optional, Union
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from jwt.exceptions import PyJWTError as JWTError
from sqlalchemy import select
from sqlalchemy.orm import Session, object_session

from app.core.config import settings
from app.core.permissions import RoleEnum, ROLE_ALIASES
from app.core.security import (
    decode_jwt_token,
    extract_client_ip,
    is_token_revoked,
    is_user_session_invalidated,
)
from app.database.session import get_db
from app.models.facility import Facility
from app.models.user import User

oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl=f"{settings.API_V1_STR}/auth/login",
    auto_error=False
)


def get_current_user(
    db: Session = Depends(get_db),
    token: Optional[str] = Depends(oauth2_scheme)
) -> User:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate authentication credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if not token:
        raise credentials_exception

    try:
        payload = decode_jwt_token(token, expected_type="access")
        if is_token_revoked(payload.get("jti"), db=db):
            raise credentials_exception
        user_id_str: Optional[str] = payload.get("sub")
        if user_id_str is None:
            raise credentials_exception
        user_id = int(user_id_str)
        if is_user_session_invalidated(user_id, payload.get("iat"), db=db):
            raise credentials_exception
    except (JWTError, ValueError):
        raise credentials_exception

    user = db.get(User, user_id)
    if user is None:
        raise credentials_exception
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Inactive user account"
        )
    return user


def get_current_active_user(
    current_user: User = Depends(get_current_user),
) -> User:
    if not current_user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Inactive user"
        )
    return current_user


def require_roles(allowed_roles: List[Union[str, RoleEnum]]) -> Callable:
    """Dependency factory that ensures user has at least one of the allowed roles."""
    expanded: List[str] = []
    for r in allowed_roles:
        val = r.value if isinstance(r, RoleEnum) else str(r)
        expanded.extend(ROLE_ALIASES.get(val, [val]))
    allowed_set = set(expanded)

    def role_checker(current_user: User = Depends(get_current_user)) -> User:
        user_role = current_user.role.name if current_user.role else ""
        if user_role not in allowed_set:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Operation not permitted. Required role: {list(allowed_set)}",
            )
        return current_user

    return role_checker


def get_current_admin(
    current_user: User = Depends(get_current_user),
) -> User:
    user_role = current_user.role.name if current_user.role else ""
    if user_role not in ["admin", "system_admin"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The user does not have administrative privileges",
        )
    return current_user


GLOBAL_ACCESS_ROLES = {
    "admin",
    "system_admin",
    "data_analyst",
    "auditor",
}

REGIONAL_ACCESS_ROLES = {
    "regional_manager",
    "regional_supply_chain_manager",
}

CROSS_FACILITY_ROLES = GLOBAL_ACCESS_ROLES | REGIONAL_ACCESS_ROLES


def get_client_ip(request: Optional[Request]) -> Optional[str]:
    """Extracts and validates client IP from trusted proxies or socket peer info (FR-12.2)."""
    return extract_client_ip(request)


def _get_role_name(current_user: User) -> str:
    return current_user.role.name if current_user.role else ""


def has_global_access(current_user: User) -> bool:
    """Return True if the user's role grants national multi-region visibility."""
    return _get_role_name(current_user) in GLOBAL_ACCESS_ROLES


def is_regional_manager(current_user: User) -> bool:
    """Return True if the user is a region-scoped supply-chain manager."""
    return _get_role_name(current_user) in REGIONAL_ACCESS_ROLES


def has_cross_facility_access(current_user: User) -> bool:
    """Return True if the user's role grants visibility beyond a single facility (global or regional)."""
    return _get_role_name(current_user) in CROSS_FACILITY_ROLES


def get_user_region(current_user: User, db: Optional[Session] = None) -> Optional[str]:
    """Resolve the assigned region for a regional manager from their assigned facility."""
    if current_user.facility is not None:
        return current_user.facility.region
    session = db or object_session(current_user)
    if session is not None and current_user.facility_id is not None:
        fac = session.get(Facility, current_user.facility_id)
        if fac is not None:
            return fac.region
    return None


def get_authorized_facility_ids(
    current_user: User, db: Optional[Session] = None
) -> Optional[List[int]]:
    """
    Return None for global-access roles, list of regional facility IDs for regional managers,
    or [user.facility_id] for facility-bound users. Empty list fails closed.
    """
    if has_global_access(current_user):
        return None
    if is_regional_manager(current_user):
        region = get_user_region(current_user, db=db)
        if not region:
            return []
        session = db or object_session(current_user)
        if session is None:
            return [current_user.facility_id] if current_user.facility_id is not None else []
        rows = session.scalars(select(Facility.id).where(Facility.region == region)).all()
        return [int(fid) for fid in rows]
    if current_user.facility_id is not None:
        return [int(current_user.facility_id)]
    return []


def check_facility_access(
    current_user: User, facility_id: int, db: Optional[Session] = None
) -> bool:
    """Ensure user has authorization to view or mutate a facility's data."""
    if has_global_access(current_user):
        return True
    if is_regional_manager(current_user):
        user_region = get_user_region(current_user, db=db)
        if not user_region:
            return False
        session = db or object_session(current_user)
        if session is None:
            return current_user.facility_id == facility_id
        target_fac = session.get(Facility, facility_id)
        return target_fac is not None and target_fac.region == user_region
    if current_user.facility_id == facility_id:
        return True
    return False


def resolve_scoped_facility_id(
    current_user: User, requested_facility_id: Optional[int], db: Optional[Session] = None
) -> Optional[int]:
    """Enforce facility isolation: verify explicit requests or scope omitted queries to user's facility."""
    if requested_facility_id is not None:
        if not check_facility_access(current_user, requested_facility_id, db=db):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied to requested facility",
            )
        return requested_facility_id
    if not has_cross_facility_access(current_user):
        return current_user.facility_id
    return None


def resolve_scoped_facility_ids(
    current_user: User, requested_facility_id: Optional[int], db: Optional[Session] = None
) -> Optional[List[int]]:
    """
    Enforce facility & regional isolation for list/summary queries.
    Returns None for unrestricted global queries, or a concrete list of permitted facility IDs.
    """
    if requested_facility_id is not None:
        if not check_facility_access(current_user, requested_facility_id, db=db):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied to requested facility",
            )
        return [int(requested_facility_id)]
    return get_authorized_facility_ids(current_user, db=db)
