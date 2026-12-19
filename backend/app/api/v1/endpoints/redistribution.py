from datetime import datetime, timezone
import threading
from typing import Any, Dict, List, Optional
from uuid import uuid4
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from app.database.session import get_db
from app.services.redistribution_service import RedistributionService
from app.schemas.recommendation import (
    RedistributionOptimizationRun,
    RedistributionRequest,
    RedistributionResponse,
    RedistributionDetailResponse,
    RedistributionStatusUpdate,
    SimulationScenarioRequest,
    SimulationScenarioResponse,
)
from app.api.dependencies import (
    check_facility_access,
    get_client_ip,
    get_current_user,
    has_global_access,
    is_regional_manager,
    require_roles,
    resolve_scoped_facility_id,
)
from app.models.recommendation import RedistributionRecommendation
from app.models.user import User

router = APIRouter()

_OPT_JOBS_LOCK = threading.Lock()
_OPT_JOBS: Dict[str, Dict[str, Any]] = {}


def _run_optimization_job(
    bind: Any,
    job_id: str,
    params_dict: Dict[str, Any],
    user_id: int,
    ip_address: Optional[str],
) -> None:
    """Executes MILP optimization in a background thread using a fresh session."""
    SessionFactory = sessionmaker(autocommit=False, autoflush=False, bind=bind)
    bg_db = SessionFactory()
    try:
        actor = bg_db.get(User, user_id)
        params = RedistributionOptimizationRun(**params_dict)
        service = RedistributionService(bg_db)
        recs = service.optimize_and_generate_recommendations(
            params,
            user_id=user_id,
            ip_address=ip_address,
            actor=actor,
        )
        serialized = [r.model_dump(mode="json") for r in service.serialize_recommendations(recs)]
        with _OPT_JOBS_LOCK:
            if job_id in _OPT_JOBS:
                _OPT_JOBS[job_id].update(
                    {
                        "status": "Completed",
                        "recommendations_count": len(serialized),
                        "recommendations": serialized,
                        "completed_at": datetime.now(timezone.utc).isoformat(),
                    }
                )
    except Exception as exc:
        with _OPT_JOBS_LOCK:
            if job_id in _OPT_JOBS:
                _OPT_JOBS[job_id].update(
                    {
                        "status": "Failed",
                        "error_type": type(exc).__name__,
                        "error": str(exc),
                        "completed_at": datetime.now(timezone.utc).isoformat(),
                    }
                )
    finally:
        bg_db.close()


def _enforce_recommendation_facility_scope(
    db: Session, current_user: User, recommendation_id: int
) -> None:
    """Verify facility-bound and regional users can only inspect/act on transfers within their scope."""
    if has_global_access(current_user):
        return
    rec = db.get(RedistributionRecommendation, recommendation_id)
    if not rec:
        return
    if is_regional_manager(current_user):
        if not (
            check_facility_access(current_user, rec.source_facility_id, db=db)
            and check_facility_access(current_user, rec.target_facility_id, db=db)
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied: transfer recommendation involves facilities outside your region.",
            )
        return
    if current_user.facility_id not in (rec.source_facility_id, rec.target_facility_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: transfer recommendation belongs to external facilities.",
        )


@router.post("/optimize", response_model=List[RedistributionResponse], summary="Run MILP redistribution optimizer")
def run_optimization(
    params: RedistributionOptimizationRun,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["admin", "regional_manager"])),
):
    """
    Executes the Mixed-Integer Linear Programming (MILP) redistribution optimization:
    - Restricted to administrators (global/regional) and regional managers (own region only)
    - Protects donor safety stock thresholds
    - Identifies recipient stockout deficits and shelf-life viability
    """
    service = RedistributionService(db)
    recs = service.optimize_and_generate_recommendations(
        params,
        user_id=current_user.id,
        ip_address=get_client_ip(request),
        actor=current_user,
    )
    return service.serialize_recommendations(recs)


