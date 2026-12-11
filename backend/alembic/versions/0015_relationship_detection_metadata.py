"""Persist relationship detection metadata.

Revision ID: 0015_relationship_detection_metadata
Revises: 0014_relationship_ownership_constraints
Create Date: 2026-12-11 00:00:00.000000

M2 detection produces a direction and a detection provenance for every
relationship. These nullable columns keep that metadata when detected
relationships are persisted. They are added without rebuilding the table so
SQLite foreign-key enforcement remains active.
"""

from alembic import op
import sqlalchemy as sa


revision = "0015_relationship_detection_metadata"
down_revision = "0014_relationship_ownership_constraints"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "contract_relationships",
        sa.Column("direction", sa.String(16), nullable=True),
    )
    op.add_column(
        "contract_relationships",
        sa.Column("detection_provenance", sa.String(64), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("contract_relationships", "detection_provenance")
    op.drop_column("contract_relationships", "direction")
