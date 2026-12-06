"""Persist extracted text against contract versions.

Revision ID: 0003_text_extraction
Revises: 0002_document_processing
"""
from alembic import op
import sqlalchemy as sa


revision = "0003_text_extraction"
down_revision = "0002_document_processing"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "contract_version_extractions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "contract_version_id",
            sa.Integer(),
            sa.ForeignKey("contract_versions.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("extracted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.String(length=500), nullable=True),
    )
    op.create_table(
        "contract_extraction_blocks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "extraction_id",
            sa.Integer(),
            sa.ForeignKey("contract_version_extractions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("block_index", sa.Integer(), nullable=False),
        sa.Column("block_type", sa.String(length=16), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.UniqueConstraint(
            "extraction_id", "block_index", name="uq_contract_extraction_block_index"
        ),
        sa.CheckConstraint("block_index >= 0", name="ck_extraction_block_index_nonnegative"),
        sa.CheckConstraint(
            "block_type IN ('page', 'paragraph', 'table')",
            name="ck_extraction_block_type",
        ),
        sa.CheckConstraint(
            "page_number IS NULL OR page_number > 0",
            name="ck_extraction_block_page_number_positive",
        ),
    )

    op.execute(
        sa.text(
            "UPDATE contract_versions "
            "SET processing_status = 'pending', processing_started_at = NULL, "
            "processing_completed_at = NULL, processing_error = NULL "
            "WHERE processing_status IN ('completed', 'processing')"
        )
    )


def downgrade() -> None:
    op.drop_table("contract_extraction_blocks")
    op.drop_table("contract_version_extractions")
