"""Add per-version document processing state.

Revision ID: 0002_document_processing
Revises: 0001_contract_management
"""
from alembic import op
import sqlalchemy as sa


revision = "0002_document_processing"
down_revision = "0001_contract_management"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "contract_versions",
        sa.Column(
            "processing_status",
            sa.String(length=16),
            server_default="pending",
            nullable=False,
        ),
    )
    op.add_column(
        "contract_versions",
        sa.Column("processing_started_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "contract_versions",
        sa.Column("processing_completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "contract_versions",
        sa.Column("processing_error", sa.String(length=500), nullable=True),
    )
    with op.batch_alter_table("contract_versions") as batch_op:
        batch_op.create_check_constraint(
            "ck_contract_version_processing_status",
            "processing_status IN ('pending', 'processing', 'completed', 'failed')",
        )


def downgrade() -> None:
    with op.batch_alter_table("contract_versions") as batch_op:
        batch_op.drop_constraint("ck_contract_version_processing_status", type_="check")
    op.drop_column("contract_versions", "processing_error")
    op.drop_column("contract_versions", "processing_completed_at")
    op.drop_column("contract_versions", "processing_started_at")
    op.drop_column("contract_versions", "processing_status")
