"""Enforce contract-version ownership for relationships.

Revision ID: 0014_relationship_ownership_constraints
Revises: 0013_relationship_taxonomy
Create Date: 2026-12-11 00:00:00.000000

The relationship taxonomy added in 0013 referenced clauses and evidence with
single-column foreign keys. Those keys prove that the referenced rows exist,
but they do not prove that the rows belong to the relationship's contract
version. This migration adds the composite keys and parent unique indexes
needed to enforce ownership in both SQLite and PostgreSQL.
"""

from alembic import op
import sqlalchemy as sa


revision = "0014_relationship_ownership_constraints"
down_revision = "0013_relationship_taxonomy"
branch_labels = None
depends_on = None


def _backfill_clause_versions() -> None:
    """Populate contract_clauses.contract_version_id from its analysis."""
    op.execute(
        sa.text(
            """
            UPDATE contract_clauses
            SET contract_version_id = (
                SELECT a.contract_version_id
                FROM contract_version_clause_analyses AS a
                WHERE a.id = contract_clauses.analysis_id
            )
            WHERE contract_version_id IS NULL
            """
        )
    )


def _assert_relationship_ownership_is_consistent() -> None:
    """Fail safely instead of creating constraints over invalid legacy rows.

    The old schema allowed relationships to point at clauses, evidence, or an
    analysis from another contract version. Such rows cannot be repaired
    automatically without changing legal meaning, so the migration raises a
    clear error and leaves the data untouched.
    """
    bind = op.get_bind()
    invalid_count = bind.execute(
        sa.text(
            """
            SELECT COUNT(*)
            FROM contract_relationships AS r
            LEFT JOIN contract_clauses AS s ON s.id = r.source_clause_id
            LEFT JOIN contract_clauses AS t ON t.id = r.target_clause_id
            LEFT JOIN contract_clause_source_spans AS sp
                ON sp.id = r.source_span_id
            LEFT JOIN contract_version_clause_analyses AS a
                ON a.id = r.analysis_id
            WHERE s.id IS NULL
               OR t.id IS NULL
               OR s.contract_version_id IS NULL
               OR s.contract_version_id != r.contract_version_id
               OR t.contract_version_id IS NULL
               OR t.contract_version_id != r.contract_version_id
               OR (
                    r.source_span_id IS NOT NULL
                    AND (sp.id IS NULL OR sp.clause_id != r.source_clause_id)
               )
               OR (
                    r.analysis_id IS NOT NULL
                    AND (
                        a.id IS NULL
                        OR a.contract_version_id != r.contract_version_id
                    )
               )
            """
        )
    ).scalar_one()
    if invalid_count:
        raise RuntimeError(
            "refusing to add relationship ownership constraints: "
            f"{invalid_count} existing relationship row(s) reference a clause, "
            "evidence span, or analysis outside the relationship's contract "
            "version. Repair or remove those rows before upgrading."
        )


def _add_parent_unique_indexes() -> None:
    # A unique index is a valid composite-FK parent key in SQLite and
    # PostgreSQL. Using indexes avoids rebuilding the parent tables, which
    # would fail on SQLite when foreign-key enforcement is active and
    # relationship rows already reference those tables.
    op.create_index(
        "uq_clause_id_contract_version",
        "contract_clauses",
        ["id", "contract_version_id"],
        unique=True,
    )
    op.create_index(
        "uq_clause_span_id_clause",
        "contract_clause_source_spans",
        ["id", "clause_id"],
        unique=True,
    )


def _drop_parent_unique_indexes() -> None:
    op.drop_index(
        "uq_clause_span_id_clause", table_name="contract_clause_source_spans"
    )
    op.drop_index(
        "uq_clause_id_contract_version", table_name="contract_clauses"
    )


