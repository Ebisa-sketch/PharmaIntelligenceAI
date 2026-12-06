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


def revoke_token(token: Optional[str]) -> None:
    """Decode JWT (ignoring expiry) and record its JTI as revoked until expiration."""
    if not token:
        return
    try:
        payload = decode_jwt_token(token, verify_exp=False)
        jti = payload.get("jti")
        if not jti:
            return
        exp = payload.get("exp")
        exp_ts = float(exp) if exp is not None else time.time() + 86400.0
        with _REVOKED_LOCK:
            _prune_revoked_locked(time.time())
            _REVOKED_JTIS[str(jti)] = exp_ts
    except Exception:
        return


def is_token_revoked(jti: Optional[str]) -> bool:
    """Return True if a token's JTI has been explicitly revoked."""
    if not jti:
        return False
    now = time.time()
    with _REVOKED_LOCK:
        _prune_revoked_locked(now)
        return str(jti) in _REVOKED_JTIS


def revoke_user_sessions(user_id: int) -> None:
    """Invalidate all tokens previously issued for user_id (e.g., on password reset/deactivation)."""
    with _REVOKED_LOCK:
        _USER_SESSION_CUTOFFS[int(user_id)] = time.time()


def is_user_session_invalidated(user_id: int, issued_at: Any) -> bool:
    """Return True if token was issued at or before the user's last session invalidation cutoff."""
    if issued_at is None:
        return True
    with _REVOKED_LOCK:
        cutoff = _USER_SESSION_CUTOFFS.get(int(user_id))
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
