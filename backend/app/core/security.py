import base64
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
import hashlib
import re
import threading
import time
from typing import Any, Deque, Dict, Optional, Union
import uuid
import bcrypt
from jose import JWTError, jwt
from app.core.config import settings

_REVOKED_LOCK = threading.Lock()
_REVOKED_JTIS: Dict[str, float] = {}
_USER_SESSION_CUTOFFS: Dict[int, float] = {}

_RATE_LOCK = threading.Lock()
_ATTEMPT_WINDOWS: Dict[str, Deque[float]] = defaultdict(deque)

_LONG_PW_PREFIX = "$pih-sha256$"
# Valid bcrypt hash used to equalize authentication timing when email does not exist
_DUMMY_BCRYPT_HASH = bcrypt.hashpw(b"timing-equalizer-placeholder", bcrypt.gensalt(rounds=4)).decode("utf-8")


def _to_epoch(dt: datetime) -> float:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc).timestamp()
    return dt.timestamp()


def _prune_revoked_locked(now: float) -> None:
    expired = [jti for jti, exp_ts in _REVOKED_JTIS.items() if exp_ts <= now]
    for jti in expired:
        _REVOKED_JTIS.pop(jti, None)


def decode_jwt_token(
    token: str,
    expected_type: Optional[str] = None,
    verify_exp: bool = True,
) -> Dict[str, Any]:
    """Decode and strictly validate JWT signature, algorithm, issuer, audience, and claims."""
    payload = jwt.decode(
        token,
        settings.SECRET_KEY,
        algorithms=[settings.ALGORITHM],
        audience=settings.JWT_AUDIENCE,
        issuer=settings.JWT_ISSUER,
        options={
            "verify_exp": verify_exp,
            "verify_iat": True,
            "verify_nbf": True,
            "require_exp": verify_exp,
            "require_iat": True,
            "require_sub": True,
        },
    )
    if expected_type is not None and payload.get("type") != expected_type:
        raise JWTError(f"Unexpected token type '{payload.get('type')}'")
    return payload


def revoke_token(token: Optional[str], db: Optional[Any] = None) -> None:
    """Decode JWT (ignoring expiry) and record its JTI as revoked in memory and optional DB."""
    if not token:
        return
    try:
        payload = decode_jwt_token(token, verify_exp=False)
        jti = payload.get("jti")
        if not jti:
            return
        jti_str = str(jti)
        exp = payload.get("exp")
        exp_ts = float(exp) if exp is not None else time.time() + 86400.0
        now_ts = time.time()
        with _REVOKED_LOCK:
            _prune_revoked_locked(now_ts)
            _REVOKED_JTIS[jti_str] = exp_ts
        if db is not None:
            from sqlalchemy import delete, select
            from app.models.auth_persistence import RevokedToken

            now_dt = datetime.fromtimestamp(now_ts, tz=timezone.utc)
            exp_dt = datetime.fromtimestamp(exp_ts, tz=timezone.utc)
            db.execute(delete(RevokedToken).where(RevokedToken.expires_at <= now_dt))
            existing = db.scalars(select(RevokedToken).where(RevokedToken.jti == jti_str)).first()
            if not existing:
                db.add(RevokedToken(jti=jti_str, expires_at=exp_dt, revoked_at=now_dt))
            db.commit()
    except Exception:
        if db is not None:
            try:
                db.rollback()
            except Exception:
                pass
        return


def is_token_revoked(jti: Optional[str], db: Optional[Any] = None) -> bool:
    """Return True if a token's JTI has been explicitly revoked in memory or persisted store."""
    if not jti:
        return False
    jti_str = str(jti)
    now_ts = time.time()
    with _REVOKED_LOCK:
        _prune_revoked_locked(now_ts)
        if jti_str in _REVOKED_JTIS:
            return True
    if db is not None:
        try:
            from sqlalchemy import select
            from app.models.auth_persistence import RevokedToken

            row = db.scalars(select(RevokedToken).where(RevokedToken.jti == jti_str)).first()
            if row is not None:
                exp_ts = _to_epoch(row.expires_at)
                if exp_ts > now_ts:
                    with _REVOKED_LOCK:
                        _REVOKED_JTIS[jti_str] = exp_ts
                    return True
        except Exception:
            return False
    return False


