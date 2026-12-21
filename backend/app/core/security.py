import base64
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
import hashlib
import ipaddress
import logging
import re
import threading
import time
from typing import Any, Deque, Dict, Optional, Sequence, Union
import uuid
import bcrypt
import jwt
from jwt.exceptions import PyJWTError as JWTError
from app.core.config import settings

logger = logging.getLogger("pharmaintelligence.security")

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
    required_claims = ["sub", "iat"]
    if verify_exp:
        required_claims.append("exp")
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
            "require": required_claims,
        },
    )
    if expected_type is not None and payload.get("type") != expected_type:
        raise JWTError(f"Unexpected token type '{payload.get('type')}'")
    return payload


def revoke_token(token: Optional[str], db: Optional[Any] = None) -> None:
    """
    Decode JWT (ignoring expiry) and record its JTI as revoked in memory and persistent DB.
    Raises RuntimeError if persistent DB revocation fails so multi-worker revocation cannot silently degrade.
    """
    if not token:
        return
    try:
        payload = decode_jwt_token(token, verify_exp=False)
    except JWTError:
        return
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
        try:
            from sqlalchemy import delete, select
            from sqlalchemy.exc import IntegrityError
            from app.models.auth_persistence import RevokedToken

            now_dt = datetime.fromtimestamp(now_ts, tz=timezone.utc)
            exp_dt = datetime.fromtimestamp(exp_ts, tz=timezone.utc)
            db.execute(delete(RevokedToken).where(RevokedToken.expires_at <= now_dt))
            existing = db.scalars(select(RevokedToken).where(RevokedToken.jti == jti_str)).first()
            if not existing:
                db.add(RevokedToken(jti=jti_str, expires_at=exp_dt, revoked_at=now_dt))
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
                still_missing = (
                    db.scalars(select(RevokedToken).where(RevokedToken.jti == jti_str)).first() is None
                )
                if still_missing:
                    raise
        except Exception as exc:
            try:
                db.rollback()
            except Exception:
                pass
            logger.error("Failed to persist token revocation (error_type=%s)", type(exc).__name__)
            raise RuntimeError("Failed to persist token revocation.") from exc


def is_token_revoked(jti: Optional[str], db: Optional[Any] = None) -> bool:
    """
    Return True if a token's JTI has been explicitly revoked in memory or persisted store.
    Fails closed (returns True) if the persistent revocation check raises a database error.
    """
    if not jti:
        return True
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
        except Exception as exc:
            logger.error("Token revocation check failed; failing closed (error_type=%s)", type(exc).__name__)
            return True
    return False


def revoke_user_sessions(user_id: int, db: Optional[Any] = None) -> None:
    """
    Invalidate all tokens previously issued for user_id across memory and persistent DB.
    Raises RuntimeError if persistent DB update fails.
    """
    now_ts = time.time()
    uid = int(user_id)
    with _REVOKED_LOCK:
        prev = _USER_SESSION_CUTOFFS.get(uid)
        effective_ts = max(now_ts, prev) if prev is not None else now_ts
        _USER_SESSION_CUTOFFS[uid] = effective_ts
    if db is not None:
        try:
            from app.models.auth_persistence import UserSessionRevocation

            cutoff_dt = datetime.fromtimestamp(effective_ts, tz=timezone.utc)
            row = db.get(UserSessionRevocation, uid)
            if row is None:
                db.add(UserSessionRevocation(user_id=uid, revoked_before=cutoff_dt))
            else:
                existing_ts = _to_epoch(row.revoked_before)
                row.revoked_before = datetime.fromtimestamp(max(effective_ts, existing_ts), tz=timezone.utc)
            db.commit()
        except Exception as exc:
            try:
                db.rollback()
            except Exception:
                pass
            logger.error("Failed to persist session invalidation (error_type=%s)", type(exc).__name__)
            raise RuntimeError("Failed to persist session invalidation.") from exc


def is_user_session_invalidated(
    user_id: int, issued_at: Any, db: Optional[Any] = None
) -> bool:
    """
    Return True if token was issued before the user's last session invalidation cutoff.
    Fails closed (returns True) if the persistent session check raises a database error.
    """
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
        except Exception as exc:
            logger.error("Session invalidation check failed; failing closed (error_type=%s)", type(exc).__name__)
            return True
    if cutoff is None:
        return False
    return float(issued_at) < cutoff


def _parse_trusted_networks(proxies: Sequence[str]) -> list:
    nets = []
    for item in proxies:
        try:
            nets.append(ipaddress.ip_network(item.strip(), strict=False))
        except ValueError:
            continue
    return nets


def is_trusted_proxy_ip(ip_str: Optional[str]) -> bool:
    if not ip_str:
        return False
    cleaned = ip_str.strip()
    if settings.ENVIRONMENT.lower() == "testing" and cleaned == "testclient":
        return True
    try:
        ip_obj = ipaddress.ip_address(cleaned)
    except ValueError:
        return False
    return any(ip_obj in net for net in _parse_trusted_networks(settings.TRUSTED_PROXIES))


