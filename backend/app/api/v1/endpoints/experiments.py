from typing import Any, Dict, List
from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session
from app.database.session import get_db
from app.api.dependencies import get_client_ip, get_current_user, require_roles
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
    current_user: User = Depends(require_roles(["admin", "data_analyst", "pharmacy_manager"])),
) -> Dict[str, Any]:
    """Executes a comparative evaluation between baseline and AI-driven supply decisions."""
    service = ExperimentService(db)
    result = service.run_live_experiment(payload, user_id=current_user.id)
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
