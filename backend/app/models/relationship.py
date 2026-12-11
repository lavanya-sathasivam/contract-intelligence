import enum
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    func,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class RelationshipType(str, enum.Enum):
    """Controlled vocabulary for typed, directed clause relationships.

    Each variant represents a legally distinct relationship category.
    Directionality matters: (source, target) is not the same as (target, source).
    """

    CLAUSE_TO_CLAUSE = "clause-to-clause"
    CLAUSE_TO_OBLIGATION = "clause-to-obligation"
    CLAUSE_TO_CONDITION = "clause-to-condition"
    CLAUSE_TO_CONSEQUENCE = "clause-to-consequence"
    DEPENDENCY = "dependency"
    REFERENCE = "reference"
    EXCEPTION = "exception"
    AMENDMENT = "amendment"


class ContractRelationship(Base):
    """A typed, directed relationship between two contract clauses.

    Relationships are always owned by a contract version. Composite foreign
    keys require the source clause, target clause, evidence span, and analysis
    to belong to that same contract version, so cross-contract and
    cross-version references are rejected by the database.

    Evidence provenance is captured via source_span_id (pointing to a
    contract_clause_source_span) or evidence_ref, never fabricated.

    Confidence represents match-strength on a calibrated scale; it is NOT a
    probability unless statistically validated through M2+ procedures.
    """

    __tablename__ = "contract_relationships"

    __table_args__ = (
        Index("ix_relationship_source_clause", "source_clause_id"),
        Index("ix_relationship_target_clause", "target_clause_id"),
        Index("ix_relationship_type", "relationship_type"),
        Index("ix_relationship_contract_version", "contract_version_id"),
        UniqueConstraint(
            "contract_version_id", "source_clause_id", "target_clause_id",
            "relationship_type", name="uq_relationship_contract_source_target_type"
        ),
        # Ownership is enforced by composite foreign keys. A relationship may
        # only reference clauses, evidence, and an analysis that all belong to
        # the same contract version as the relationship itself. SQLite enforces
        # these constraints when PRAGMA foreign_keys=ON (the application engine
        # enables it), and PostgreSQL enforces them unconditionally.
        ForeignKeyConstraint(
            ["source_clause_id", "contract_version_id"],
            ["contract_clauses.id", "contract_clauses.contract_version_id"],
            name="fk_relationship_source_clause_version",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["target_clause_id", "contract_version_id"],
            ["contract_clauses.id", "contract_clauses.contract_version_id"],
            name="fk_relationship_target_clause_version",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["source_span_id", "source_clause_id"],
            [
                "contract_clause_source_spans.id",
                "contract_clause_source_spans.clause_id",
            ],
            name="fk_relationship_source_span_clause",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["analysis_id", "contract_version_id"],
            [
                "contract_version_clause_analyses.id",
                "contract_version_clause_analyses.contract_version_id",
            ],
            name="fk_relationship_analysis_version",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "source_clause_id != target_clause_id",
            name="ck_relationship_source_not_target",
        ),
        CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="ck_relationship_confidence_range",
        ),
        CheckConstraint(
            "relationship_type IN ('clause-to-clause', 'clause-to-obligation', "
            "'clause-to-condition', 'clause-to-consequence', 'dependency', "
            "'reference', 'exception', 'amendment')",
            name="ck_relationship_type",
        ),
        CheckConstraint(
            "validation_status IN ('pending', 'validated', 'invalidated', 'reviewed')",
            name="ck_relationship_validation_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    contract_version_id: Mapped[int] = mapped_column(
        ForeignKey(
            "contract_versions.id",
            ondelete="CASCADE",
            name="fk_relationship_contract_version",
        ),
        nullable=False,
    )
    source_clause_id: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )
    target_clause_id: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )
    relationship_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
    )
    direction: Mapped[str | None] = mapped_column(
        String(16),
        nullable=True,
        comment="Document-order direction: forward when the target follows "
                "the source, backward when it precedes it.",
    )
    detection_provenance: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        comment="Stable identifier of the detector that produced this row.",
    )
    evidence_ref: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
        comment="Reference to supporting evidence (e.g., source span ID, clause ID, "
                "extraction block).",
    )
    source_span_id: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )
    analysis_id: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )
    confidence: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
        comment="Match-strength confidence. NULL if not calibrated. "
                "NOT a probability unless statistically validated.",
    )
    validation_status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="pending",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    # Relationships for ORM navigation
    # Foreign keys are used for source_clause_id, target_clause_id, and
    # source_span_id; back_populates are omitted to avoid conflicts with
    # existing mappers (ContractClause parent/children, ContractClauseSourceSpan).
    # Navigation can be achieved via joins if needed.
    contract_version: Mapped["ContractVersion"] = relationship()


class ValidationStatus(str, enum.Enum):
    """Validation lifecycle status for a relationship."""

    PENDING = "pending"
    VALIDATED = "validated"
    INVALIDATED = "invalidated"
    REVIEWED = "reviewed"