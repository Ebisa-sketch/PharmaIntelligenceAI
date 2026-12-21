# PharmaIntelligenceAI — Security Audit

This document details security findings verified and resolved in **PharmaIntelligenceAI** across authentication, session management, rate limiting, authorization/tenancy, and transport security.

---

## Findings

### SEC-01: Non-Atomic Rate Limit Check and Failure Recording
- **Finding ID:** SEC-01
- **Severity:** High
- **File and function affected:** `backend/app/core/security.py` -> `AuthRateLimiter.check_and_consume()`, `backend/app/main.py` -> HTTP rate-limit middleware
- **Actual evidence:** Calling `is_allowed()` followed by `record_failure()` in separate operations created a TOCTOU race condition under concurrent requests.
- **Why it matters:** Attackers sending parallel login or API bursts could exceed `max_attempts` before the counter updated.
- **Recommended correction:** Use an atomic Redis Lua script (`_REDIS_CHECK_AND_CONSUME_LUA`) in `check_and_consume()`, synchronize non-production fallback with `_RATE_LOCK`, and fail closed `(False, 5)` when Redis is unavailable in production (`REDIS_FAIL_CLOSED=True`).
- **Test required:** `test_atomic_check_and_consume_redis_lua` and `test_redis_rate_limiter_fail_closed_in_prod_atomic_lua_and_concurrency`.
- **Verification result:** Passed in `pytest tests -v` (12 concurrent threads against `_AtomicFakeRedis` allowed exactly 5 and blocked 7; broken Redis in production returned `(False, 5)`).
- **Status:** COMPLETE

### SEC-02: Frontend Session Restoration Without Backend Token Validation
- **Finding ID:** SEC-02
- **Severity:** High
- **File and function affected:** `frontend/src/context/AuthContext.tsx` -> `AuthProvider` `useEffect` (`restoreSession`)
- **Actual evidence:** Session restoration on mount must verify stored JWTs with the backend rather than trusting `localStorage` metadata alone.
- **Why it matters:** Prevents revoked/expired tokens or offline demo tokens from rendering authenticated dashboard state.
- **Recommended correction:** Call `authApi.getCurrentUser()` (`GET /api/v1/auth/me`) on mount, block `isOfflineDemoToken(storedToken)` when `NEXT_PUBLIC_APP_ENV === 'production'`, and clear storage via `removeStoredToken()` on error.
- **Test required:** `Frontend AuthContext: validates stored session against /auth/me on mount` in `frontend/tests/unit/client_integration.test.mjs`.
- **Verification result:** Passed (`pnpm test` 9/9 passed; `pnpm build` succeeded in production mode).
- **Status:** COMPLETE

### SEC-03: Persistent JWT Revocation & Cross-Worker Session Invalidation
- **Finding ID:** SEC-03
- **Severity:** Critical
- **File and function affected:** `backend/app/core/security.py`, `backend/app/api/v1/endpoints/auth.py`, `backend/app/models/auth_persistence.py` (`RevokedToken`, `UserSessionRevocation`)
- **Actual evidence:** Logout and password-change/revocation events persist token `jti` and user `revoked_before` timestamps in PostgreSQL/SQLAlchemy, and revocation checks fail closed on database errors.
- **Why it matters:** Multi-worker Uvicorn deployments cannot rely on process-local memory for token revocation.
- **Recommended correction:** Maintain DB-backed revocation tables with fail-closed error handling.
- **Test required:** `test_db_persisted_revocation_and_session_cutoff_across_workers` and `test_jwt_revocation_and_session_invalidation_fail_closed_and_cross_worker`.
- **Verification result:** Passed in `pytest tests -v`.
- **Status:** COMPLETE

### SEC-04: Production Default / Placeholder Admin Credential Rejection
- **Finding ID:** SEC-04
- **Severity:** Critical
- **File and function affected:** `backend/app/core/config.py`, `backend/app/database/bootstrap.py`, `docker-compose.yml`
- **Actual evidence:** `config.py` and `bootstrap.py` reject default, weak, or example placeholder `SECRET_KEY` and `INITIAL_ADMIN_PASSWORD` values when `ENVIRONMENT=production`.
- **Why it matters:** Prevents shipping production containers with predictable administrator credentials.
- **Recommended correction:** Supply strong unique `SECRET_KEY` and `INITIAL_ADMIN_PASSWORD` via deployment secrets/environment.
- **Test required:** `test_production_security_guard_rejects_insecure_defaults`, `test_production_security_rejects_example_placeholders`, `test_production_security_rejects_default_and_weak_admin_credentials`.
- **Verification result:** All 3 tests passed in `pytest tests -v`.
- **Status:** COMPLETE

### SEC-05: Multi-Facility & Regional Data Isolation (IDOR Prevention)
- **Finding ID:** SEC-05
- **Severity:** Critical
- **File and function affected:** `backend/app/api/v1/endpoints/redistribution.py`, `backend/app/services/redistribution_service.py`, `backend/app/core/permissions.py`
- **Actual evidence:** Service-layer and route-layer scope checks enforce facility and regional boundaries for `pharmacy_manager`, `regional_manager`, `inventory_manager`, `auditor`, and `admin`.
- **Why it matters:** Prevents cross-facility inventory/redistribution access or unauthorized global optimization via parameter manipulation.
- **Recommended correction:** Enforce authorization in service methods as well as FastAPI dependencies.
- **Test required:** `test_regional_isolation_and_service_authorization`, `test_facility_manager_cross_tenant_access_control`, `test_facility_permissions_and_role_separation_boundaries`.
- **Verification result:** All passed in `pytest tests -v`.
- **Status:** COMPLETE

### SEC-06: Production HTTPS / TLS Termination
- **Finding ID:** SEC-06
- **Severity:** Medium
- **File and function affected:** `deployment/nginx/tls.conf`, `deployment/nginx/default.conf`, `deployment/README.md`
- **Actual evidence:** Added `deployment/nginx/tls.conf` supporting TLS 1.2/1.3, HTTP->HTTPS 301 redirect, HSTS (`max-age=31536000; includeSubDomains`), and `X-Forwarded-Proto https`.
- **Why it matters:** Protects JWT bearer tokens, `Secure` HttpOnly refresh cookies, and patient/facility supply-chain data in transit.
- **Recommended correction:** Mount CA-signed PEM certificates (`/etc/nginx/certs/fullchain.pem`, `/etc/nginx/certs/privkey.pem`) and `tls.conf` in production, or terminate TLS at an upstream CDN/load balancer.
- **Test required:** Nginx config verification & certificate provisioning in target environment.
- **Verification result:** `tls.conf` created and documented; live CA certificate provisioning is environment-dependent.
- **Status:** COMPLETE (Template Ready; Certs External)
