"""0002_add_settings_and_experiments

Revision ID: 0002_add_settings_and_experiments
Revises: 0001_initial_schema
Create Date: 2026-12-02 21:58:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "0002_add_settings_and_experiments"
down_revision: Union[str, None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "system_configurations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("auto_reorder_enabled", sa.Boolean(), nullable=False),
        sa.Column("donor_safety_stock_buffer_days", sa.Integer(), nullable=False),
        sa.Column("max_transfer_radius_km", sa.Integer(), nullable=False),
        sa.Column("stockout_alert_threshold_dsr", sa.Integer(), nullable=False),
        sa.Column("expiry_warning_threshold_days", sa.Integer(), nullable=False),
        sa.Column("fefo_strict_mode", sa.Boolean(), nullable=False),
        sa.Column("sms_alert_notifications", sa.Boolean(), nullable=False),
        sa.Column("email_digest_frequency", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_system_configurations_id", "system_configurations", ["id"])

    op.create_table(
        "model_experiments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("experiment_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column("model_type", sa.String(length=150), nullable=False),
        sa.Column("split_strategy", sa.String(length=150), nullable=False),
        sa.Column("horizon_days", sa.Integer(), nullable=False),
        sa.Column("evaluation_metrics_json", sa.Text(), nullable=False),
        sa.Column("reproducibility_json", sa.Text(), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("experiment_id"),
    )
    op.create_index("ix_model_experiments_id", "model_experiments", ["id"])
    op.create_index("ix_model_experiments_experiment_id", "model_experiments", ["experiment_id"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_model_experiments_experiment_id", table_name="model_experiments")
    op.drop_index("ix_model_experiments_id", table_name="model_experiments")
    op.drop_table("model_experiments")

    op.drop_index("ix_system_configurations_id", table_name="system_configurations")
    op.drop_table("system_configurations")
