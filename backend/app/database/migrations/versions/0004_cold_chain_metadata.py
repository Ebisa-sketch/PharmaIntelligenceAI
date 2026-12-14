"""0004_cold_chain_metadata

Revision ID: 0004_cold_chain_metadata
Revises: 0003_production_persistence
Create Date: 2026-12-14 19:55:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "0004_cold_chain_metadata"
down_revision: Union[str, None] = "0003_production_persistence"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "facilities",
        sa.Column("has_cold_chain", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column(
        "medicines",
        sa.Column("storage_requirement", sa.String(length=50), nullable=False, server_default="Ambient"),
    )


def downgrade() -> None:
    op.drop_column("medicines", "storage_requirement")
    op.drop_column("facilities", "has_cold_chain")
