from typing import Any, Dict, List
from fastapi import APIRouter, BackgroundTasks, Depends, Request, status
from sqlalchemy.orm import Session
from app.database.session import get_db
from app.api.dependencies import get_client_ip, get_current_user, require_roles, resolve_scoped_facility_ids
from app.models.user import User
from app.services.experiment_service import ExperimentService
from app.services.audit_service import AuditService

router = APIRouter()


@router.get("/", summary="List historical and active model experiments")
def list_experiments(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    """Lists completed and active AI model evaluation and benchmarking experiments."""
    service = ExperimentService(db)
    return service.list_experiments()


@router.get("/models", summary="List registered AI models and technical metadata")
def list_models(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    """Returns the production and staging AI model registry with hyperparameters and provenance."""
    service = ExperimentService(db)
    return service.list_models()


@router.get("/benchmarks", summary="Retrieve formal baseline vs candidate model comparisons")
def get_benchmarks(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """
    Returns comparative evaluation metrics against transparent baselines
    across forecasting, stockout classification, expiry risk, and redistribution.
    """
    service = ExperimentService(db)
    return service.get_benchmarks()


@router.post("/run", summary="Trigger reproducible AI benchmark experiment")
def run_experiment(
    payload: Dict[str, Any],
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["admin", "regional_manager", "data_analyst", "pharmacy_manager"])),
) -> Dict[str, Any]:
    """Executes a comparative evaluation between baseline and AI-driven supply decisions."""
    scoped_facility_ids = resolve_scoped_facility_ids(current_user, None, db=db)
    service = ExperimentService(db)
    result = service.run_live_experiment(
        payload,
        user_id=current_user.id,
        facility_ids=scoped_facility_ids,
    )
    AuditService.log_action(
        db,
        action="RUN_MODEL_EXPERIMENT",
        entity_type="ModelExperiment",
        user_id=current_user.id,
        entity_id=result["experiment_id"],
        ip_address=get_client_ip(request),
        details={"model_type": result["model_type"], "horizon_days": result["horizon_days"]},
    )
    return result


@router.post(
    "/run-async",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue reproducible AI benchmark experiment asynchronously",
)
def run_experiment_async(
    payload: Dict[str, Any],
    background_tasks: BackgroundTasks,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["admin", "regional_manager", "data_analyst", "pharmacy_manager"])),
) -> Dict[str, Any]:
    """Enqueues an experiment job on a background task worker and returns immediately with status Running."""
    scoped_facility_ids = resolve_scoped_facility_ids(current_user, None, db=db)
    service = ExperimentService(db)
    queued = service.enqueue_live_experiment(
        payload,
        user_id=current_user.id,
        facility_ids=scoped_facility_ids,
    )
    AuditService.log_action(
        db,
        action="QUEUE_MODEL_EXPERIMENT",
        entity_type="ModelExperiment",
        user_id=current_user.id,
        entity_id=queued["experiment_id"],
        ip_address=get_client_ip(request),
        details={"model_type": queued["model_type"], "horizon_days": queued["horizon_days"]},
    )
    background_tasks.add_task(
        ExperimentService.execute_enqueued_experiment,
        db.get_bind(),
        queued["experiment_id"],
        payload,
        scoped_facility_ids,
    )
    return queued


@router.get("/{experiment_id}", summary="Get experiment run status and evaluation metrics")
def get_experiment(
    experiment_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """Retrieves an individual experiment run by experiment_id (used for polling async jobs)."""
    service = ExperimentService(db)
    return service.get_experiment(experiment_id)
