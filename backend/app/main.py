from contextlib import asynccontextmanager
from datetime import datetime, timezone
import threading
import time
from fastapi import FastAPI, Response, status
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select

from app.core.config import settings
from app.core.exceptions import (
    ConcurrentModificationException,
    DataQualityValidationError,
    DuplicateEntityException,
    EntityNotFoundException,
    ForbiddenActionException,
    OptimizationInfeasibleException,
    PharmaIntelligenceException,
    UnauthorizedActionException,
)
from app.core.logging import setup_logging, logger
from app.core.security import api_rate_limiter, extract_client_ip
from app.database.connection import check_database_connection, engine, SessionLocal
from app.database.base import Base
from app.database.session import get_db
from app.database.bootstrap import bootstrap_initial_data
import app.models  # Ensures all ORM models are registered with Base metadata
from app.api.v1.router import api_router
from fastapi import Depends, FastAPI, Response, status
from sqlalchemy.orm import Session


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup actions
    setup_logging()
    settings.validate_production_security()
    logger.info("Initializing %s Backend Services...", settings.PROJECT_NAME)
    is_healthy, msg = check_database_connection()
    if settings.ENVIRONMENT.lower() == "production":
        if not is_healthy:
            logger.warning("Database not connected during production startup (%s).", msg)
    elif is_healthy:
        try:
            Base.metadata.create_all(bind=engine)
            if settings.DATABASE_URL.startswith("sqlite"):
                from sqlalchemy import inspect, text

                inspector = inspect(engine)
                with engine.begin() as conn:
                    fac_cols = {c["name"] for c in inspector.get_columns("facilities")}
                    if "has_cold_chain" not in fac_cols:
                        conn.execute(
                            text("ALTER TABLE facilities ADD COLUMN has_cold_chain BOOLEAN NOT NULL DEFAULT 1")
                        )
                    med_cols = {c["name"] for c in inspector.get_columns("medicines")}
                    if "storage_requirement" not in med_cols:
                        conn.execute(
                            text(
                                "ALTER TABLE medicines ADD COLUMN storage_requirement VARCHAR(50) NOT NULL DEFAULT 'Ambient'"
                            )
                        )
            logger.info("Database schemas verified/created.")
            if settings.AUTO_BOOTSTRAP_DB and settings.ENVIRONMENT.lower() != "testing":
                db = SessionLocal()
                try:
                    summary = bootstrap_initial_data(db)
                    if summary["users_created"] > 0 or summary["roles_created"] > 0:
                        logger.info("Bootstrap initialization summary: %s", summary)
                finally:
                    db.close()
        except Exception as e:
            logger.warning("Database schema verification failed: %s", e)
    else:
        logger.warning("Database not connected during startup (%s); schema migration skipped.", msg)
    yield
    # Shutdown actions
    logger.info("Shutting down %s Backend Services.", settings.PROJECT_NAME)


_is_prod = settings.ENVIRONMENT.lower() == "production"

app = FastAPI(
    title=settings.PROJECT_NAME,
    description="Explainable AI Decision-Support Platform for Pharmaceutical Stockout Risk, Expiry Prevention, and Inventory Redistribution in Ethiopian Healthcare Facilities.",
    version=settings.VERSION,
    openapi_url=None if _is_prod else f"{settings.API_V1_STR}/openapi.json",
    docs_url=None if _is_prod else f"{settings.API_V1_STR}/docs",
    redoc_url=None if _is_prod else f"{settings.API_V1_STR}/redoc",
    lifespan=lifespan,
)


