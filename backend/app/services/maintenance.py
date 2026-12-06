"""Scheduled maintenance runner for production supply-chain housekeeping.

Execute via cron, systemd timer, or Kubernetes CronJob:
    python -m app.services.maintenance
"""

from datetime import datetime, timezone
from typing import Any, Dict
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.core.logging import logger
from app.database.connection import SessionLocal
from app.models.auth_persistence import RevokedToken
from app.services.inventory_service import InventoryService


def run_scheduled_maintenance(db: Session) -> Dict[str, Any]:
    """Runs expired batch reconciliation, rolling AMC recalculation, and expired token cleanup."""
    inv_service = InventoryService(db)
    expiry_summary = inv_service.reconcile_expired_batches()
    amc_summary = inv_service.recalculate_consumption_rates(window_days=90)

    now = datetime.now(timezone.utc)
    purged_tokens = db.execute(delete(RevokedToken).where(RevokedToken.expires_at <= now)).rowcount or 0
    db.commit()

    result = {
        "expiry_reconciliation": expiry_summary,
        "consumption_recalculation": amc_summary,
        "purged_revoked_tokens": purged_tokens,
    }
    logger.info("Scheduled maintenance completed: %s", result)
    return result


def main() -> None:
    db = SessionLocal()
    try:
        run_scheduled_maintenance(db)
    finally:
        db.close()


if __name__ == "__main__":
    main()
