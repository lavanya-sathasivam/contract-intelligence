"""Add Phase 4 risk assessments, findings, evidence, and review events.

Revision ID: 0012_risk_intelligence
Revises: 0011_clause_lawyer_review
"""
import sqlalchemy as sa
from alembic import op


revision = "0012_risk_intelligence"
down_revision = "0011_clause_lawyer_review"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "contract_version_risk_assessments",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("contract_version_id", sa.Integer(), nullable=False),
        sa.Column("clause_analysis_id", sa.Integer(), nullable=False),
        sa.Column("source_extraction_id", sa.Integer(), nullable=False),
        sa.Column("taxonomy_version", sa.String(length=32), nullable=False),
        sa.Column("ruleset_version", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failure_detail", sa.String(length=500), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'processing', 'completed', 'failed', 'superseded')",
            name="ck_risk_assessment_status",
        ),
        sa.ForeignKeyConstraint(
            ["contract_version_id"],
            ["contract_versions.id"],
            name="fk_contract_version_risk_assessment_version",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["clause_analysis_id", "contract_version_id"],
            [
                "contract_version_clause_analyses.id",
                "contract_version_clause_analyses.contract_version_id",
            ],
            name="fk_risk_assessment_analysis_version",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["clause_analysis_id", "source_extraction_id"],
            [
                "contract_version_clause_analyses.id",
                "contract_version_clause_analyses.source_extraction_id",
            ],
            name="fk_risk_assessment_analysis_extraction",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("id", "contract_version_id", name="uq_risk_assessment_id_version"),
        sa.UniqueConstraint("id", "source_extraction_id", name="uq_risk_assessment_id_extraction"),
        sa.UniqueConstraint("id", "clause_analysis_id", name="uq_risk_assessment_id_analysis"),
    )
    op.create_index(
        "ix_risk_assessment_version", "contract_version_risk_assessments", ["contract_version_id"]
    )
    op.create_index(
        "ix_risk_assessment_analysis", "contract_version_risk_assessments", ["clause_analysis_id"]
    )
    op.create_index(
        "ix_risk_assessment_extraction",
        "contract_version_risk_assessments",
        ["source_extraction_id"],
    )

    op.create_table(
        "contract_risk_findings",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("assessment_id", sa.Integer(), nullable=False),
        sa.Column("clause_analysis_id", sa.Integer(), nullable=False),
        sa.Column("clause_id", sa.Integer(), nullable=False),
        sa.Column("rule_id", sa.String(length=32), nullable=False),
        sa.Column("rule_version", sa.String(length=32), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("matched_conditions", sa.JSON(), nullable=False),
        sa.Column("provisional_severity", sa.String(length=16), nullable=False),
        sa.Column("confidence", sa.String(length=16), nullable=False),
        sa.Column("uncertainty_codes", sa.JSON(), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.CheckConstraint(
            "provisional_severity IN ('low', 'medium', 'high', 'critical', 'unknown')",
            name="ck_risk_finding_severity",
        ),
        sa.CheckConstraint(
            "confidence IN ('strong', 'moderate')",
            name="ck_risk_finding_confidence",
        ),
        sa.CheckConstraint(
            "category IN ('liability_exclusions', 'indemnification', 'termination_renewal', "
            "'payment_financial_terms', 'warranties_remedies', 'intellectual_property', "
            "'confidentiality_data_handling', 'dispute_resolution_governing_law')",
            name="ck_risk_finding_category",
        ),
        sa.ForeignKeyConstraint(
            ["assessment_id", "clause_analysis_id"],
            [
                "contract_version_risk_assessments.id",
                "contract_version_risk_assessments.clause_analysis_id",
            ],
            name="fk_risk_finding_assessment_analysis",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["clause_id", "clause_analysis_id"],
            ["contract_clauses.id", "contract_clauses.analysis_id"],
            name="fk_risk_finding_clause_analysis",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "assessment_id", "fingerprint", name="uq_risk_finding_assessment_fingerprint"
        ),
        sa.UniqueConstraint("id", "assessment_id", name="uq_risk_finding_id_assessment"),
    )
    op.create_index(
        "ix_risk_finding_assessment_clause",
        "contract_risk_findings",
        ["assessment_id", "clause_id"],
    )
    op.create_index(
        "ix_risk_finding_assessment_rule", "contract_risk_findings", ["assessment_id", "rule_id"]
    )

    op.create_table(
        "contract_risk_finding_evidence",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("finding_id", sa.Integer(), nullable=False),
        sa.Column("assessment_id", sa.Integer(), nullable=False),
        sa.Column("clause_analysis_id", sa.Integer(), nullable=False),
        sa.Column("source_clause_id", sa.Integer(), nullable=True),
        sa.Column("source_extraction_id", sa.Integer(), nullable=False),
        sa.Column("source_block_id", sa.Integer(), nullable=False),
        sa.Column("evidence_order", sa.Integer(), nullable=False),
        sa.Column(
            "start_char",
            sa.Integer(),
            nullable=False,
            comment="Zero-based Unicode code-point offset into original ContractExtractionBlock.text (inclusive).",
        ),
        sa.Column(
            "end_char",
            sa.Integer(),
            nullable=False,
            comment="Half-open end offset into original ContractExtractionBlock.text (exclusive); never an offset into normalized or joined clause text.",
        ),
        sa.Column("excerpt", sa.Text(), nullable=False),
        sa.Column("condition_code", sa.String(length=64), nullable=False),
        sa.CheckConstraint(
            "evidence_order >= 0", name="ck_risk_evidence_order_nonnegative"
        ),
        sa.CheckConstraint(
            "start_char >= 0 AND end_char > start_char",
            name="ck_risk_evidence_offsets_valid",
        ),
        sa.ForeignKeyConstraint(
            ["finding_id", "assessment_id"],
            ["contract_risk_findings.id", "contract_risk_findings.assessment_id"],
            name="fk_risk_evidence_finding_assessment",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["assessment_id", "source_extraction_id"],
            [
                "contract_version_risk_assessments.id",
                "contract_version_risk_assessments.source_extraction_id",
            ],
            name="fk_risk_evidence_assessment_extraction",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["assessment_id", "clause_analysis_id"],
            [
                "contract_version_risk_assessments.id",
                "contract_version_risk_assessments.clause_analysis_id",
            ],
            name="fk_risk_evidence_assessment_analysis",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_block_id", "source_extraction_id"],
            ["contract_extraction_blocks.id", "contract_extraction_blocks.extraction_id"],
            name="fk_risk_evidence_block_extraction",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_clause_id", "clause_analysis_id"],
            ["contract_clauses.id", "contract_clauses.analysis_id"],
            name="fk_risk_evidence_source_clause_analysis",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("finding_id", "evidence_order", name="uq_risk_evidence_order"),
    )
    op.create_index("ix_risk_evidence_finding", "contract_risk_finding_evidence", ["finding_id"])
    op.create_index(
        "ix_risk_evidence_source_block", "contract_risk_finding_evidence", ["source_block_id"]
    )
    op.create_index(
        "ix_risk_evidence_source_clause", "contract_risk_finding_evidence", ["source_clause_id"]
    )

    op.create_table(
        "contract_risk_review_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("finding_id", sa.Integer(), nullable=False),
        sa.Column("assessment_id", sa.Integer(), nullable=False),
        sa.Column("decision", sa.String(length=24), nullable=False),
        sa.Column("annotation", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "decision IN ('confirmed', 'dismissed', 'needs_more_context')",
            name="ck_risk_review_event_decision",
        ),
        sa.ForeignKeyConstraint(
            ["finding_id", "assessment_id"],
            ["contract_risk_findings.id", "contract_risk_findings.assessment_id"],
            name="fk_risk_review_event_finding_assessment",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_risk_review_event_finding", "contract_risk_review_events", ["finding_id", "id"]
    )
    op.create_index(
        "ix_risk_review_event_assessment", "contract_risk_review_events", ["assessment_id"]
    )


def downgrade() -> None:
    bind = op.get_bind()
    for table in (
        "contract_version_risk_assessments",
        "contract_risk_findings",
        "contract_risk_finding_evidence",
        "contract_risk_review_events",
    ):
        count = bind.execute(sa.text(f"SELECT COUNT(*) FROM {table}")).scalar()
        if count:
            raise RuntimeError(
                "Cannot downgrade while risk assessments exist; "
                "refusing to destroy risk data (M2 D11)."
            )
    op.drop_index("ix_risk_review_event_assessment", table_name="contract_risk_review_events")
    op.drop_index("ix_risk_review_event_finding", table_name="contract_risk_review_events")
    op.drop_table("contract_risk_review_events")
    op.drop_index("ix_risk_evidence_source_clause", table_name="contract_risk_finding_evidence")
    op.drop_index("ix_risk_evidence_source_block", table_name="contract_risk_finding_evidence")
    op.drop_index("ix_risk_evidence_finding", table_name="contract_risk_finding_evidence")
    op.drop_table("contract_risk_finding_evidence")
    op.drop_index("ix_risk_finding_assessment_rule", table_name="contract_risk_findings")
    op.drop_index("ix_risk_finding_assessment_clause", table_name="contract_risk_findings")
    op.drop_table("contract_risk_findings")
    op.drop_index("ix_risk_assessment_extraction", table_name="contract_version_risk_assessments")
    op.drop_index("ix_risk_assessment_analysis", table_name="contract_version_risk_assessments")
    op.drop_index("ix_risk_assessment_version", table_name="contract_version_risk_assessments")
    op.drop_table("contract_version_risk_assessments")