def _register_domain_exception_handlers(fastapi_app: FastAPI) -> None:
    mappings = (
        (EntityNotFoundException, status.HTTP_404_NOT_FOUND),
        (DuplicateEntityException, status.HTTP_409_CONFLICT),
        (ConcurrentModificationException, status.HTTP_409_CONFLICT),
        (ForbiddenActionException, status.HTTP_403_FORBIDDEN),
        (UnauthorizedActionException, status.HTTP_409_CONFLICT),
        (DataQualityValidationError, status.HTTP_400_BAD_REQUEST),
        (OptimizationInfeasibleException, status.HTTP_422_UNPROCESSABLE_CONTENT),
        (PharmaIntelligenceException, status.HTTP_400_BAD_REQUEST),
    )
    for exc_cls, http_status in mappings:
        @fastapi_app.exception_handler(exc_cls)
        async def _domain_exc_handler(request, exc: PharmaIntelligenceException, code: int = http_status):
            return JSONResponse(status_code=code, content={"detail": exc.message, "details": exc.details})

    @fastapi_app.exception_handler(Exception)
    async def _unhandled_exc_handler(request, exc: Exception):
        logger.exception("Unhandled server exception on %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "Internal server error"},
        )


_register_domain_exception_handlers(app)


_METRICS_LOCK = threading.Lock()
_HTTP_REQUESTS_TOTAL = 0
_HTTP_ERRORS_5XX_TOTAL = 0
_HTTP_LATENCY_SECONDS_SUM = 0.0
_APP_START_TS = time.time()


@app.middleware("http")
async def add_security_headers(request, call_next):
    global _HTTP_REQUESTS_TOTAL, _HTTP_ERRORS_5XX_TOTAL, _HTTP_LATENCY_SECONDS_SUM
    started = time.perf_counter()

    # Enforce per-IP sliding-window rate limit on API routes (NFR-01.4)
    if request.url.path.startswith(settings.API_V1_STR) and not request.url.path.startswith(f"{settings.API_V1_STR}/health"):
        client_host = extract_client_ip(request) or "local"
        allowed, retry_after = api_rate_limiter.is_allowed(f"api:{client_host}")
        if not allowed:
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={"detail": "Rate limit exceeded. Please retry shortly."},
                headers={"Retry-After": str(retry_after)},
            )
        if settings.ENVIRONMENT.lower() != "testing":
            try:
                api_rate_limiter.record_failure(f"api:{client_host}")
            except RuntimeError:
                return JSONResponse(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    content={"detail": "Rate limiting service temporarily unavailable. Please retry shortly."},
                    headers={"Retry-After": "5"},
                )

    response = await call_next(request)
    elapsed = max(0.0, time.perf_counter() - started)
    if request.url.path != "/metrics":
        with _METRICS_LOCK:
            _HTTP_REQUESTS_TOTAL += 1
            _HTTP_LATENCY_SECONDS_SUM += elapsed
            if response.status_code >= 500:
                _HTTP_ERRORS_5XX_TOTAL += 1
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if request.url.path.startswith(f"{settings.API_V1_STR}/auth"):
        response.headers.setdefault("Cache-Control", "no-store")
    if _is_prod:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return response


# Set up CORS middleware
if settings.BACKEND_CORS_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.BACKEND_CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Accept", "X-Requested-With"],
    )

# Include API v1 Router
app.include_router(api_router, prefix=settings.API_V1_STR)


