import enum
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class RiskAssessmentStatus(str, enum.Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    SUPERSEDED = "superseded"


class RiskProvisionalSeverity(str, enum.Enum):
    """Provisional review priority only; never a legal-impact rating."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"
    UNKNOWN = "unknown"


class RiskConfidence(str, enum.Enum):
    """Persistable confidence levels only. Weak matches are never persisted (M2 D3)."""

    STRONG = "strong"
    MODERATE = "moderate"


class RiskTaxonomyCategory(str, enum.Enum):
    LIABILITY_EXCLUSIONS = "liability_exclusions"
    INDEMNIFICATION = "indemnification"
    TERMINATION_RENEWAL = "termination_renewal"
    PAYMENT_FINANCIAL_TERMS = "payment_financial_terms"
    WARRANTIES_REMEDIES = "warranties_remedies"
    INTELLECTUAL_PROPERTY = "intellectual_property"
    CONFIDENTIALITY_DATA_HANDLING = "confidentiality_data_handling"
    DISPUTE_RESOLUTION_GOVERNING_LAW = "dispute_resolution_governing_law"


class RiskReviewDecision(str, enum.Enum):
    CONFIRMED = "confirmed"
    DISMISSED = "dismissed"
    NEEDS_MORE_CONTEXT = "needs_more_context"


def _enum_column(enum_type, name, length, nullable=False):
    return mapped_column(
        Enum(
            enum_type,
            name=name,
            native_enum=False,
            values_callable=lambda values: [item.value for item in values],
            create_constraint=False,
            length=length,
        ),
        nullable=nullable,
    )


class ContractVersionRiskAssessment(Base):
    """One immutable risk assessment run over one exact completed clause analysis (M2 §2.1)."""

    __tablename__ = "contract_version_risk_assessments"
    __table_args__ = (
        UniqueConstraint("id", "contract_version_id", name="uq_risk_assessment_id_version"),
        UniqueConstraint("id", "source_extraction_id", name="uq_risk_assessment_id_extraction"),
        UniqueConstraint("id", "clause_analysis_id", name="uq_risk_assessment_id_analysis"),
        ForeignKeyConstraint(
            ["clause_analysis_id", "contract_version_id"],
            ["contract_version_clause_analyses.id", "contract_version_clause_analyses.contract_version_id"],
            name="fk_risk_assessment_analysis_version",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["clause_analysis_id", "source_extraction_id"],
            ["contract_version_clause_analyses.id", "contract_version_clause_analyses.source_extraction_id"],
            name="fk_risk_assessment_analysis_extraction",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "status IN ('pending', 'processing', 'completed', 'failed', 'superseded')",
            name="ck_risk_assessment_status",
        ),
        Index("ix_risk_assessment_version", "contract_version_id"),
        Index("ix_risk_assessment_analysis", "clause_analysis_id"),
        Index("ix_risk_assessment_extraction", "source_extraction_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    contract_version_id: Mapped[int] = mapped_column(
        ForeignKey(
            "contract_versions.id",
            ondelete="CASCADE",
            name="fk_contract_version_risk_assessment_version",
        ),
        nullable=False,
    )
    clause_analysis_id: Mapped[int] = mapped_column(Integer, nullable=False)
    source_extraction_id: Mapped[int] = mapped_column(Integer, nullable=False)
    taxonomy_version: Mapped[str] = mapped_column(String(32), nullable=False)
    ruleset_version: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[RiskAssessmentStatus] = _enum_column(
        RiskAssessmentStatus, "risk_assessment_status", 16
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    failure_detail: Mapped[str | None] = mapped_column(String(500), nullable=True)

    findings: Mapped[list["ContractRiskFinding"]] = relationship(
        back_populates="assessment",
        cascade="all, delete-orphan",
        foreign_keys="ContractRiskFinding.assessment_id",
        order_by="ContractRiskFinding.id",
    )


class ContractRiskFinding(Base):
    """Automated deterministic finding. Human review never writes to this table (M2 §2.2)."""

    __tablename__ = "contract_risk_findings"
    __table_args__ = (
        ForeignKeyConstraint(
            ["assessment_id", "clause_analysis_id"],
            ["contract_version_risk_assessments.id", "contract_version_risk_assessments.clause_analysis_id"],
            name="fk_risk_finding_assessment_analysis",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["clause_id", "clause_analysis_id"],
            ["contract_clauses.id", "contract_clauses.analysis_id"],
            name="fk_risk_finding_clause_analysis",
            ondelete="CASCADE",
        ),
        UniqueConstraint("assessment_id", "fingerprint", name="uq_risk_finding_assessment_fingerprint"),
        UniqueConstraint("id", "assessment_id", name="uq_risk_finding_id_assessment"),
        CheckConstraint(
            "provisional_severity IN ('low', 'medium', 'high', 'critical', 'unknown')",
            name="ck_risk_finding_severity",
        ),
        CheckConstraint(
            "confidence IN ('strong', 'moderate')",
            name="ck_risk_finding_confidence",
        ),
        CheckConstraint(
            "category IN ('liability_exclusions', 'indemnification', 'termination_renewal', "
            "'payment_financial_terms', 'warranties_remedies', 'intellectual_property', "
            "'confidentiality_data_handling', 'dispute_resolution_governing_law')",
            name="ck_risk_finding_category",
        ),
        Index("ix_risk_finding_assessment_clause", "assessment_id", "clause_id"),
        Index("ix_risk_finding_assessment_rule", "assessment_id", "rule_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    assessment_id: Mapped[int] = mapped_column(Integer, nullable=False)
    clause_analysis_id: Mapped[int] = mapped_column(Integer, nullable=False)
    clause_id: Mapped[int] = mapped_column(Integer, nullable=False)
    rule_id: Mapped[str] = mapped_column(String(32), nullable=False)
    rule_version: Mapped[str] = mapped_column(String(32), nullable=False)
    category: Mapped[RiskTaxonomyCategory] = _enum_column(
        RiskTaxonomyCategory, "risk_taxonomy_category", 64
    )
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    matched_conditions: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    provisional_severity: Mapped[RiskProvisionalSeverity] = _enum_column(
        RiskProvisionalSeverity, "risk_provisional_severity", 16
    )
    confidence: Mapped[RiskConfidence] = _enum_column(RiskConfidence, "risk_confidence", 16)
    uncertainty_codes: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)

    assessment: Mapped["ContractVersionRiskAssessment"] = relationship(
        back_populates="findings", foreign_keys=[assessment_id]
    )
    evidence: Mapped[list["ContractRiskFindingEvidence"]] = relationship(
        back_populates="finding",
        cascade="all, delete-orphan",
        foreign_keys="ContractRiskFindingEvidence.finding_id",
        order_by="ContractRiskFindingEvidence.evidence_order",
    )
    review_events: Mapped[list["ContractRiskReviewEvent"]] = relationship(
        back_populates="finding",
        cascade="all, delete-orphan",
        foreign_keys="ContractRiskReviewEvent.finding_id",
        order_by="ContractRiskReviewEvent.id",
    )


class ContractRiskFindingEvidence(Base):
    """One original-source evidence fragment for a finding (M2 §2.3, §4.3)."""

    __tablename__ = "contract_risk_finding_evidence"
    __table_args__ = (
        ForeignKeyConstraint(
            ["finding_id", "assessment_id"],
            ["contract_risk_findings.id", "contract_risk_findings.assessment_id"],
            name="fk_risk_evidence_finding_assessment",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["assessment_id", "source_extraction_id"],
            ["contract_version_risk_assessments.id", "contract_version_risk_assessments.source_extraction_id"],
            name="fk_risk_evidence_assessment_extraction",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["assessment_id", "clause_analysis_id"],
            ["contract_version_risk_assessments.id", "contract_version_risk_assessments.clause_analysis_id"],
            name="fk_risk_evidence_assessment_analysis",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["source_block_id", "source_extraction_id"],
            ["contract_extraction_blocks.id", "contract_extraction_blocks.extraction_id"],
            name="fk_risk_evidence_block_extraction",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["source_clause_id", "clause_analysis_id"],
            ["contract_clauses.id", "contract_clauses.analysis_id"],
            name="fk_risk_evidence_source_clause_analysis",
            ondelete="CASCADE",
        ),
        UniqueConstraint("finding_id", "evidence_order", name="uq_risk_evidence_order"),
        CheckConstraint("evidence_order >= 0", name="ck_risk_evidence_order_nonnegative"),
        CheckConstraint(
            "start_char >= 0 AND end_char > start_char",
            name="ck_risk_evidence_offsets_valid",
        ),
        Index("ix_risk_evidence_finding", "finding_id"),
        Index("ix_risk_evidence_source_block", "source_block_id"),
        Index("ix_risk_evidence_source_clause", "source_clause_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    finding_id: Mapped[int] = mapped_column(Integer, nullable=False)
    assessment_id: Mapped[int] = mapped_column(Integer, nullable=False)
    clause_analysis_id: Mapped[int] = mapped_column(Integer, nullable=False)
    # Nullable iff the fragment belongs to the finding's own clause (M2 D5).
    source_clause_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_extraction_id: Mapped[int] = mapped_column(Integer, nullable=False)
    source_block_id: Mapped[int] = mapped_column(Integer, nullable=False)
    evidence_order: Mapped[int] = mapped_column(Integer, nullable=False)
    start_char: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        comment="Zero-based Unicode code-point offset into original ContractExtractionBlock.text (inclusive).",
    )
    end_char: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        comment="Half-open end offset into original ContractExtractionBlock.text (exclusive); never an offset into normalized or joined clause text.",
    )
    excerpt: Mapped[str] = mapped_column(Text, nullable=False)
    condition_code: Mapped[str] = mapped_column(String(64), nullable=False)

    finding: Mapped["ContractRiskFinding"] = relationship(
        back_populates="evidence", foreign_keys=[finding_id]
    )
    source_block: Mapped["ContractExtractionBlock"] = relationship(foreign_keys=[source_block_id])

    @property
    def page_number(self) -> int | None:
        """Page is inherited from the original extraction block; DOCX blocks remain null."""
        return self.source_block.page_number


class ContractRiskReviewEvent(Base):
    """Append-only reviewer decision about a finding; never alters automated data (M2 §2.4)."""

    __tablename__ = "contract_risk_review_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["finding_id", "assessment_id"],
            ["contract_risk_findings.id", "contract_risk_findings.assessment_id"],
            name="fk_risk_review_event_finding_assessment",
            ondelete="CASCADE",
        ),
        Index("ix_risk_review_event_finding", "finding_id", "id"),
        Index("ix_risk_review_event_assessment", "assessment_id"),
        CheckConstraint(
            "decision IN ('confirmed', 'dismissed', 'needs_more_context')",
            name="ck_risk_review_event_decision",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    finding_id: Mapped[int] = mapped_column(Integer, nullable=False)
    assessment_id: Mapped[int] = mapped_column(Integer, nullable=False)
    decision: Mapped[RiskReviewDecision] = _enum_column(
        RiskReviewDecision, "risk_review_decision", 24
    )
    annotation: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    finding: Mapped["ContractRiskFinding"] = relationship(
        back_populates="review_events", foreign_keys=[finding_id]
    )
