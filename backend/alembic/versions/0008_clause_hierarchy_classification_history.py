"""Add clause hierarchy/classification and immutable extraction history.

Revision ID: 0008_clause_hierarchy_classification_history
Revises: 0007_clause_segmentation
"""
from alembic import op
import sqlalchemy as sa


revision = "0008_clause_hierarchy_classification_history"
down_revision = "0007_clause_segmentation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        # Alembic creates this column as VARCHAR(32), but the retained revision
        # identifier is 44 characters. Widen it before Alembic updates the row.
        op.alter_column(
            "alembic_version",
            "version_num",
            existing_type=sa.String(length=32),
            type_=sa.String(length=64),
            existing_nullable=False,
        )
    if bind.dialect.name == "postgresql":
        op.drop_constraint(
            "contract_version_extractions_contract_version_id_key",
            "contract_version_extractions",
            type_="unique",
        )
    else:
        # The original migration used an unnamed column-level UNIQUE. SQLite
        # reflects it as an anonymous auto-index, so rebuild with an explicit
        # table definition instead of trying to address it by a fabricated name.
        metadata = sa.MetaData()
        extraction_table = sa.Table(
            "contract_version_extractions",
            metadata,
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column(
                "contract_version_id",
                sa.Integer(),
                sa.ForeignKey("contract_versions.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("extracted_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("error", sa.String(length=500), nullable=True),
        )
        sa.Index(
            "uq_extraction_id_version",
            extraction_table.c.id,
            extraction_table.c.contract_version_id,
            unique=True,
        )
        with op.batch_alter_table(
            "contract_version_extractions",
            copy_from=extraction_table,
            recreate="always",
        ):
            pass

    if bind.dialect.name == "postgresql":
        op.drop_constraint(
            "uq_contract_version_structure_version",
            "contract_version_structures",
            type_="unique",
        )
    else:
        with op.batch_alter_table("contract_version_structures") as batch_op:
            batch_op.drop_constraint(
                "uq_contract_version_structure_version", type_="unique"
            )

    op.add_column(
        "contract_versions", sa.Column("current_extraction_id", sa.Integer(), nullable=True)
    )
    if bind.dialect.name == "postgresql":
        op.create_foreign_key(
            "fk_contract_version_current_extraction",
            "contract_versions",
            "contract_version_extractions",
            ["current_extraction_id"],
            ["id"],
            ondelete="SET NULL",
        )
    else:
        with op.batch_alter_table("contract_versions") as batch_op:
            batch_op.create_foreign_key(
                "fk_contract_version_current_extraction",
                "contract_version_extractions",
                ["current_extraction_id"],
                ["id"],
                ondelete="SET NULL",
            )
    op.execute(
        sa.text(
            "UPDATE contract_versions SET current_extraction_id = "
            "(SELECT id FROM contract_version_extractions "
            "WHERE contract_version_id = contract_versions.id AND extracted_at IS NOT NULL "
            "ORDER BY id DESC LIMIT 1)"
        )
    )

    op.add_column(
        "contract_version_clause_analyses",
        sa.Column("classification_ruleset_version", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "contract_version_clause_analyses",
        sa.Column("classified_at", sa.DateTime(timezone=True), nullable=True),
    )
    with op.batch_alter_table("contract_version_clause_analyses") as batch_op:
        batch_op.drop_constraint("ck_clause_analysis_status", type_="check")
        batch_op.create_check_constraint(
            "ck_clause_analysis_status",
            "status IN ('pending', 'processing', 'completed', 'failed', 'superseded')",
        )

    op.add_column("contract_clauses", sa.Column("classification_rule", sa.String(length=64), nullable=True))
    op.add_column("contract_clauses", sa.Column("classification_evidence", sa.Text(), nullable=True))
    op.create_index("ix_contract_version_current_extraction", "contract_versions", ["current_extraction_id"])
    op.create_index("ix_contract_clauses_category", "contract_clauses", ["category"])


def downgrade() -> None:
    bind = op.get_bind()
    multiple_extractions = bind.execute(
        sa.text(
            "SELECT contract_version_id FROM contract_version_extractions "
            "GROUP BY contract_version_id HAVING COUNT(*) > 1 LIMIT 1"
        )
    ).first()
    if multiple_extractions is not None:
        raise RuntimeError(
            "Cannot downgrade while a contract version has historical extraction attempts; "
            "the earlier schema cannot represent that history without discarding data."
        )
    multiple_structures = bind.execute(
        sa.text(
            "SELECT contract_version_id FROM contract_version_structures "
            "GROUP BY contract_version_id HAVING COUNT(*) > 1 LIMIT 1"
        )
    ).first()
    if multiple_structures is not None:
        raise RuntimeError(
            "Cannot downgrade while a contract version has structure history; "
            "the earlier schema cannot represent that history without discarding data."
        )
    op.drop_index("ix_contract_clauses_category", table_name="contract_clauses")
    op.drop_index("ix_contract_version_current_extraction", table_name="contract_versions")
    op.drop_column("contract_clauses", "classification_evidence")
    op.drop_column("contract_clauses", "classification_rule")
    with op.batch_alter_table("contract_version_clause_analyses") as batch_op:
        batch_op.drop_constraint("ck_clause_analysis_status", type_="check")
        batch_op.create_check_constraint(
            "ck_clause_analysis_status",
            "status IN ('pending', 'processing', 'completed', 'failed')",
        )
    op.drop_column("contract_version_clause_analyses", "classified_at")
    op.drop_column("contract_version_clause_analyses", "classification_ruleset_version")
    if bind.dialect.name == "postgresql":
        op.drop_constraint(
            "fk_contract_version_current_extraction",
            "contract_versions",
            type_="foreignkey",
        )
    else:
        with op.batch_alter_table("contract_versions") as batch_op:
            batch_op.drop_constraint(
                "fk_contract_version_current_extraction", type_="foreignkey"
            )
    op.drop_column("contract_versions", "current_extraction_id")
    with op.batch_alter_table("contract_version_structures") as batch_op:
        batch_op.create_unique_constraint(
            "uq_contract_version_structure_version", ["contract_version_id"]
        )
    with op.batch_alter_table("contract_version_extractions") as batch_op:
        batch_op.create_unique_constraint(
            "contract_version_extractions_contract_version_id_key",
            ["contract_version_id"],
        )