def revoke_user_sessions(user_id: int, db: Optional[Any] = None) -> None:
    """Invalidate all tokens previously issued for user_id across memory and optional DB."""
    now_ts = time.time()
    uid = int(user_id)
    with _REVOKED_LOCK:
        _USER_SESSION_CUTOFFS[uid] = now_ts
    if db is not None:
        try:
            from app.models.auth_persistence import UserSessionRevocation

            cutoff_dt = datetime.fromtimestamp(now_ts, tz=timezone.utc)
            row = db.get(UserSessionRevocation, uid)
            if row is None:
                db.add(UserSessionRevocation(user_id=uid, revoked_before=cutoff_dt))
            else:
                row.revoked_before = cutoff_dt
            db.commit()
        except Exception:
            try:
                db.rollback()
            except Exception:
                pass


def is_user_session_invalidated(
    user_id: int, issued_at: Any, db: Optional[Any] = None
) -> bool:
    """Return True if token was issued before the user's last session invalidation cutoff."""
    if issued_at is None:
        return True
    uid = int(user_id)
    with _REVOKED_LOCK:
        cutoff = _USER_SESSION_CUTOFFS.get(uid)
    if db is not None:
        try:
            from app.models.auth_persistence import UserSessionRevocation

            row = db.get(UserSessionRevocation, uid)
            if row is not None:
                db_cutoff = _to_epoch(row.revoked_before)
                if cutoff is None or db_cutoff > cutoff:
                    cutoff = db_cutoff
                    with _REVOKED_LOCK:
                        _USER_SESSION_CUTOFFS[uid] = db_cutoff
        except Exception:
            pass
    if cutoff is None:
        return False
    return float(issued_at) < cutoff


class AuthRateLimiter:
    """Thread-safe sliding-window rate limiter protecting authentication endpoints."""

    def __init__(self, max_attempts: int = 15, window_seconds: int = 300):
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds

    def is_allowed(self, key: str, max_attempts: Optional[int] = None) -> tuple[bool, int]:
        """Checks current attempt count without mutating state; returns (allowed, retry_after_sec)."""
        if settings.ENVIRONMENT.lower() == "testing" and max_attempts is None:
            return True, 0
        limit = max_attempts or self.max_attempts
        now = time.time()
        cutoff = now - self.window_seconds
        with _RATE_LOCK:
            q = _ATTEMPT_WINDOWS[key]
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= limit:
                retry_after = max(1, int(q[0] + self.window_seconds - now))
                return False, retry_after
            return True, 0

    def record_failure(self, key: str) -> None:
        now = time.time()
        cutoff = now - self.window_seconds
        with _RATE_LOCK:
            q = _ATTEMPT_WINDOWS[key]
            while q and q[0] <= cutoff:
                q.popleft()
            q.append(now)

    def reset(self, key: str) -> None:
        with _RATE_LOCK:
            _ATTEMPT_WINDOWS.pop(key, None)


auth_rate_limiter = AuthRateLimiter()
api_rate_limiter = AuthRateLimiter(max_attempts=120, window_seconds=60)


def validate_password_strength(password: str) -> Optional[str]:
    """Return an error reason if password fails baseline complexity rules, else None."""
    if not password or len(password) < 8:
        return "Password must be at least 8 characters long"
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        return "Password must include both letters and at least one digit"
    return None


_FORMULA_NUM_RE = re.compile(r"^-\d+(\.\d+)?$")