@app.get("/health", tags=["Health"], summary="Liveness check")
def liveness_check():
    """Quick liveness probe for orchestrators and load balancers."""
    return {
        "status": "healthy",
        "service": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "environment": settings.ENVIRONMENT,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@app.get(f"{settings.API_V1_STR}/health", tags=["Health"], summary="Comprehensive readiness check")
def readiness_check():
    """Readiness probe that checks database connectivity and core services."""
    db_healthy, db_message = check_database_connection()
    db_type = "sqlite" if settings.DATABASE_URL.startswith("sqlite") else "postgresql"

    payload = {
        "status": "healthy" if db_healthy else "degraded",
        "service": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "environment": settings.ENVIRONMENT,
        "database": {
            "status": "connected" if db_healthy else "disconnected",
            "type": db_type,
            "message": db_message,
        },
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

    if not db_healthy:
        return JSONResponse(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, content=payload)
    return payload


@app.get("/metrics", tags=["Observability"], summary="Prometheus operational metrics")
def prometheus_metrics(db: Session = Depends(get_db)):
    """Exposes process, HTTP, and supply-chain operational gauges in Prometheus text format."""
    db_healthy = False
    active_facilities = 0
    stockout_items = 0
    active_batches = 0
    pending_transfers = 0

    try:
        db.execute(select(1))
        db_healthy = True
        from app.models.batch import Batch
        from app.models.facility import Facility
        from app.models.inventory import Inventory
        from app.models.recommendation import RedistributionRecommendation

        active_facilities = int(
            db.scalar(select(func.count(Facility.id)).where(Facility.is_active == True)) or 0
        )
        stockout_items = int(
            db.scalar(select(func.count(Inventory.id)).where(Inventory.stock_status == "Stockout")) or 0
        )
        active_batches = int(
            db.scalar(select(func.count(Batch.id)).where(Batch.status == "Active")) or 0
        )
        pending_transfers = int(
            db.scalar(
                select(func.count(RedistributionRecommendation.id)).where(
                    RedistributionRecommendation.status == "Pending"
                )
            )
            or 0
        )
    except Exception:
        db_healthy = False

    with _METRICS_LOCK:
        req_total = _HTTP_REQUESTS_TOTAL
        err_total = _HTTP_ERRORS_5XX_TOTAL
        lat_sum = _HTTP_LATENCY_SECONDS_SUM

    uptime = max(0.0, time.time() - _APP_START_TS)
    lines = [
        "# HELP pharmaintelligence_http_requests_total Total non-metrics HTTP requests served",
        "# TYPE pharmaintelligence_http_requests_total counter",
        f"pharmaintelligence_http_requests_total {req_total}",
        "# HELP pharmaintelligence_http_requests_5xx_total Total HTTP 5xx responses returned",
        "# TYPE pharmaintelligence_http_requests_5xx_total counter",
        f"pharmaintelligence_http_requests_5xx_total {err_total}",
        "# HELP pharmaintelligence_http_request_duration_seconds_sum Cumulative HTTP request duration in seconds",
        "# TYPE pharmaintelligence_http_request_duration_seconds_sum counter",
        f"pharmaintelligence_http_request_duration_seconds_sum {lat_sum:.6f}",
        "# HELP pharmaintelligence_process_uptime_seconds Backend process uptime in seconds",
        "# TYPE pharmaintelligence_process_uptime_seconds gauge",
        f"pharmaintelligence_process_uptime_seconds {uptime:.2f}",
        "# HELP pharmaintelligence_db_up Database connectivity status (1=up, 0=down)",
        "# TYPE pharmaintelligence_db_up gauge",
        f"pharmaintelligence_db_up {1 if db_healthy else 0}",
        "# HELP pharmaintelligence_active_facilities Active healthcare facilities tracked",
        "# TYPE pharmaintelligence_active_facilities gauge",
        f"pharmaintelligence_active_facilities {active_facilities}",
        "# HELP pharmaintelligence_stockout_items Inventory lines currently in Stockout status",
        "# TYPE pharmaintelligence_stockout_items gauge",
        f"pharmaintelligence_stockout_items {stockout_items}",
        "# HELP pharmaintelligence_active_batches Active non-expired monitored pharmaceutical batches",
        "# TYPE pharmaintelligence_active_batches gauge",
        f"pharmaintelligence_active_batches {active_batches}",
        "# HELP pharmaintelligence_pending_transfers Pending redistribution recommendations awaiting review",
        "# TYPE pharmaintelligence_pending_transfers gauge",
        f"pharmaintelligence_pending_transfers {pending_transfers}",
    ]
    return Response(content="\n".join(lines) + "\n", media_type="text/plain; version=0.0.4; charset=utf-8")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