@router.post(
    "/optimize-async",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue MILP redistribution optimization asynchronously",
)
def run_optimization_async(
    params: RedistributionOptimizationRun,
    background_tasks: BackgroundTasks,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["admin", "regional_manager"])),
) -> Dict[str, Any]:
    """Enqueues MILP optimization and returns a job_id immediately for status polling."""
    if is_regional_manager(current_user):
        service = RedistributionService(db)
        _, actor_region, permitted_ids = service._resolve_actor_scope(current_user)
        if not actor_region or not permitted_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Regional manager lacks an assigned region for optimization.",
            )
        if params.region and params.region != actor_region:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Regional manager cannot optimize external region '{params.region}'.",
            )

    job_id = f"OPT-{uuid4().hex[:10].upper()}"
    now_iso = datetime.now(timezone.utc).isoformat()
    job_record: Dict[str, Any] = {
        "job_id": job_id,
        "status": "Running",
        "requested_by": current_user.id,
        "region": params.region,
        "recommendations_count": 0,
        "recommendations": [],
        "created_at": now_iso,
        "completed_at": None,
    }
    with _OPT_JOBS_LOCK:
        _OPT_JOBS[job_id] = job_record

    background_tasks.add_task(
        _run_optimization_job,
        db.get_bind(),
        job_id,
        params.model_dump(),
        current_user.id,
        get_client_ip(request),
    )
    return dict(job_record)


@router.get("/optimize-jobs/{job_id}", summary="Poll async MILP optimization job status")
def get_optimization_job(
    job_id: str,
    current_user: User = Depends(require_roles(["admin", "regional_manager"])),
) -> Dict[str, Any]:
    with _OPT_JOBS_LOCK:
        job = _OPT_JOBS.get(job_id)
        if not job:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Optimization job '{job_id}' not found.",
            )
        if not has_global_access(current_user) and job.get("requested_by") != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied to optimization job.",
            )
        return dict(job)


@router.get("/recommendations/paginated", summary="List transfer proposals with server-side pagination totals")
def list_recommendations_paginated(
    facility_id: Optional[int] = Query(None),
    status: Optional[str] = Query(None),
    priority: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    scoped_facility_id = resolve_scoped_facility_id(current_user, facility_id, db=db)
    service = RedistributionService(db)
    _, _, permitted_ids = service._resolve_actor_scope(current_user)

    count_stmt = select(func.count(RedistributionRecommendation.id))
    if permitted_ids is not None:
        if not permitted_ids:
            return {"items": [], "total": 0, "page": page, "page_size": page_size, "total_pages": 0}
        count_stmt = count_stmt.where(
            or_(
                RedistributionRecommendation.source_facility_id.in_(permitted_ids),
                RedistributionRecommendation.target_facility_id.in_(permitted_ids),
            )
        )
    if scoped_facility_id is not None:
        count_stmt = count_stmt.where(
            or_(
                RedistributionRecommendation.source_facility_id == scoped_facility_id,
                RedistributionRecommendation.target_facility_id == scoped_facility_id,
            )
        )
    if status:
        count_stmt = count_stmt.where(RedistributionRecommendation.status == status)
    if priority:
        count_stmt = count_stmt.where(RedistributionRecommendation.priority == priority)

    total = int(db.scalar(count_stmt) or 0)
    skip = (page - 1) * page_size
    items = service.get_recommendations(
        facility_id=scoped_facility_id,
        status=status,
        priority=priority,
        skip=skip,
        limit=page_size,
        actor=current_user,
    )
    total_pages = (total + page_size - 1) // page_size if total > 0 else 0
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
    }


