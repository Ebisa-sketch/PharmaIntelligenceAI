from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
import re
import threading
import time
from typing import Any, Deque, Dict, Optional, Union
import uuid
import bcrypt
from jose import jwt
from app.core.config import settings

_REVOKED_LOCK = threading.Lock()
_REVOKED_JTIS: Dict[str, float] = {}

_RATE_LOCK = threading.Lock()
_ATTEMPT_WINDOWS: Dict[str, Deque[float]] = defaultdict(deque)


def _prune_revoked_locked(now: float) -> None:
    expired = [jti for jti, exp_ts in _REVOKED_JTIS.items() if exp_ts <= now]
    for jti in expired:
        _REVOKED_JTIS.pop(jti, None)


def revoke_token(token: Optional[str]) -> None:
    """Decode JWT (ignoring expiry) and record its JTI as revoked until expiration."""
    if not token:
        return
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.ALGORITHM],
            options={"verify_exp": False},
        )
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


def create_access_token(
    subject: Union[str, Any], expires_delta: Optional[timedelta] = None
) -> str:
    """Generate a signed JWT access token."""
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(
            minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES
        )
    to_encode = {
        "exp": expire,
        "sub": str(subject),
        "type": "access",
        "jti": uuid.uuid4().hex,
    }
    encoded_jwt = jwt.encode(
        to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM
    )
    return encoded_jwt


def create_refresh_token(
    subject: Union[str, Any], expires_delta: Optional[timedelta] = None
) -> str:
    """Generate a long-lived signed JWT refresh token (7 days default, FR-01.2)."""
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(days=7)
    to_encode = {
        "exp": expire,
        "sub": str(subject),
        "type": "refresh",
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify plain password against hashed password."""
    try:
        pwd_bytes = plain_password.encode("utf-8")[:72]
        hashed_bytes = hashed_password.encode("utf-8")
        return bcrypt.checkpw(pwd_bytes, hashed_bytes)
    except Exception:
        return False


def get_password_hash(password: str) -> str:
    """Compute bcrypt hash of password (max 72 bytes)."""
    pwd_bytes = password.encode("utf-8")[:72]
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(pwd_bytes, salt).decode("utf-8")


def create_password_reset_token(email: str, expires_minutes: int = 30) -> str:
    """Generate a short-lived signed JWT token scoped strictly to password resets."""
    expire = datetime.now(timezone.utc) + timedelta(minutes=expires_minutes)
    to_encode = {
        "exp": expire,
        "sub": email.lower(),
        "type": "password_reset",
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def verify_password_reset_token(token: str) -> Optional[str]:
    """Validate password reset JWT and return normalized email subject if valid and unrevoked."""
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        if payload.get("type") != "password_reset":
            return None
        if is_token_revoked(payload.get("jti")):
            return None
        subject = payload.get("sub")
        return str(subject).lower() if subject else None
    except Exception:
        return None