def extract_client_ip(request: Optional[Any]) -> Optional[str]:
    """
    Safely extract client IP by trusting X-Forwarded-For only when the immediate TCP peer
    is in TRUSTED_PROXIES, walking right-to-left past trusted proxy hops.
    """
    if request is None:
        return None
    peer_host = request.client.host if getattr(request, "client", None) else None
    headers = getattr(request, "headers", None)
    forwarded = headers.get("x-forwarded-for") if headers else None

    if forwarded and is_trusted_proxy_ip(peer_host):
        hops = [h.strip() for h in forwarded.split(",") if h.strip()]
        for hop in reversed(hops):
            try:
                ip_obj = ipaddress.ip_address(hop)
            except ValueError:
                return peer_host
            if not is_trusted_proxy_ip(str(ip_obj)):
                return str(ip_obj)
    return peer_host


_REDIS_RECORD_LUA = """
local current = redis.call('INCR', KEYS[1])
if current == 1 then
    redis.call('EXPIRE', KEYS[1], tonumber(ARGV[1]))
end
local ttl = redis.call('TTL', KEYS[1])
return {current, ttl}
"""

_REDIS_CHECK_LUA = """
local raw = redis.call('GET', KEYS[1])
local count = raw and tonumber(raw) or 0
local limit = tonumber(ARGV[1])
if count >= limit then
    local ttl = redis.call('TTL', KEYS[1])
    if ttl < 1 then ttl = tonumber(ARGV[2]) end
    return {0, ttl}
end
return {1, 0}
"""

_REDIS_CHECK_AND_CONSUME_LUA = """
local raw = redis.call('GET', KEYS[1])
local count = raw and tonumber(raw) or 0
local limit = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
if count >= limit then
    local ttl = redis.call('TTL', KEYS[1])
    if ttl < 1 then ttl = window end
    return {0, ttl}
end
local updated = redis.call('INCR', KEYS[1])
if updated == 1 then
    redis.call('EXPIRE', KEYS[1], window)
end
return {1, 0}
"""


