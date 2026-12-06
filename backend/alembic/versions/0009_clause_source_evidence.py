"""Persist clause boundary evidence and uncertainty reasons.

Revision ID: 0009_clause_source_evidence
Revises: 0008_clause_hierarchy_classification_history
"""
from alembic import op
import sqlalchemy as sa


revision = "0009_clause_source_evidence"
down_revision = "0008_clause_hierarchy_classification_history"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("contract_clauses", sa.Column("boundary_rule", sa.String(length=64), nullable=True))
    op.add_column("contract_clauses", sa.Column("boundary_evidence", sa.Text(), nullable=True))
    op.add_column(
        "contract_clauses",
        sa.Column("boundary_uncertainty_reason", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("contract_clauses", "boundary_uncertainty_reason")
    op.drop_column("contract_clauses", "boundary_evidence")
    op.drop_column("contract_clauses", "boundary_rule")
