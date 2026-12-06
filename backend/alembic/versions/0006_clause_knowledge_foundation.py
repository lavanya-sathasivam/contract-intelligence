"""Add version-scoped clause analysis and original-text source spans.

Revision ID: 0006_clause_knowledge_foundation
Revises: 0005_text_normalization_quality
"""
from alembic import op
import sqlalchemy as sa


revision = "0006_clause_knowledge_foundation"
down_revision = "0005_text_normalization_quality"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("uq_extraction_id_version", "contract_version_extractions", ["id", "contract_version_id"], unique=True)
    op.create_index("uq_extraction_block_id_extraction", "contract_extraction_blocks", ["id", "extraction_id"], unique=True)
    op.create_index("uq_structure_id_version", "contract_version_structures", ["id", "contract_version_id"], unique=True)
    op.create_index("uq_normalization_id_version", "contract_version_normalizations", ["id", "contract_version_id"], unique=True)

    op.create_table(
        "contract_version_clause_analyses",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("contract_version_id", sa.Integer(), nullable=False),
        sa.Column("source_extraction_id", sa.Integer(), nullable=False),
        sa.Column("source_structure_id", sa.Integer(), nullable=True),
        sa.Column("source_normalization_id", sa.Integer(), nullable=True),
        sa.Column("ruleset_version", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failure_detail", sa.String(500), nullable=True),
        sa.UniqueConstraint("id", "contract_version_id", name="uq_clause_analysis_id_version"),
        sa.UniqueConstraint("id", "source_extraction_id", name="uq_clause_analysis_id_extraction"),
        sa.ForeignKeyConstraint(["contract_version_id"], ["contract_versions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_extraction_id", "contract_version_id"], ["contract_version_extractions.id", "contract_version_extractions.contract_version_id"], name="fk_clause_analysis_extraction_version", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_structure_id", "contract_version_id"], ["contract_version_structures.id", "contract_version_structures.contract_version_id"], name="fk_clause_analysis_structure_version"),
        sa.ForeignKeyConstraint(["source_normalization_id", "contract_version_id"], ["contract_version_normalizations.id", "contract_version_normalizations.contract_version_id"], name="fk_clause_analysis_normalization_version"),
        sa.CheckConstraint("status IN ('pending', 'processing', 'completed', 'failed')", name="ck_clause_analysis_status"),
    )
    op.create_index("ix_clause_analysis_version", "contract_version_clause_analyses", ["contract_version_id"])
    op.create_index("ix_clause_analysis_source_extraction", "contract_version_clause_analyses", ["source_extraction_id"])

    op.create_table(
        "contract_clauses",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("analysis_id", sa.Integer(), nullable=False),
        sa.Column("parent_clause_id", sa.Integer(), nullable=True),
        sa.Column("source_order", sa.Integer(), nullable=False),
        sa.Column("hierarchy_level", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("clause_number", sa.String(100), nullable=True),
        sa.Column("heading", sa.String(500), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("category", sa.String(100), nullable=True),
        sa.Column("boundary_confidence", sa.Float(), nullable=False),
        sa.Column("classification_confidence", sa.Float(), nullable=True),
        sa.Column("uncertain", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("classification_status", sa.String(16), nullable=False),
        sa.ForeignKeyConstraint(["analysis_id"], ["contract_version_clause_analyses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["parent_clause_id", "analysis_id"], ["contract_clauses.id", "contract_clauses.analysis_id"], name="fk_clause_parent_same_analysis", ondelete="CASCADE"),
        sa.UniqueConstraint("analysis_id", "source_order", name="uq_clause_analysis_source_order"),
        sa.UniqueConstraint("id", "analysis_id", name="uq_clause_id_analysis"),
        sa.CheckConstraint("source_order >= 0", name="ck_clause_source_order_nonnegative"),
        sa.CheckConstraint("hierarchy_level >= 0", name="ck_clause_hierarchy_level_nonnegative"),
        sa.CheckConstraint("boundary_confidence >= 0 AND boundary_confidence <= 1", name="ck_clause_boundary_confidence_range"),
        sa.CheckConstraint("classification_confidence IS NULL OR (classification_confidence >= 0 AND classification_confidence <= 1)", name="ck_clause_classification_confidence_range"),
        sa.CheckConstraint("classification_status IN ('classified', 'unclassified')", name="ck_clause_classification_status"),
    )
    op.create_index("ix_clause_analysis_order", "contract_clauses", ["analysis_id", "source_order"])
    op.create_index("ix_clause_parent", "contract_clauses", ["parent_clause_id"])

    op.create_table(
        "contract_clause_source_spans",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("clause_id", sa.Integer(), nullable=False),
        sa.Column("analysis_id", sa.Integer(), nullable=False),
        sa.Column("source_extraction_id", sa.Integer(), nullable=False),
        sa.Column("source_block_id", sa.Integer(), nullable=False),
        sa.Column("span_order", sa.Integer(), nullable=False),
        sa.Column("start_char", sa.Integer(), nullable=False, comment="Zero-based Unicode code-point offset into original ContractExtractionBlock.text (inclusive)."),
        sa.Column("end_char", sa.Integer(), nullable=False, comment="Half-open end offset into original ContractExtractionBlock.text (exclusive); never an offset into normalized text."),
        sa.ForeignKeyConstraint(["analysis_id", "source_extraction_id"], ["contract_version_clause_analyses.id", "contract_version_clause_analyses.source_extraction_id"], name="fk_clause_span_analysis_extraction", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_block_id", "source_extraction_id"], ["contract_extraction_blocks.id", "contract_extraction_blocks.extraction_id"], name="fk_clause_span_block_extraction", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["clause_id", "analysis_id"], ["contract_clauses.id", "contract_clauses.analysis_id"], name="fk_clause_span_clause_analysis", ondelete="CASCADE"),
        sa.UniqueConstraint("clause_id", "span_order", name="uq_clause_span_order"),
        sa.CheckConstraint("span_order >= 0", name="ck_clause_span_order_nonnegative"),
        sa.CheckConstraint("start_char >= 0 AND end_char > start_char", name="ck_clause_span_offsets_valid"),
    )
    op.create_index("ix_clause_span_source_block", "contract_clause_source_spans", ["source_block_id"])
    op.create_index("ix_clause_span_extraction", "contract_clause_source_spans", ["source_extraction_id"])


def downgrade() -> None:
    op.drop_index("ix_clause_span_extraction", table_name="contract_clause_source_spans")
    op.drop_index("ix_clause_span_source_block", table_name="contract_clause_source_spans")
    op.drop_table("contract_clause_source_spans")
    op.drop_index("ix_clause_parent", table_name="contract_clauses")
    op.drop_index("ix_clause_analysis_order", table_name="contract_clauses")
    op.drop_table("contract_clauses")
    op.drop_index("ix_clause_analysis_source_extraction", table_name="contract_version_clause_analyses")
    op.drop_index("ix_clause_analysis_version", table_name="contract_version_clause_analyses")
    op.drop_table("contract_version_clause_analyses")
    op.drop_index("uq_normalization_id_version", table_name="contract_version_normalizations")
    op.drop_index("uq_structure_id_version", table_name="contract_version_structures")
    op.drop_index("uq_extraction_block_id_extraction", table_name="contract_extraction_blocks")
    op.drop_index("uq_extraction_id_version", table_name="contract_version_extractions")