@router.get("/recommendations", response_model=List[RedistributionResponse], summary="List lateral transfer proposals")
def list_recommendations(
    facility_id: Optional[int] = Query(None, description="Filter by source or target facility"),
    status: Optional[str] = Query(None, description="Pending, Approved, Rejected, Completed"),
    priority: Optional[str] = Query(None, description="High, Medium, Low"),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Lists proposed lateral stock redistribution transfers scoped to the caller's authorized facilities."""
    scoped_facility_id = resolve_scoped_facility_id(current_user, facility_id, db=db)
    service = RedistributionService(db)
    return service.get_recommendations(
        facility_id=scoped_facility_id,
        status=status,
        priority=priority,
        skip=skip,
        limit=limit,
        actor=current_user,
    )


@router.post(
    "/recommendations",
    response_model=RedistributionDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create manual transfer proposal",
)
def create_manual_recommendation(
    req_in: RedistributionRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["admin", "regional_manager", "pharmacy_manager"])),
):
    """Creates a Pending transfer proposal for a specific donor batch and destination facility."""
    if not has_global_access(current_user):
        if is_regional_manager(current_user):
            if not (
                check_facility_access(current_user, req_in.source_facility_id, db=db)
                and check_facility_access(current_user, req_in.target_facility_id, db=db)
            ):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Access denied: regional managers can only propose intra-regional transfers.",
                )
        elif current_user.facility_id != req_in.source_facility_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied: you can only propose outbound transfers from your own facility.",
            )
    service = RedistributionService(db)
    return service.create_manual_recommendation(
        req_in=req_in,
        user_id=current_user.id,
        ip_address=get_client_ip(request),
        actor=current_user,
    )


@router.get("/recommendations/{recommendation_id}", response_model=RedistributionDetailResponse, summary="Get proposal with mathematical proof")
def get_recommendation_detail(
    recommendation_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Retrieves full recommendation details including mathematical constraints verification proof."""
    _enforce_recommendation_facility_scope(db, current_user, recommendation_id)
    service = RedistributionService(db)
    return service.get_recommendation_detail(recommendation_id, actor=current_user)


@router.patch("/recommendations/{recommendation_id}/approve", response_model=RedistributionDetailResponse, summary="Approve transfer proposal")
def approve_recommendation(
    recommendation_id: int,
    request: Request,
    update_in: Optional[RedistributionStatusUpdate] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["admin", "regional_manager", "pharmacy_manager"])),
):
    """Approves a lateral transfer proposal (with optional quantity adjustment), reserving stock at donor."""
    _enforce_recommendation_facility_scope(db, current_user, recommendation_id)
    service = RedistributionService(db)
    rationale = update_in.rationale if update_in else None
    approved_qty = update_in.approved_quantity if update_in else None
    return service.approve_recommendation(
        recommendation_id=recommendation_id,
        user_id=current_user.id,
        rationale=rationale,
        approved_quantity=approved_qty,
        ip_address=get_client_ip(request),
        actor=current_user,
    )


@router.patch("/recommendations/{recommendation_id}/reject", response_model=RedistributionDetailResponse, summary="Reject transfer proposal")
def reject_recommendation(
    recommendation_id: int,
    update_in: RedistributionStatusUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["admin", "regional_manager", "pharmacy_manager"])),
):
    """Rejects a lateral transfer proposal with mandatory clinical justification."""
    _enforce_recommendation_access_or_403 = _enforce_recommendation_facility_scope(db, current_user, recommendation_id)
    service = RedistributionService(db)
    reason = update_in.rationale or "Clinical rejection: Transfer not feasible."
    return service.reject_recommendation(
        recommendation_id=recommendation_id,
        user_id=current_user.id,
        reason=reason,
        ip_address=get_client_ip(request),
        actor=current_user,
    )


@router.post("/recommendations/{recommendation_id}/execute", response_model=RedistributionDetailResponse, summary="Execute physical inventory transfer")
def execute_transfer(
    recommendation_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["admin", "regional_manager", "pharmacy_manager"])),
):
    """Executes inventory transfer: moves physical stock and records bin-card ledgers."""
    _enforce_recommendation_facility_scope(db, current_user, recommendation_id)
    service = RedistributionService(db)
    return service.execute_transfer(
        recommendation_id=recommendation_id,
        user_id=current_user.id,
        ip_address=get_client_ip(request),
        actor=current_user,
    )


@router.post("/simulate", response_model=SimulationScenarioResponse, summary="Simulate what-if redistribution policies")
def run_simulation(
    request: SimulationScenarioRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Evaluates what-if supply chain policy scenarios scoped to the caller's authorized facilities.
    """
    service = RedistributionService(db)
    return service.run_simulation(request, actor=current_user)
