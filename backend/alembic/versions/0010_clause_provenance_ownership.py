"""Enforce extraction and structure provenance ownership.

Revision ID: 0010_clause_provenance_ownership
Revises: 0009_clause_source_evidence
"""
from alembic import op


revision = "0010_clause_provenance_ownership"
down_revision = "0009_clause_source_evidence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "uq_structure_id_version_extraction",
        "contract_version_structures",
        ["id", "contract_version_id", "source_extraction_id"],
        unique=True,
    )
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.create_foreign_key(
            "fk_contract_version_current_extraction_owner",
            "contract_versions",
            "contract_version_extractions",
            ["current_extraction_id", "id"],
            ["id", "contract_version_id"],
            deferrable=True,
            initially="DEFERRED",
        )
        op.create_foreign_key(
            "fk_clause_analysis_structure_extraction",
            "contract_version_clause_analyses",
            "contract_version_structures",
            ["source_structure_id", "contract_version_id", "source_extraction_id"],
            ["id", "contract_version_id", "source_extraction_id"],
        )
    else:
        with op.batch_alter_table("contract_versions") as batch_op:
            batch_op.create_foreign_key(
                "fk_contract_version_current_extraction_owner",
                "contract_version_extractions",
                ["current_extraction_id", "id"],
                ["id", "contract_version_id"],
                deferrable=True,
                initially="DEFERRED",
            )
        with op.batch_alter_table("contract_version_clause_analyses") as batch_op:
            batch_op.create_foreign_key(
                "fk_clause_analysis_structure_extraction",
                "contract_version_structures",
                ["source_structure_id", "contract_version_id", "source_extraction_id"],
                ["id", "contract_version_id", "source_extraction_id"],
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.drop_constraint(
            "fk_clause_analysis_structure_extraction",
            "contract_version_clause_analyses",
            type_="foreignkey",
        )
        op.drop_constraint(
            "fk_contract_version_current_extraction_owner",
            "contract_versions",
            type_="foreignkey",
        )
    else:
        with op.batch_alter_table("contract_version_clause_analyses") as batch_op:
            batch_op.drop_constraint(
                "fk_clause_analysis_structure_extraction", type_="foreignkey"
            )
        with op.batch_alter_table("contract_versions") as batch_op:
            batch_op.drop_constraint(
                "fk_contract_version_current_extraction_owner", type_="foreignkey"
            )
    op.drop_index(
        "uq_structure_id_version_extraction",
        table_name="contract_version_structures",
    )
