from datetime import timedelta
from typing import Optional
from jwt.exceptions import PyJWTError as JWTError
from sqlalchemy.orm import Session
from app.core.config import settings
from app.core.security import (
    verify_password,
    verify_password_dummy,
    create_access_token,
    create_refresh_token,
    decode_jwt_token,
    is_token_revoked,
    is_user_session_invalidated,
)
from app.models.user import User
from app.repositories.user_repository import UserRepository
from app.schemas.auth import Token, UserSummary
from app.schemas.user import UserCreate


class AuthService:
    def __init__(self, db: Session):
        self.db = db
        self.user_repo = UserRepository(db)

    def authenticate_user(self, email: str, password: str) -> Optional[User]:
        normalized_email = (email or "").strip().lower()
        user = self.user_repo.get_by_email(normalized_email)
        if not user:
            verify_password_dummy()
            return None
        if not user.is_active:
            verify_password_dummy()
            return None
        if not verify_password(password, user.hashed_password):
            return None
        return user

    def create_user_token(self, user: User) -> Token:
        access_token = create_access_token(
            subject=str(user.id),
            expires_delta=timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
        )
        role_name = user.role.name if user.role else "user"
        return Token(
            access_token=access_token,
            token_type="bearer",
            expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            user_id=user.id,
            role=role_name,
            facility_id=user.facility_id,
        )

    def create_refresh_token_for_user(self, user: User) -> str:
        return create_refresh_token(subject=str(user.id))

    def refresh_token(self, token_str: str) -> Optional[Token]:
        try:
            payload = decode_jwt_token(token_str, expected_type="refresh")
            if is_token_revoked(payload.get("jti"), db=self.db):
                return None
            user_id_str = payload.get("sub")
            if not user_id_str:
                return None
            user = self.user_repo.get(int(user_id_str))
            if not user or not user.is_active:
                return None
            if is_user_session_invalidated(user.id, payload.get("iat"), db=self.db):
                return None
            return self.create_user_token(user)
        except (JWTError, ValueError):
            return None

    def get_user_summary(self, user: User) -> UserSummary:
        return UserSummary(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            role=user.role.name if user.role else "user",
            facility_id=user.facility_id,
            is_active=user.is_active,
        )

    def register_user(self, user_in: UserCreate) -> User:
        return self.user_repo.create(user_in)
