"""Add append-only lawyer clause review corrections.

Revision ID: 0011_clause_lawyer_review
Revises: 0010_clause_provenance_ownership
"""
import sqlalchemy as sa
from alembic import op


revision = "0011_clause_lawyer_review"
down_revision = "0010_clause_provenance_ownership"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "contract_clause_review_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("clause_id", sa.Integer(), nullable=False),
        sa.Column("analysis_id", sa.Integer(), nullable=False),
        sa.Column("review_status", sa.String(length=24), nullable=False),
        sa.Column("corrections", sa.JSON(), nullable=False),
        sa.Column("changed_fields", sa.JSON(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "review_status IN ('reviewed', 'needs_review')",
            name="ck_clause_review_event_status",
        ),
        sa.ForeignKeyConstraint(
            ["clause_id", "analysis_id"],
            ["contract_clauses.id", "contract_clauses.analysis_id"],
            name="fk_clause_review_event_clause_analysis",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_clause_review_event_clause",
        "contract_clause_review_events",
        ["clause_id", "id"],
        unique=False,
    )
    op.create_index(
        "ix_clause_review_event_analysis",
        "contract_clause_review_events",
        ["analysis_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_clause_review_event_analysis",
        table_name="contract_clause_review_events",
    )
    op.drop_index(
        "ix_clause_review_event_clause",
        table_name="contract_clause_review_events",
    )
    op.drop_table("contract_clause_review_events")
