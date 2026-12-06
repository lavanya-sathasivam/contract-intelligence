"""Persist normalized text and extraction quality assessments.

Revision ID: 0005_text_normalization_quality
Revises: 0004_document_structure
"""
from alembic import op
import sqlalchemy as sa


revision = "0005_text_normalization_quality"
down_revision = "0004_document_structure"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "contract_version_normalizations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "contract_version_id",
            sa.Integer(),
            sa.ForeignKey("contract_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "source_extraction_id",
            sa.Integer(),
            sa.ForeignKey("contract_version_extractions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "source_structure_id",
            sa.Integer(),
            sa.ForeignKey("contract_version_structures.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("error", sa.String(length=500), nullable=True),
        sa.Column("ruleset_version", sa.String(length=32), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint(
            "contract_version_id", name="uq_contract_version_normalization_version"
        ),
        sa.UniqueConstraint(
            "source_extraction_id",
            name="uq_contract_version_normalization_extraction",
        ),
        sa.UniqueConstraint(
            "source_structure_id",
            name="uq_contract_version_normalization_structure",
        ),
        sa.CheckConstraint(
            "status IN ('processing', 'completed', 'failed')",
            name="ck_contract_normalization_status",
        ),
    )
    op.create_table(
        "contract_normalized_blocks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "normalization_id",
            sa.Integer(),
            sa.ForeignKey("contract_version_normalizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "source_extraction_block_id",
            sa.Integer(),
            sa.ForeignKey("contract_extraction_blocks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("unit_index", sa.Integer(), nullable=False),
        sa.Column("block_order", sa.Integer(), nullable=False),
        sa.Column("block_type", sa.String(length=16), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=True),
        sa.Column("normalized_text", sa.Text(), nullable=False),
        sa.UniqueConstraint(
            "normalization_id",
            "source_extraction_block_id",
            name="uq_normalized_block_source",
        ),
        sa.UniqueConstraint(
            "normalization_id",
            "unit_index",
            name="uq_normalized_block_unit_index",
        ),
        sa.CheckConstraint(
            "unit_index >= 0", name="ck_normalized_unit_index_nonnegative"
        ),
        sa.CheckConstraint(
            "block_order >= 0", name="ck_normalized_block_order_nonnegative"
        ),
        sa.CheckConstraint(
            "page_number IS NULL OR page_number > 0",
            name="ck_normalized_page_number_positive",
        ),
        sa.CheckConstraint(
            "block_type IN ('page', 'paragraph', 'table')",
            name="ck_normalized_block_type",
        ),
    )
    op.create_table(
        "contract_normalized_block_structure_elements",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "normalized_block_id",
            sa.Integer(),
            sa.ForeignKey("contract_normalized_blocks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "structure_element_id",
            sa.Integer(),
            sa.ForeignKey("contract_structure_elements.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("element_order", sa.Integer(), nullable=False),
        sa.UniqueConstraint(
            "normalized_block_id",
            "structure_element_id",
            name="uq_normalized_structure_element_link",
        ),
        sa.UniqueConstraint(
            "normalized_block_id",
            "element_order",
            name="uq_normalized_structure_element_order",
        ),
        sa.CheckConstraint(
            "element_order >= 0",
            name="ck_normalized_structure_element_order_nonnegative",
        ),
    )
    op.create_table(
        "contract_version_quality_assessments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "contract_version_id",
            sa.Integer(),
            sa.ForeignKey("contract_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "source_extraction_id",
            sa.Integer(),
            sa.ForeignKey("contract_version_extractions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "source_structure_id",
            sa.Integer(),
            sa.ForeignKey("contract_version_structures.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("quality_level", sa.String(length=16), nullable=True),
        sa.Column("error", sa.String(length=500), nullable=True),
        sa.Column("block_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "non_whitespace_char_count",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("assessed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint(
            "contract_version_id", name="uq_contract_version_quality_assessment"
        ),
        sa.UniqueConstraint(
            "source_extraction_id",
            name="uq_contract_quality_assessment_extraction",
        ),
        sa.UniqueConstraint(
            "source_structure_id",
            name="uq_contract_quality_assessment_structure",
        ),
        sa.CheckConstraint(
            "status IN ('processing', 'completed', 'failed')",
            name="ck_contract_quality_assessment_status",
        ),
        sa.CheckConstraint(
            "quality_level IS NULL OR quality_level IN "
            "('clear', 'warnings', 'insufficient')",
            name="ck_contract_quality_level",
        ),
        sa.CheckConstraint(
            "block_count >= 0",
            name="ck_contract_quality_block_count_nonnegative",
        ),
        sa.CheckConstraint(
            "non_whitespace_char_count >= 0",
            name="ck_contract_quality_char_count_nonnegative",
        ),
    )
    op.create_table(
        "contract_quality_warnings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "assessment_id",
            sa.Integer(),
            sa.ForeignKey(
                "contract_version_quality_assessments.id", ondelete="CASCADE"
            ),
            nullable=False,
        ),
        sa.Column("warning_index", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column(
            "source_extraction_block_id",
            sa.Integer(),
            sa.ForeignKey("contract_extraction_blocks.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("page_number", sa.Integer(), nullable=True),
        sa.UniqueConstraint(
            "assessment_id",
            "warning_index",
            name="uq_contract_quality_warning_index",
        ),
        sa.CheckConstraint(
            "warning_index >= 0",
            name="ck_contract_quality_warning_index_nonnegative",
        ),
        sa.CheckConstraint(
            "severity IN ('warning', 'error')",
            name="ck_contract_quality_warning_severity",
        ),
        sa.CheckConstraint(
            "page_number IS NULL OR page_number > 0",
            name="ck_contract_quality_warning_page_positive",
        ),
    )


def downgrade() -> None:
    op.drop_table("contract_quality_warnings")
    op.drop_table("contract_version_quality_assessments")
    op.drop_table("contract_normalized_block_structure_elements")
    op.drop_table("contract_normalized_blocks")
    op.drop_table("contract_version_normalizations")
