from typing import Optional
from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app.core.config import settings
from app.database.session import get_db
from app.services.auth_service import AuthService
from app.services.audit_service import AuditService
from app.schemas.auth import (
    Token,
    LoginRequest,
    LoginResponse,
    RefreshTokenRequest,
    UserSummary,
    PasswordResetRequest,
    PasswordResetConfirm,
)
from app.core.security import create_password_reset_token, get_password_hash, verify_password_reset_token
from app.api.dependencies import get_client_ip, get_current_user
from app.models.user import User

router = APIRouter()

REFRESH_COOKIE_NAME = "pharmaintelligence_refresh_token"
REFRESH_COOKIE_MAX_AGE = 7 * 24 * 60 * 60


def _set_refresh_cookie(response: Response, refresh_token: str) -> None:
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_token,
        httponly=True,
        samesite="lax",
        secure=(settings.ENVIRONMENT.lower() == "production"),
        max_age=REFRESH_COOKIE_MAX_AGE,
        path="/",
    )


@router.post("/login", response_model=Token, summary="OAuth2 standard login")
def login(
    request: Request,
    response: Response,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    """OAuth2 compatible token login issuing access token + HttpOnly refresh cookie."""
    service = AuthService(db)
    user = service.authenticate_user(form_data.username, form_data.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    AuditService.log_action(
        db,
        "USER_LOGIN",
        "User",
        user_id=user.id,
        entity_id=str(user.id),
        ip_address=get_client_ip(request),
    )
    token = service.create_user_token(user)
    _set_refresh_cookie(response, service.create_refresh_token_for_user(user))
    return token


@router.post("/login/json", response_model=LoginResponse, summary="JSON payload login")
def login_json(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    """Direct JSON body login for Single Page Applications with HttpOnly refresh cookie."""
    service = AuthService(db)
    user = service.authenticate_user(body.email, body.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    AuditService.log_action(
        db,
        "USER_LOGIN_JSON",
        "User",
        user_id=user.id,
        entity_id=str(user.id),
        ip_address=get_client_ip(request),
    )
    token = service.create_user_token(user)
    _set_refresh_cookie(response, service.create_refresh_token_for_user(user))
    user_summary = service.get_user_summary(user)
    return LoginResponse(token=token, user=user_summary)


@router.get("/me", response_model=UserSummary, summary="Get current logged in user details")
def read_current_user(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    service = AuthService(db)
    return service.get_user_summary(current_user)


@router.post("/refresh", response_model=Token, summary="Refresh access token")
def refresh_token(
    request: Request,
    response: Response,
    body: Optional[RefreshTokenRequest] = Body(default=None),
    db: Session = Depends(get_db),
):
    """Issues a fresh access token from JSON payload or HttpOnly refresh cookie (FR-01.2)."""
    candidate_token = (
        body.token
        if (body is not None and body.token)
        else request.cookies.get(REFRESH_COOKIE_NAME)
    )
    if not candidate_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing refresh token",
        )
    service = AuthService(db)
    new_token = service.refresh_token(candidate_token)
    if not new_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token for refresh",
        )
    refreshed_user = service.user_repo.get(new_token.user_id)
    if refreshed_user:
        _set_refresh_cookie(response, service.create_refresh_token_for_user(refreshed_user))
    return new_token


@router.post("/logout", summary="Logout current session")
def logout(
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    AuditService.log_action(
        db,
        "USER_LOGOUT",
        "User",
        user_id=current_user.id,
        entity_id=str(current_user.id),
        ip_address=get_client_ip(request),
    )
    response.delete_cookie(key=REFRESH_COOKIE_NAME, path="/")
    return {"message": "Successfully logged out"}


@router.post("/forgot-password", summary="Request password recovery instructions")
def forgot_password(
    body: PasswordResetRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """Records password recovery request cleanly without leaking account existence."""
    service = AuthService(db)
    user = service.user_repo.get_by_email(body.email)
    if user and user.is_active:
        # Generate time-limited signed token (for SMTP/admin dispatch integration)
        _ = create_password_reset_token(user.email)
        AuditService.log_action(
            db,
            "PASSWORD_RESET_REQUESTED",
            "User",
            user_id=user.id,
            entity_id=str(user.id),
            ip_address=get_client_ip(request),
            details={"email": user.email},
        )
    return {
        "status": "accepted",
        "message": "If an active account exists for this email, recovery instructions have been dispatched.",
    }


@router.post("/reset-password", summary="Reset password using signed recovery token")
def reset_password(
    body: PasswordResetConfirm,
    request: Request,
    db: Session = Depends(get_db),
):
    """Validates signed recovery token and updates the user's password hash."""
    if len(body.new_password) < 8:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must be at least 8 characters long",
        )
    email = verify_password_reset_token(body.token)
    if not email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset token",
        )
    service = AuthService(db)
    user = service.user_repo.get_by_email(email)
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or inactive account for password reset",
        )
    user.hashed_password = get_password_hash(body.new_password)
    db.commit()
    AuditService.log_action(
        db,
        "PASSWORD_RESET_COMPLETED",
        "User",
        user_id=user.id,
        entity_id=str(user.id),
        ip_address=get_client_ip(request),
    )
    return {"status": "success", "message": "Password updated successfully"}