def sanitize_csv_cell(value: Any) -> Any:
    """Neutralizes CSV/Excel formula injection (=, +, -, @, tab, CR) on string cells."""
    if not isinstance(value, str) or not value:
        return value
    if value[0] in ("=", "+", "-", "@", "\t", "\r") and not _FORMULA_NUM_RE.match(value):
        return f"'{value}"
    return value


def _prepare_bcrypt_input(password: str) -> bytes:
    """SHA-256 pre-hashes passwords exceeding bcrypt's 72-byte limit without silent truncation."""
    raw = password.encode("utf-8")
    if len(raw) <= 72:
        return raw
    digest = hashlib.sha256(raw).digest()
    return base64.b64encode(digest)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify plain password against stored bcrypt or pre-hashed bcrypt credentials."""
    try:
        raw = plain_password.encode("utf-8")
        if hashed_password.startswith(_LONG_PW_PREFIX):
            actual_hash = hashed_password[len(_LONG_PW_PREFIX) :]
            candidate = base64.b64encode(hashlib.sha256(raw).digest())
        else:
            if len(raw) > 72:
                return False
            actual_hash = hashed_password
            candidate = raw
        return bcrypt.checkpw(candidate, actual_hash.encode("utf-8"))
    except Exception:
        return False


def verify_password_dummy() -> None:
    """Runs a dummy bcrypt check to mask non-existent account timing differences."""
    try:
        bcrypt.checkpw(b"dummy-timing-check", _DUMMY_BCRYPT_HASH.encode("utf-8"))
    except Exception:
        pass


def get_password_hash(password: str) -> str:
    """Compute bcrypt hash (with SHA-256 pre-hashing if password exceeds 72 UTF-8 bytes)."""
    raw = password.encode("utf-8")
    salt = bcrypt.gensalt(rounds=settings.BCRYPT_ROUNDS)
    if len(raw) > 72:
        prehashed = _prepare_bcrypt_input(password)
        return _LONG_PW_PREFIX + bcrypt.hashpw(prehashed, salt).decode("utf-8")
    return bcrypt.hashpw(raw, salt).decode("utf-8")


def _build_token_claims(subject: Union[str, Any], token_type: str, expire: datetime) -> Dict[str, Any]:
    now = datetime.now(timezone.utc)
    return {
        "exp": expire,
        "iat": now,
        "nbf": now,
        "iss": settings.JWT_ISSUER,
        "aud": settings.JWT_AUDIENCE,
        "sub": str(subject),
        "type": token_type,
        "jti": uuid.uuid4().hex,
    }


def create_access_token(
    subject: Union[str, Any], expires_delta: Optional[timedelta] = None
) -> str:
    """Generate a signed JWT access token."""
    expire = (
        datetime.now(timezone.utc) + expires_delta
        if expires_delta
        else datetime.now(timezone.utc) + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    to_encode = _build_token_claims(subject, "access", expire)
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def create_refresh_token(
    subject: Union[str, Any], expires_delta: Optional[timedelta] = None
) -> str:
    """Generate a long-lived signed JWT refresh token (7 days default, FR-01.2)."""
    expire = (
        datetime.now(timezone.utc) + expires_delta
        if expires_delta
        else datetime.now(timezone.utc) + timedelta(days=7)
    )
    to_encode = _build_token_claims(subject, "refresh", expire)
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def create_password_reset_token(email: str, expires_minutes: int = 30) -> str:
    """Generate a short-lived signed JWT token scoped strictly to password resets."""
    expire = datetime.now(timezone.utc) + timedelta(minutes=expires_minutes)
    to_encode = _build_token_claims(email.strip().lower(), "password_reset", expire)
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def verify_password_reset_token(token: str) -> Optional[str]:
    """Validate password reset JWT and return normalized email subject if valid and unrevoked."""
    try:
        payload = decode_jwt_token(token, expected_type="password_reset")
        if is_token_revoked(payload.get("jti")):
            return None
        subject = payload.get("sub")
        return str(subject).strip().lower() if subject else None
    except Exception:
        return None