class AuthRateLimiter:
    """
    Thread-safe rate limiter backed by atomic Redis Lua scripts in multi-worker production.
    - Production policy: fails closed (denies requests with retry_after=5) when Redis is unavailable
      and REDIS_FAIL_CLOSED is True, rather than silently falling back to independent per-worker memory.
    - Non-production (development/testing): falls back to thread-safe in-memory sliding window.
    """

    def __init__(
        self,
        max_attempts: int = 15,
        window_seconds: int = 300,
        prefix: str = "rl",
        enforce_in_testing: bool = False,
    ):
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self.prefix = prefix
        self.enforce_in_testing = enforce_in_testing
        self._redis_client: Optional[Any] = None
        self._next_redis_retry_ts: float = 0.0

    def _is_production(self) -> bool:
        return settings.ENVIRONMENT.lower() == "production"

    def _get_redis(self) -> Optional[Any]:
        if settings.ENVIRONMENT.lower() == "testing":
            return None
        if self._redis_client is not None:
            return self._redis_client
        now = time.time()
        if now < self._next_redis_retry_ts:
            return None
        redis_url = settings.REDIS_URL.strip() if settings.REDIS_URL else ""
        if not redis_url and settings.REDIS_HOST:
            redis_url = f"redis://{settings.REDIS_HOST}:{settings.REDIS_PORT}/0"
        if not redis_url:
            return None
        try:
            import redis

            client = redis.Redis.from_url(
                redis_url,
                socket_connect_timeout=0.5,
                socket_timeout=0.5,
                decode_responses=True,
            )
            client.ping()
            self._redis_client = client
            return client
        except Exception as exc:
            self._redis_client = None
            self._next_redis_retry_ts = now + 5.0
            logger.warning(
                "Redis unavailable for rate limiter '%s' (error_type=%s)",
                self.prefix,
                type(exc).__name__,
            )
            return None

    def _handle_redis_outage_is_allowed(self) -> tuple[bool, int]:
        if self._is_production() and settings.REDIS_FAIL_CLOSED:
            logger.error(
                "Production rate limiter '%s' failing closed because Redis is unavailable.",
                self.prefix,
            )
            return False, 5
        return True, 0

    def is_allowed(self, key: str, max_attempts: Optional[int] = None) -> tuple[bool, int]:
        """Checks current attempt count atomically; returns (allowed, retry_after_sec)."""
        if not settings.RATE_LIMIT_ENABLED:
            return True, 0
        if (
            settings.ENVIRONMENT.lower() == "testing"
            and max_attempts is None
            and not self.enforce_in_testing
        ):
            return True, 0
        limit = max_attempts or self.max_attempts
        scoped_key = f"{self.prefix}:{key}"
        redis_client = self._get_redis()
        if redis_client is not None:
            try:
                rkey = f"pharma:{scoped_key}"
                res = redis_client.eval(_REDIS_CHECK_LUA, 1, rkey, limit, self.window_seconds)
                return bool(int(res[0])), max(0, int(res[1]))
            except Exception as exc:
                self._redis_client = None
                self._next_redis_retry_ts = time.time() + 5.0
                logger.warning(
                    "Redis check failed for '%s' (error_type=%s)",
                    self.prefix,
                    type(exc).__name__,
                )
                if self._is_production():
                    return self._handle_redis_outage_is_allowed()
        elif self._is_production():
            return self._handle_redis_outage_is_allowed()

        now = time.time()
        cutoff = now - self.window_seconds
        with _RATE_LOCK:
            q = _ATTEMPT_WINDOWS[scoped_key]
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= limit:
                retry_after = max(1, int(q[0] + self.window_seconds - now))
                return False, retry_after
            return True, 0

    def record_failure(self, key: str) -> None:
        scoped_key = f"{self.prefix}:{key}"
        redis_client = self._get_redis()
        if redis_client is not None:
            try:
                rkey = f"pharma:{scoped_key}"
                redis_client.eval(_REDIS_RECORD_LUA, 1, rkey, self.window_seconds)
                return
            except Exception as exc:
                self._redis_client = None
                self._next_redis_retry_ts = time.time() + 5.0
                logger.warning(
                    "Redis record_failure failed for '%s' (error_type=%s)",
                    self.prefix,
                    type(exc).__name__,
                )
                if self._is_production():
                    if settings.REDIS_FAIL_CLOSED:
                        raise RuntimeError("Rate limiter Redis backend unavailable.") from exc
                    return
        elif self._is_production():
            if settings.REDIS_FAIL_CLOSED:
                logger.error(
                    "Production rate limiter '%s' cannot record failure: Redis unavailable.",
                    self.prefix,
                )
            return

        now = time.time()
        cutoff = now - self.window_seconds
        with _RATE_LOCK:
            q = _ATTEMPT_WINDOWS[scoped_key]
            while q and q[0] <= cutoff:
                q.popleft()
            q.append(now)

    def check_and_consume(self, key: str, max_attempts: Optional[int] = None) -> tuple[bool, int]:
        """Atomically checks allowance and consumes 1 token if permitted."""
        if not settings.RATE_LIMIT_ENABLED:
            return True, 0
        if (
            settings.ENVIRONMENT.lower() == "testing"
            and max_attempts is None
            and not self.enforce_in_testing
        ):
            return True, 0
        limit = max_attempts or self.max_attempts
        scoped_key = f"{self.prefix}:{key}"
        redis_client = self._get_redis()
        if redis_client is not None:
            try:
                rkey = f"pharma:{scoped_key}"
                res = redis_client.eval(
                    _REDIS_CHECK_AND_CONSUME_LUA, 1, rkey, limit, self.window_seconds
                )
                return bool(int(res[0])), max(0, int(res[1]))
            except Exception as exc:
                self._redis_client = None
                self._next_redis_retry_ts = time.time() + 5.0
                logger.warning(
                    "Redis check_and_consume failed for '%s' (error_type=%s)",
                    self.prefix,
                    type(exc).__name__,
                )
                if self._is_production():
                    return self._handle_redis_outage_is_allowed()
        elif self._is_production():
            return self._handle_redis_outage_is_allowed()

        now = time.time()
        cutoff = now - self.window_seconds
        with _RATE_LOCK:
            q = _ATTEMPT_WINDOWS[scoped_key]
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= limit:
                retry_after = max(1, int(q[0] + self.window_seconds - now))
                return False, retry_after
            q.append(now)
            return True, 0

    def reset(self, key: str) -> None:
        scoped_key = f"{self.prefix}:{key}"
        redis_client = self._get_redis()
        if redis_client is not None:
            try:
                redis_client.delete(f"pharma:{scoped_key}")
            except Exception as exc:
                self._redis_client = None
                self._next_redis_retry_ts = time.time() + 5.0
                logger.warning(
                    "Redis reset failed for '%s' (error_type=%s)",
                    self.prefix,
                    type(exc).__name__,
                )
        with _RATE_LOCK:
            _ATTEMPT_WINDOWS.pop(scoped_key, None)


auth_rate_limiter = AuthRateLimiter(
    max_attempts=settings.AUTH_RATE_LIMIT_MAX_ATTEMPTS,
    window_seconds=settings.AUTH_RATE_LIMIT_WINDOW_SECONDS,
    prefix="auth",
)
account_lockout_limiter = AuthRateLimiter(
    max_attempts=settings.ACCOUNT_LOCKOUT_MAX_ATTEMPTS,
    window_seconds=settings.ACCOUNT_LOCKOUT_WINDOW_SECONDS,
    prefix="lockout",
    enforce_in_testing=True,
)
api_rate_limiter = AuthRateLimiter(
    max_attempts=settings.API_RATE_LIMIT_PER_MINUTE,
    window_seconds=60,
    prefix="api",
)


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
