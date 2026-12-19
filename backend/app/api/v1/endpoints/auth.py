from typing import Optional
from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app.core.config import settings
from app.database.session import get_db
from app.services.auth_service import AuthService
from app.services.audit_service import AuditService
from app.services.email_service import EmailService
from app.schemas.auth import (
    Token,
    LoginRequest,
    LoginResponse,
    RefreshTokenRequest,
    UserSummary,
    PasswordResetRequest,
    PasswordResetConfirm,
)
from app.core.security import (
    account_lockout_limiter,
    auth_rate_limiter,
    create_password_reset_token,
    decode_jwt_token,
    get_password_hash,
    is_token_revoked,
    is_user_session_invalidated,
    revoke_token,
    revoke_user_sessions,
    validate_password_strength,
    verify_password_reset_token,
)
from app.api.dependencies import get_client_ip, get_current_user, oauth2_scheme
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


def _enforce_rate_limit(key: str, limiter=auth_rate_limiter, detail: str = "Too many authentication attempts. Please try again later.") -> None:
    allowed, retry_after = limiter.is_allowed(key)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=detail,
            headers={"Retry-After": str(retry_after)},
        )


@router.post("/login", response_model=Token, summary="OAuth2 standard login")
def login(
    request: Request,
    response: Response,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    """OAuth2 compatible token login issuing access token + HttpOnly refresh cookie."""
    normalized_email = form_data.username.strip().lower()
    client_ip = get_client_ip(request) or "local"
    rate_key = f"login:{client_ip}:{normalized_email}"
    lock_key = f"email:{normalized_email}"
    _enforce_rate_limit(rate_key)
    _enforce_rate_limit(
        lock_key,
        limiter=account_lockout_limiter,
        detail="Account temporarily locked due to repeated failed login attempts. Try again later.",
    )
    service = AuthService(db)
    user = service.authenticate_user(normalized_email, form_data.password)
    if not user:
        auth_rate_limiter.record_failure(rate_key)
        account_lockout_limiter.record_failure(lock_key)
        AuditService.log_action(
            db,
            "USER_LOGIN_FAILED",
            "User",
            entity_id=normalized_email,
            ip_address=get_client_ip(request),
            details={"email": normalized_email},
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    auth_rate_limiter.reset(rate_key)
    account_lockout_limiter.reset(lock_key)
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
    normalized_email = body.email.strip().lower()
    client_ip = get_client_ip(request) or "local"
    rate_key = f"login:{client_ip}:{normalized_email}"
    lock_key = f"email:{normalized_email}"
    _enforce_rate_limit(rate_key)
    _enforce_rate_limit(
        lock_key,
        limiter=account_lockout_limiter,
        detail="Account temporarily locked due to repeated failed login attempts. Try again later.",
    )
    service = AuthService(db)
    user = service.authenticate_user(normalized_email, body.password)
    if not user:
        auth_rate_limiter.record_failure(rate_key)
        account_lockout_limiter.record_failure(lock_key)
        AuditService.log_action(
            db,
            "USER_LOGIN_FAILED",
            "User",
            entity_id=normalized_email,
            ip_address=get_client_ip(request),
            details={"email": normalized_email},
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    auth_rate_limiter.reset(rate_key)
    account_lockout_limiter.reset(lock_key)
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
    """Issues a fresh rotated access + refresh token pair strictly from a refresh JWT."""
    candidate_token: Optional[str] = None
    if body is not None and body.token:
        try:
            decode_jwt_token(body.token, expected_type="refresh")
            candidate_token = body.token
        except Exception:
            candidate_token = None
    if not candidate_token:
        candidate_token = request.cookies.get(REFRESH_COOKIE_NAME)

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
    # Single-use refresh rotation: revoke the consumed refresh JTI immediately
    revoke_token(candidate_token, db=db)
    refreshed_user = service.user_repo.get(new_token.user_id)
    if refreshed_user:
        _set_refresh_cookie(response, service.create_refresh_token_for_user(refreshed_user))
    return new_token


@router.post("/logout", summary="Logout current session")
def logout(
    request: Request,
    response: Response,
    token: Optional[str] = Depends(oauth2_scheme),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    revoke_token(token, db=db)
    revoke_token(request.cookies.get(REFRESH_COOKIE_NAME), db=db)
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
    """Records and dispatches password recovery instructions without leaking account existence."""
    rate_key = f"reset:{get_client_ip(request) or 'local'}"
    _enforce_rate_limit(rate_key)
    auth_rate_limiter.record_failure(rate_key)
    normalized_email = body.email.strip().lower()
    service = AuthService(db)
    user = service.user_repo.get_by_email(normalized_email)
    if user and user.is_active:
        reset_token = create_password_reset_token(user.email)
        dispatched = EmailService.send_password_reset_email(
            recipient_email=user.email,
            full_name=user.full_name,
            reset_token=reset_token,
        )
        AuditService.log_action(
            db,
            "PASSWORD_RESET_REQUESTED",
            "User",
            user_id=user.id,
            entity_id=str(user.id),
            ip_address=get_client_ip(request),
            details={
                "email": user.email,
                "delivery": "smtp" if dispatched else "deferred_no_smtp",
            },
        )
    return {
        "status": "accepted",
        "message": "If an active account exists for this email, recovery instructions have been dispatched.",
    }


@router.post("/reset-password", summary="Reset password using signed recovery token")
def reset_password(
    body: PasswordResetConfirm,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    """Validates signed recovery token, updates password hash, and revokes prior sessions."""
    rate_key = f"reset:{get_client_ip(request) or 'local'}"
    _enforce_rate_limit(rate_key)
    pw_error = validate_password_strength(body.new_password)
    if pw_error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=pw_error,
        )
    try:
        reset_payload = decode_jwt_token(body.token, expected_type="password_reset")
    except Exception:
        reset_payload = None
    email = verify_password_reset_token(body.token)
    if (
        not email
        or not reset_payload
        or is_token_revoked(reset_payload.get("jti"), db=db)
    ):
        auth_rate_limiter.record_failure(rate_key)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset token",
        )
    service = AuthService(db)
    user = service.user_repo.get_by_email(email)
    if not user or not user.is_active or is_user_session_invalidated(user.id, reset_payload.get("iat"), db=db):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or inactive account for password reset",
        )
    user.hashed_password = get_password_hash(body.new_password)
    db.commit()
    revoke_token(body.token, db=db)
    revoke_user_sessions(user.id, db=db)
    response.delete_cookie(key=REFRESH_COOKIE_NAME, path="/")
    auth_rate_limiter.reset(rate_key)
    account_lockout_limiter.reset(f"email:{email}")
    AuditService.log_action(
        db,
        "PASSWORD_RESET_COMPLETED",
        "User",
        user_id=user.id,
        entity_id=str(user.id),
        ip_address=get_client_ip(request),
    )
    return {"status": "success", "message": "Password updated successfully"}
