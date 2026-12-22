"""0006_model_governance

Revision ID: 0006_model_governance
Revises: 0005_audit_log_immutability
Create Date: 2026-12-21 22:30:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "0006_model_governance"
down_revision: Union[str, None] = "0005_audit_log_immutability"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "model_registry_versions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("model_name", sa.String(length=100), nullable=False),
        sa.Column("version", sa.String(length=50), nullable=False),
        sa.Column("artifact_path", sa.String(length=500), nullable=False),
        sa.Column("artifact_sha256", sa.String(length=64), nullable=False),
        sa.Column(
            "clinical_validation_status",
            sa.String(length=80),
            nullable=False,
            server_default="NOT_CLINICALLY_VALIDATED_SYNTHETIC",
        ),
        sa.Column("governance_status", sa.String(length=40), nullable=False, server_default="Staging"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("metrics_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("registered_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("approved_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approval_notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("model_name", "version", name="uq_model_registry_name_version"),
    )
    op.create_index("ix_model_registry_versions_id", "model_registry_versions", ["id"])
    op.create_index("ix_model_registry_versions_model_name", "model_registry_versions", ["model_name"])
    op.create_index("ix_model_registry_versions_governance_status", "model_registry_versions", ["governance_status"])
    op.create_index("ix_model_registry_versions_is_active", "model_registry_versions", ["is_active"])


def downgrade() -> None:
    op.drop_index("ix_model_registry_versions_is_active", table_name="model_registry_versions")
    op.drop_index("ix_model_registry_versions_governance_status", table_name="model_registry_versions")
    op.drop_index("ix_model_registry_versions_model_name", table_name="model_registry_versions")
    op.drop_index("ix_model_registry_versions_id", table_name="model_registry_versions")
    op.drop_table("model_registry_versions")
