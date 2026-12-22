from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from app.database.base import Base, TimestampMixin


class ModelExperiment(Base, TimestampMixin):
    __tablename__ = "model_experiments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    experiment_id: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="Completed", nullable=False)
    model_type: Mapped[str] = mapped_column(String(150), nullable=False)
    split_strategy: Mapped[str] = mapped_column(String(150), default="80/20 Chronological Split", nullable=False)
    horizon_days: Mapped[int] = mapped_column(Integer, default=90, nullable=False)
    evaluation_metrics_json: Mapped[str] = mapped_column(Text, nullable=False)
    reproducibility_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class ModelRegistryVersion(Base, TimestampMixin):
    """Persisted formal ML model governance registry (versioning, approval, activation, rollback)."""

    __tablename__ = "model_registry_versions"
    __table_args__ = (UniqueConstraint("model_name", "version", name="uq_model_registry_name_version"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    model_name: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    version: Mapped[str] = mapped_column(String(50), nullable=False)
    artifact_path: Mapped[str] = mapped_column(String(500), nullable=False)
    artifact_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    clinical_validation_status: Mapped[str] = mapped_column(
        String(80), default="NOT_CLINICALLY_VALIDATED_SYNTHETIC", nullable=False
    )
    governance_status: Mapped[str] = mapped_column(
        String(40), default="Staging", nullable=False, index=True
    )  # Staging | Approved | Active | RolledBack | Rejected
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    metrics_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    registered_by: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    approved_by: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    approval_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
