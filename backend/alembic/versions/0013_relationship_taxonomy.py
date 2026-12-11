"""M1: Relationship taxonomy and data model.

Revision ID: 0013_relationship_taxonomy
Revises: 0012_risk_intelligence
Create Date: 2026-01-01 00:00:00.000000
"""

revision = "0013_relationship_taxonomy"
down_revision = "0012_risk_intelligence"
branch_labels = None
depends_on = None

import sqlalchemy as sa
from alembic import op


def upgrade() -> None:
    op.create_table(
        "contract_relationships",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("contract_version_id", sa.Integer(), nullable=False),
        sa.Column("source_clause_id", sa.Integer(), nullable=False),
        sa.Column("target_clause_id", sa.Integer(), nullable=False),
        sa.Column(
            "relationship_type",
            sa.String(32),
            nullable=False,
        ),
        sa.Column("evidence_ref", sa.String(500), nullable=True),
        sa.Column("source_span_id", sa.Integer(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column(
            "validation_status",
            sa.String(16),
            nullable=False,
            server_default="pending",
        ),
        sa.Column(
            "analysis_id",
            sa.Integer(),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["contract_version_id"],
            ["contract_versions.id"],
            name="fk_relationship_contract_version",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_clause_id"],
            ["contract_clauses.id"],
            name="fk_relationship_source_clause",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["target_clause_id"],
            ["contract_clauses.id"],
            name="fk_relationship_target_clause",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_span_id"],
            ["contract_clause_source_spans.id"],
            name="fk_relationship_source_span",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["analysis_id"],
            ["contract_version_clause_analyses.id"],
            name="fk_relationship_analysis",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "contract_version_id", "source_clause_id", "target_clause_id",
            "relationship_type", name="uq_relationship_contract_source_target_type"
        ),
        sa.CheckConstraint(
            "source_clause_id != target_clause_id",
            name="ck_relationship_source_not_target",
        ),
        sa.CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="ck_relationship_confidence_range",
        ),
        sa.CheckConstraint(
            "relationship_type IN ('clause-to-clause', 'clause-to-obligation', "
            "'clause-to-condition', 'clause-to-consequence', 'dependency', "
            "'reference', 'exception', 'amendment')",
            name="ck_relationship_type",
        ),
        sa.CheckConstraint(
            "validation_status IN ('pending', 'validated', 'invalidated', 'reviewed')",
            name="ck_relationship_validation_status",
        ),
    )
    op.create_index(
        "ix_relationship_source_clause",
        "contract_relationships",
        ["source_clause_id"],
    )
    op.create_index(
        "ix_relationship_target_clause",
        "contract_relationships",
        ["target_clause_id"],
    )
    op.create_index(
        "ix_relationship_type",
        "contract_relationships",
        ["relationship_type"],
    )
    op.create_index(
        "ix_relationship_contract_version",
        "contract_relationships",
        ["contract_version_id"],
    )
    # Add contract_version_id to contract_clauses with FK, using batch mode for SQLite
    with op.batch_alter_table("contract_clauses") as batch_op:
        batch_op.add_column(sa.Column(
            "contract_version_id",
            sa.Integer(),
            nullable=True,
        ))
        batch_op.create_foreign_key(
            "fk_contract_clause_version",
            "contract_versions",
            ["contract_version_id"],
            ["id"],
            ondelete="SET NULL",
        )
    # Populate contract_version_id from each clause's analysis
    op.execute(sa.text("""
        UPDATE contract_clauses
        SET contract_version_id = (
            SELECT cv.contract_version_id
            FROM contract_version_clause_analyses cv
            WHERE cv.id = contract_clauses.analysis_id
        )
    """))


def downgrade() -> None:
    # Pop loss is acceptable for downgrade
    with op.batch_alter_table("contract_clauses") as batch_op:
        batch_op.drop_constraint("fk_contract_clause_version", type_="foreignkey")
        batch_op.drop_column("contract_version_id")
    op.drop_index("ix_relationship_contract_version", table_name="contract_relationships")
    op.drop_index("ix_relationship_type", table_name="contract_relationships")
    op.drop_index("ix_relationship_target_clause", table_name="contract_relationships")
    op.drop_index("ix_relationship_source_clause", table_name="contract_relationships")
    op.drop_table("contract_relationships")