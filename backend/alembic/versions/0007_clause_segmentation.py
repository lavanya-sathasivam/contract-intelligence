"""Distinguish identified clauses from retained unassigned segments.

Revision ID: 0007_clause_segmentation
Revises: 0006_clause_knowledge_foundation
"""
from alembic import op
import sqlalchemy as sa


revision = "0007_clause_segmentation"
down_revision = "0006_clause_knowledge_foundation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "contract_clauses",
        sa.Column("segment_type", sa.String(length=16), nullable=False, server_default="clause"),
    )
    with op.batch_alter_table("contract_clauses") as batch_op:
        batch_op.create_check_constraint(
            "ck_clause_segment_type", "segment_type IN ('clause', 'unassigned')"
        )


def downgrade() -> None:
    with op.batch_alter_table("contract_clauses") as batch_op:
        batch_op.drop_constraint("ck_clause_segment_type", type_="check")
        batch_op.drop_column("segment_type")
