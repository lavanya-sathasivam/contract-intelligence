"""Persist recognized document structure per contract version.

Revision ID: 0004_document_structure
Revises: 0003_text_extraction
"""
from alembic import op
import sqlalchemy as sa


revision = "0004_document_structure"
down_revision = "0003_text_extraction"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "contract_extraction_blocks",
        sa.Column("paragraph_style", sa.String(length=128), nullable=True),
    )
    op.add_column(
        "contract_extraction_blocks",
        sa.Column("list_format", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "contract_extraction_blocks",
        sa.Column("list_level", sa.Integer(), nullable=True),
    )
    with op.batch_alter_table("contract_extraction_blocks") as batch_op:
        batch_op.create_check_constraint(
            "ck_extraction_block_list_level_nonnegative",
            "list_level IS NULL OR list_level >= 0",
        )
    op.create_table(
        "contract_version_structures",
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
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("error", sa.String(length=500), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recognized_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint(
            "contract_version_id", name="uq_contract_version_structure_version"
        ),
        sa.UniqueConstraint(
            "source_extraction_id", name="uq_contract_version_structure_extraction"
        ),
        sa.CheckConstraint(
            "status IN ('processing', 'completed', 'failed')",
            name="ck_contract_structure_status",
        ),
    )
    op.create_table(
        "contract_structure_elements",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "structure_id",
            sa.Integer(),
            sa.ForeignKey("contract_version_structures.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "source_block_id",
            sa.Integer(),
            sa.ForeignKey("contract_extraction_blocks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("block_order", sa.Integer(), nullable=False),
        sa.Column("element_order", sa.Integer(), nullable=False),
        sa.Column("element_type", sa.String(length=24), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("section_number", sa.String(length=100), nullable=True),
        sa.Column(
            "parent_id",
            sa.Integer(),
            sa.ForeignKey("contract_structure_elements.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("hierarchy_level", sa.Integer(), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("uncertain", sa.Boolean(), nullable=False),
        sa.UniqueConstraint(
            "structure_id",
            "block_order",
            "element_order",
            name="uq_contract_structure_source_order",
        ),
        sa.CheckConstraint("block_order >= 0", name="ck_structure_block_order_nonnegative"),
        sa.CheckConstraint(
            "element_order >= 0", name="ck_structure_element_order_nonnegative"
        ),
        sa.CheckConstraint(
            "hierarchy_level >= 0", name="ck_structure_hierarchy_level_nonnegative"
        ),
        sa.CheckConstraint(
            "page_number IS NULL OR page_number > 0",
            name="ck_structure_page_number_positive",
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_structure_confidence_range",
        ),
        sa.CheckConstraint(
            "element_type IN "
            "('title', 'heading', 'section', 'subsection', 'paragraph', "
            "'numbered_list', 'bulleted_list', 'table', 'unclassified')",
            name="ck_structure_element_type",
        ),
    )


def downgrade() -> None:
    op.drop_table("contract_structure_elements")
    op.drop_table("contract_version_structures")
    with op.batch_alter_table("contract_extraction_blocks") as batch_op:
        batch_op.drop_constraint(
            "ck_extraction_block_list_level_nonnegative", type_="check"
        )
        batch_op.drop_column("list_level")
        batch_op.drop_column("list_format")
        batch_op.drop_column("paragraph_style")