def upgrade() -> None:
    _backfill_clause_versions()
    _assert_relationship_ownership_is_consistent()
    _add_parent_unique_indexes()

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.drop_constraint(
            "fk_relationship_source_clause",
            "contract_relationships",
            type_="foreignkey",
        )
        op.drop_constraint(
            "fk_relationship_target_clause",
            "contract_relationships",
            type_="foreignkey",
        )
        op.drop_constraint(
            "fk_relationship_source_span",
            "contract_relationships",
            type_="foreignkey",
        )
        op.drop_constraint(
            "fk_relationship_analysis",
            "contract_relationships",
            type_="foreignkey",
        )
        op.create_foreign_key(
            "fk_relationship_source_clause_version",
            "contract_relationships",
            "contract_clauses",
            ["source_clause_id", "contract_version_id"],
            ["id", "contract_version_id"],
            ondelete="RESTRICT",
        )
        op.create_foreign_key(
            "fk_relationship_target_clause_version",
            "contract_relationships",
            "contract_clauses",
            ["target_clause_id", "contract_version_id"],
            ["id", "contract_version_id"],
            ondelete="RESTRICT",
        )
        op.create_foreign_key(
            "fk_relationship_source_span_clause",
            "contract_relationships",
            "contract_clause_source_spans",
            ["source_span_id", "source_clause_id"],
            ["id", "clause_id"],
            ondelete="RESTRICT",
        )
        op.create_foreign_key(
            "fk_relationship_analysis_version",
            "contract_relationships",
            "contract_version_clause_analyses",
            ["analysis_id", "contract_version_id"],
            ["id", "contract_version_id"],
            ondelete="RESTRICT",
        )
    else:
        with op.batch_alter_table("contract_relationships") as batch_op:
            batch_op.drop_constraint(
                "fk_relationship_source_clause", type_="foreignkey"
            )
            batch_op.drop_constraint(
                "fk_relationship_target_clause", type_="foreignkey"
            )
            batch_op.drop_constraint(
                "fk_relationship_source_span", type_="foreignkey"
            )
            batch_op.drop_constraint("fk_relationship_analysis", type_="foreignkey")
            batch_op.create_foreign_key(
                "fk_relationship_source_clause_version",
                "contract_clauses",
                ["source_clause_id", "contract_version_id"],
                ["id", "contract_version_id"],
                ondelete="RESTRICT",
            )
            batch_op.create_foreign_key(
                "fk_relationship_target_clause_version",
                "contract_clauses",
                ["target_clause_id", "contract_version_id"],
                ["id", "contract_version_id"],
                ondelete="RESTRICT",
            )
            batch_op.create_foreign_key(
                "fk_relationship_source_span_clause",
                "contract_clause_source_spans",
                ["source_span_id", "source_clause_id"],
                ["id", "clause_id"],
                ondelete="RESTRICT",
            )
            batch_op.create_foreign_key(
                "fk_relationship_analysis_version",
                "contract_version_clause_analyses",
                ["analysis_id", "contract_version_id"],
                ["id", "contract_version_id"],
                ondelete="RESTRICT",
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.drop_constraint(
            "fk_relationship_analysis_version",
            "contract_relationships",
            type_="foreignkey",
        )
        op.drop_constraint(
            "fk_relationship_source_span_clause",
            "contract_relationships",
            type_="foreignkey",
        )
        op.drop_constraint(
            "fk_relationship_target_clause_version",
            "contract_relationships",
            type_="foreignkey",
        )
        op.drop_constraint(
            "fk_relationship_source_clause_version",
            "contract_relationships",
            type_="foreignkey",
        )
        op.create_foreign_key(
            "fk_relationship_source_clause",
            "contract_relationships",
            "contract_clauses",
            ["source_clause_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        op.create_foreign_key(
            "fk_relationship_target_clause",
            "contract_relationships",
            "contract_clauses",
            ["target_clause_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        op.create_foreign_key(
            "fk_relationship_source_span",
            "contract_relationships",
            "contract_clause_source_spans",
            ["source_span_id"],
            ["id"],
            ondelete="SET NULL",
        )
        op.create_foreign_key(
            "fk_relationship_analysis",
            "contract_relationships",
            "contract_version_clause_analyses",
            ["analysis_id"],
            ["id"],
            ondelete="SET NULL",
        )
    else:
        with op.batch_alter_table("contract_relationships") as batch_op:
            batch_op.drop_constraint(
                "fk_relationship_analysis_version", type_="foreignkey"
            )
            batch_op.drop_constraint(
                "fk_relationship_source_span_clause", type_="foreignkey"
            )
            batch_op.drop_constraint(
                "fk_relationship_target_clause_version", type_="foreignkey"
            )
            batch_op.drop_constraint(
                "fk_relationship_source_clause_version", type_="foreignkey"
            )
            batch_op.create_foreign_key(
                "fk_relationship_source_clause",
                "contract_clauses",
                ["source_clause_id"],
                ["id"],
                ondelete="RESTRICT",
            )
            batch_op.create_foreign_key(
                "fk_relationship_target_clause",
                "contract_clauses",
                ["target_clause_id"],
                ["id"],
                ondelete="RESTRICT",
            )
            batch_op.create_foreign_key(
                "fk_relationship_source_span",
                "contract_clause_source_spans",
                ["source_span_id"],
                ["id"],
                ondelete="SET NULL",
            )
            batch_op.create_foreign_key(
                "fk_relationship_analysis",
                "contract_version_clause_analyses",
                ["analysis_id"],
                ["id"],
                ondelete="SET NULL",
            )

    _drop_parent_unique_indexes()
