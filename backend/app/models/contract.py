import enum
from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    Index,
    JSON,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.taxonomy import contract_tags


class ContractStatus(str, enum.Enum):
    DRAFT = "Draft"
    ACTIVE = "Active"
    EXPIRED = "Expired"
    TERMINATED = "Terminated"
    ARCHIVED = "Archived"


class DocumentProcessingStatus(str, enum.Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class ExtractionBlockType(str, enum.Enum):
    PAGE = "page"
    PARAGRAPH = "paragraph"
    TABLE = "table"


class StructureRecognitionStatus(str, enum.Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class StructureElementType(str, enum.Enum):
    TITLE = "title"
    HEADING = "heading"
    SECTION = "section"
    SUBSECTION = "subsection"
    PARAGRAPH = "paragraph"
    NUMBERED_LIST = "numbered_list"
    BULLETED_LIST = "bulleted_list"
    TABLE = "table"
    UNCLASSIFIED = "unclassified"


class ExtractionQualityLevel(str, enum.Enum):
    CLEAR = "clear"
    WARNINGS = "warnings"
    INSUFFICIENT = "insufficient"


class QualityWarningSeverity(str, enum.Enum):
    WARNING = "warning"
    ERROR = "error"


class ClauseAnalysisStatus(str, enum.Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    SUPERSEDED = "superseded"


class ClauseClassificationStatus(str, enum.Enum):
    CLASSIFIED = "classified"
    UNCLASSIFIED = "unclassified"


class ClauseSegmentType(str, enum.Enum):
    CLAUSE = "clause"
    UNASSIGNED = "unassigned"


class ClauseReviewStatus(str, enum.Enum):
    NOT_REVIEWED = "not_reviewed"
    REVIEWED = "reviewed"
    NEEDS_REVIEW = "needs_review"


class ClauseCategory(str, enum.Enum):
    DEFINITIONS = "Definitions"
    PARTIES = "Parties"
    SCOPE_OF_SERVICES = "Scope of Services"
    PAYMENT = "Payment"
    TERM_AND_RENEWAL = "Term and Renewal"
    TERMINATION = "Termination"
    CONFIDENTIALITY = "Confidentiality"
    INTELLECTUAL_PROPERTY = "Intellectual Property"
    INDEMNIFICATION = "Indemnification"
    LIMITATION_OF_LIABILITY = "Limitation of Liability"
    WARRANTIES = "Warranties"
    REPRESENTATIONS = "Representations"
    GOVERNING_LAW = "Governing Law"
    DISPUTE_RESOLUTION = "Dispute Resolution"
    FORCE_MAJEURE = "Force Majeure"
    ASSIGNMENT = "Assignment"
    DATA_PROTECTION = "Data Protection"
    NOTICES = "Notices"
    MISCELLANEOUS = "Miscellaneous"
    UNCLASSIFIED = "Unclassified"


class Contract(Base):
    __tablename__ = "contracts"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    client_id: Mapped[int | None] = mapped_column(
        ForeignKey("clients.id", ondelete="RESTRICT"), nullable=True
    )
    effective_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    expiration_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[ContractStatus] = mapped_column(
        Enum(
            ContractStatus,
            name="contract_status",
            native_enum=False,
            values_callable=lambda values: [item.value for item in values],
            create_constraint=True,
        ),
        nullable=False,
    )
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("categories.id", ondelete="RESTRICT"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    client: Mapped["Client | None"] = relationship(back_populates="contracts")
    category: Mapped["Category | None"] = relationship(back_populates="contracts")
    tags: Mapped[list["Tag"]] = relationship(
        secondary=contract_tags, back_populates="contracts"
    )
    versions: Mapped[list["ContractVersion"]] = relationship(
        back_populates="contract", order_by="ContractVersion.version_number"
    )


class ContractVersion(Base):
    __tablename__ = "contract_versions"
    __table_args__ = (
        UniqueConstraint("contract_id", "version_number", name="uq_contract_version_number"),
        Index("ix_contract_version_current_extraction", "current_extraction_id"),
        CheckConstraint("version_number > 0", name="ck_contract_version_positive"),
        CheckConstraint("file_size > 0", name="ck_contract_version_file_size_positive"),
        CheckConstraint(
            "processing_status IN ('pending', 'processing', 'completed', 'failed')",
            name="ck_contract_version_processing_status",
        ),
        ForeignKeyConstraint(
            ["current_extraction_id", "id"],
            ["contract_version_extractions.id", "contract_version_extractions.contract_version_id"],
            name="fk_contract_version_current_extraction_owner",
            deferrable=True,
            initially="DEFERRED",
            use_alter=True,
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    contract_id: Mapped[int] = mapped_column(
        ForeignKey("contracts.id", ondelete="RESTRICT"), nullable=False
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(1024), unique=True, nullable=False)
    content_type: Mapped[str] = mapped_column(String(127), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    processing_status: Mapped[DocumentProcessingStatus] = mapped_column(
        Enum(
            DocumentProcessingStatus,
            name="document_processing_status",
            native_enum=False,
            values_callable=lambda values: [item.value for item in values],
            create_constraint=False,
            length=16,
        ),
        default=DocumentProcessingStatus.PENDING,
        server_default=DocumentProcessingStatus.PENDING.value,
        nullable=False,
    )
    processing_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    processing_completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    processing_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    current_extraction_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "contract_version_extractions.id",
            ondelete="SET NULL",
            name="fk_contract_version_current_extraction",
            use_alter=True,
        ),
        nullable=True,
    )
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    contract: Mapped["Contract"] = relationship(back_populates="versions")
    extractions: Mapped[list["ContractVersionExtraction"]] = relationship(
        back_populates="version",
        cascade="all, delete-orphan",
        foreign_keys="ContractVersionExtraction.contract_version_id",
        order_by="ContractVersionExtraction.id",
    )
    current_extraction: Mapped["ContractVersionExtraction | None"] = relationship(
        foreign_keys=[current_extraction_id],
        post_update=True,
        uselist=False,
        overlaps="extractions,version",
    )
    structures: Mapped[list["ContractVersionStructure"]] = relationship(
        back_populates="version",
        cascade="all, delete-orphan",
        order_by="ContractVersionStructure.id",
    )
    normalization: Mapped["ContractVersionNormalization | None"] = relationship(
        back_populates="version",
        cascade="all, delete-orphan",
        uselist=False,
    )
    quality_assessment: Mapped[
        "ContractVersionQualityAssessment | None"
    ] = relationship(
        back_populates="version",
        cascade="all, delete-orphan",
        uselist=False,
    )
    clause_analyses: Mapped[list["ContractVersionClauseAnalysis"]] = relationship(
        back_populates="version", cascade="all, delete-orphan",
        order_by="ContractVersionClauseAnalysis.id",
    )


class ContractVersionExtraction(Base):
    __tablename__ = "contract_version_extractions"
    __table_args__ = (
        Index("uq_extraction_id_version", "id", "contract_version_id", unique=True),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    contract_version_id: Mapped[int] = mapped_column(
        ForeignKey("contract_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    extracted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)

    version: Mapped[ContractVersion] = relationship(
        back_populates="extractions",
        foreign_keys=[contract_version_id],
        overlaps="current_extraction",
    )
    blocks: Mapped[list["ContractExtractionBlock"]] = relationship(
        back_populates="extraction",
        cascade="all, delete-orphan",
        order_by="ContractExtractionBlock.block_index",
    )
    structure: Mapped["ContractVersionStructure | None"] = relationship(
        back_populates="source_extraction",
        uselist=False,
    )
    normalization: Mapped["ContractVersionNormalization | None"] = relationship(
        back_populates="source_extraction",
        uselist=False,
    )
    quality_assessment: Mapped[
        "ContractVersionQualityAssessment | None"
    ] = relationship(
        back_populates="source_extraction",
        uselist=False,
    )
    clause_analyses: Mapped[list["ContractVersionClauseAnalysis"]] = relationship(
        back_populates="source_extraction", overlaps="version,clause_analyses"
    )


class ContractExtractionBlock(Base):
    __tablename__ = "contract_extraction_blocks"
    __table_args__ = (
        UniqueConstraint(
            "extraction_id", "block_index", name="uq_contract_extraction_block_index"
        ),
        Index("uq_extraction_block_id_extraction", "id", "extraction_id", unique=True),
        CheckConstraint("block_index >= 0", name="ck_extraction_block_index_nonnegative"),
        CheckConstraint(
            "block_type IN ('page', 'paragraph', 'table')",
            name="ck_extraction_block_type",
        ),
        CheckConstraint(
            "page_number IS NULL OR page_number > 0",
            name="ck_extraction_block_page_number_positive",
        ),
        CheckConstraint(
            "list_level IS NULL OR list_level >= 0",
            name="ck_extraction_block_list_level_nonnegative",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    extraction_id: Mapped[int] = mapped_column(
        ForeignKey("contract_version_extractions.id", ondelete="CASCADE"),
        nullable=False,
    )
    block_index: Mapped[int] = mapped_column(Integer, nullable=False)
    block_type: Mapped[ExtractionBlockType] = mapped_column(
        Enum(
            ExtractionBlockType,
            name="extraction_block_type",
            native_enum=False,
            values_callable=lambda values: [item.value for item in values],
            create_constraint=False,
            length=16,
        ),
        nullable=False,
    )
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    paragraph_style: Mapped[str | None] = mapped_column(String(128), nullable=True)
    list_format: Mapped[str | None] = mapped_column(String(32), nullable=True)
    list_level: Mapped[int | None] = mapped_column(Integer, nullable=True)

    extraction: Mapped[ContractVersionExtraction] = relationship(
        back_populates="blocks"
    )
    structure_elements: Mapped[list["ContractStructureElement"]] = relationship(
        back_populates="source_block"
    )
    clause_source_spans: Mapped[list["ContractClauseSourceSpan"]] = relationship(
        back_populates="source_block"
    )


class ContractVersionClauseAnalysis(Base):
    __tablename__ = "contract_version_clause_analyses"
    __table_args__ = (
        UniqueConstraint("id", "contract_version_id", name="uq_clause_analysis_id_version"),
        UniqueConstraint("id", "source_extraction_id", name="uq_clause_analysis_id_extraction"),
        ForeignKeyConstraint(
            ["source_extraction_id", "contract_version_id"],
            ["contract_version_extractions.id", "contract_version_extractions.contract_version_id"],
            name="fk_clause_analysis_extraction_version",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["source_structure_id", "contract_version_id"],
            ["contract_version_structures.id", "contract_version_structures.contract_version_id"],
            name="fk_clause_analysis_structure_version",
        ),
        ForeignKeyConstraint(
            ["source_structure_id", "contract_version_id", "source_extraction_id"],
            [
                "contract_version_structures.id",
                "contract_version_structures.contract_version_id",
                "contract_version_structures.source_extraction_id",
            ],
            name="fk_clause_analysis_structure_extraction",
        ),
        ForeignKeyConstraint(
            ["source_normalization_id", "contract_version_id"],
            ["contract_version_normalizations.id", "contract_version_normalizations.contract_version_id"],
            name="fk_clause_analysis_normalization_version",
        ),
        Index("ix_clause_analysis_version", "contract_version_id"),
        Index("ix_clause_analysis_source_extraction", "source_extraction_id"),
        CheckConstraint("status IN ('pending', 'processing', 'completed', 'failed', 'superseded')", name="ck_clause_analysis_status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    contract_version_id: Mapped[int] = mapped_column(ForeignKey("contract_versions.id", ondelete="CASCADE"), nullable=False)
    source_extraction_id: Mapped[int] = mapped_column(Integer, nullable=False)
    source_structure_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_normalization_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ruleset_version: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[ClauseAnalysisStatus] = mapped_column(
        Enum(ClauseAnalysisStatus, name="clause_analysis_status", native_enum=False,
             values_callable=lambda values: [item.value for item in values], create_constraint=False, length=16),
        nullable=False,
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    failure_detail: Mapped[str | None] = mapped_column(String(500), nullable=True)
    classification_ruleset_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    classified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    version: Mapped[ContractVersion] = relationship(
        back_populates="clause_analyses", foreign_keys=[contract_version_id], overlaps="clause_analyses"
    )
    source_extraction: Mapped[ContractVersionExtraction] = relationship(
        back_populates="clause_analyses", foreign_keys=[source_extraction_id], overlaps="version,clause_analyses"
    )
    clauses: Mapped[list["ContractClause"]] = relationship(
        back_populates="analysis", cascade="all, delete-orphan", order_by="ContractClause.source_order"
    )


class ContractClause(Base):
    __tablename__ = "contract_clauses"
    __table_args__ = (
        UniqueConstraint("analysis_id", "source_order", name="uq_clause_analysis_source_order"),
        UniqueConstraint("id", "analysis_id", name="uq_clause_id_analysis"),
        Index(
            "uq_clause_id_contract_version",
            "id",
            "contract_version_id",
            unique=True,
        ),
        Index("ix_clause_analysis_order", "analysis_id", "source_order"),
        Index("ix_clause_parent", "parent_clause_id"),
        Index("ix_contract_clauses_category", "category"),
        ForeignKeyConstraint(["parent_clause_id", "analysis_id"], ["contract_clauses.id", "contract_clauses.analysis_id"], name="fk_clause_parent_same_analysis", ondelete="CASCADE"),
        CheckConstraint("source_order >= 0", name="ck_clause_source_order_nonnegative"),
        CheckConstraint("hierarchy_level >= 0", name="ck_clause_hierarchy_level_nonnegative"),
        CheckConstraint("boundary_confidence >= 0 AND boundary_confidence <= 1", name="ck_clause_boundary_confidence_range"),
        CheckConstraint("classification_confidence IS NULL OR (classification_confidence >= 0 AND classification_confidence <= 1)", name="ck_clause_classification_confidence_range"),
        CheckConstraint("classification_status IN ('classified', 'unclassified')", name="ck_clause_classification_status"),
        CheckConstraint("segment_type IN ('clause', 'unassigned')", name="ck_clause_segment_type"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    analysis_id: Mapped[int] = mapped_column(ForeignKey("contract_version_clause_analyses.id", ondelete="CASCADE"), nullable=False)
    contract_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("contract_versions.id", ondelete="SET NULL"), nullable=True
    )
    parent_clause_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_order: Mapped[int] = mapped_column(Integer, nullable=False)
    hierarchy_level: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    clause_number: Mapped[str | None] = mapped_column(String(100), nullable=True)
    heading: Mapped[str | None] = mapped_column(String(500), nullable=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str | None] = mapped_column(String(100), nullable=True)
    classification_rule: Mapped[str | None] = mapped_column(String(64), nullable=True)
    classification_evidence: Mapped[str | None] = mapped_column(Text, nullable=True)
    boundary_rule: Mapped[str | None] = mapped_column(String(64), nullable=True)
    boundary_evidence: Mapped[str | None] = mapped_column(Text, nullable=True)
    boundary_uncertainty_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    boundary_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    classification_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    uncertain: Mapped[bool] = mapped_column(nullable=False, default=False)
    classification_status: Mapped[ClauseClassificationStatus] = mapped_column(
        Enum(ClauseClassificationStatus, name="clause_classification_status", native_enum=False,
             values_callable=lambda values: [item.value for item in values], create_constraint=False, length=16), nullable=False,
    )
    segment_type: Mapped[ClauseSegmentType] = mapped_column(
        Enum(ClauseSegmentType, name="clause_segment_type", native_enum=False,
             values_callable=lambda values: [item.value for item in values], create_constraint=False, length=16),
        nullable=False, default=ClauseSegmentType.CLAUSE, server_default=ClauseSegmentType.CLAUSE.value,
    )

    analysis: Mapped[ContractVersionClauseAnalysis] = relationship(back_populates="clauses")
    parent: Mapped["ContractClause | None"] = relationship(
        remote_side="ContractClause.id", back_populates="children", foreign_keys=[parent_clause_id], overlaps="analysis,clauses"
    )
    children: Mapped[list["ContractClause"]] = relationship(
        back_populates="parent", foreign_keys=[parent_clause_id], overlaps="analysis,clauses"
    )
    source_spans: Mapped[list["ContractClauseSourceSpan"]] = relationship(
        back_populates="clause", cascade="all, delete-orphan", order_by="ContractClauseSourceSpan.span_order"
    )
    review_events: Mapped[list["ContractClauseReviewEvent"]] = relationship(
        back_populates="clause",
        cascade="all, delete-orphan",
        order_by="ContractClauseReviewEvent.id",
    )


class ContractClauseSourceSpan(Base):
    __tablename__ = "contract_clause_source_spans"
    __table_args__ = (
        ForeignKeyConstraint(["analysis_id", "source_extraction_id"], ["contract_version_clause_analyses.id", "contract_version_clause_analyses.source_extraction_id"], name="fk_clause_span_analysis_extraction", ondelete="CASCADE"),
        ForeignKeyConstraint(["source_block_id", "source_extraction_id"], ["contract_extraction_blocks.id", "contract_extraction_blocks.extraction_id"], name="fk_clause_span_block_extraction", ondelete="CASCADE"),
        ForeignKeyConstraint(["clause_id", "analysis_id"], ["contract_clauses.id", "contract_clauses.analysis_id"], name="fk_clause_span_clause_analysis", ondelete="CASCADE"),
        UniqueConstraint("clause_id", "span_order", name="uq_clause_span_order"),
        Index(
            "uq_clause_span_id_clause",
            "id",
            "clause_id",
            unique=True,
        ),
        Index("ix_clause_span_source_block", "source_block_id"),
        Index("ix_clause_span_extraction", "source_extraction_id"),
        CheckConstraint("span_order >= 0", name="ck_clause_span_order_nonnegative"),
        CheckConstraint("start_char >= 0 AND end_char > start_char", name="ck_clause_span_offsets_valid"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    clause_id: Mapped[int] = mapped_column(Integer, nullable=False)
    analysis_id: Mapped[int] = mapped_column(Integer, nullable=False)
    source_extraction_id: Mapped[int] = mapped_column(Integer, nullable=False)
    source_block_id: Mapped[int] = mapped_column(Integer, nullable=False)
    span_order: Mapped[int] = mapped_column(Integer, nullable=False)
    start_char: Mapped[int] = mapped_column(Integer, nullable=False, comment="Zero-based Unicode code-point offset into original ContractExtractionBlock.text (inclusive).")
    end_char: Mapped[int] = mapped_column(Integer, nullable=False, comment="Half-open end offset into original ContractExtractionBlock.text (exclusive); never an offset into normalized text.")
    clause: Mapped[ContractClause] = relationship(back_populates="source_spans")
    source_block: Mapped[ContractExtractionBlock] = relationship(back_populates="clause_source_spans")

    @property
    def page_number(self) -> int | None:
        """Page is inherited from the original extraction block; DOCX blocks remain null."""
        return self.source_block.page_number


class ContractClauseReviewEvent(Base):
    """Append-only lawyer review snapshot; never alters automated clause evidence."""

    __tablename__ = "contract_clause_review_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["clause_id", "analysis_id"],
            ["contract_clauses.id", "contract_clauses.analysis_id"],
            name="fk_clause_review_event_clause_analysis",
            ondelete="CASCADE",
        ),
        Index("ix_clause_review_event_clause", "clause_id", "id"),
        Index("ix_clause_review_event_analysis", "analysis_id"),
        CheckConstraint(
            "review_status IN ('reviewed', 'needs_review')",
            name="ck_clause_review_event_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    clause_id: Mapped[int] = mapped_column(Integer, nullable=False)
    analysis_id: Mapped[int] = mapped_column(Integer, nullable=False)
    review_status: Mapped[str] = mapped_column(String(24), nullable=False)
    corrections: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    changed_fields: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    clause: Mapped[ContractClause] = relationship(back_populates="review_events")


class ContractVersionStructure(Base):
    __tablename__ = "contract_version_structures"
    __table_args__ = (
        UniqueConstraint(
            "source_extraction_id", name="uq_contract_version_structure_extraction"
        ),
        Index("uq_structure_id_version", "id", "contract_version_id", unique=True),
        Index(
            "uq_structure_id_version_extraction",
            "id",
            "contract_version_id",
            "source_extraction_id",
            unique=True,
        ),
        CheckConstraint(
            "status IN ('processing', 'completed', 'failed')",
            name="ck_contract_structure_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    contract_version_id: Mapped[int] = mapped_column(
        ForeignKey("contract_versions.id", ondelete="CASCADE"), nullable=False
    )
    source_extraction_id: Mapped[int] = mapped_column(
        ForeignKey("contract_version_extractions.id", ondelete="CASCADE"),
        nullable=False,
    )
    status: Mapped[StructureRecognitionStatus] = mapped_column(
        Enum(
            StructureRecognitionStatus,
            name="structure_recognition_status",
            native_enum=False,
            values_callable=lambda values: [item.value for item in values],
            create_constraint=False,
            length=16,
        ),
        nullable=False,
    )
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    recognized_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    version: Mapped[ContractVersion] = relationship(back_populates="structures")
    source_extraction: Mapped[ContractVersionExtraction] = relationship(
        back_populates="structure"
    )
    normalization: Mapped["ContractVersionNormalization | None"] = relationship(
        back_populates="source_structure",
        uselist=False,
    )
    quality_assessment: Mapped[
        "ContractVersionQualityAssessment | None"
    ] = relationship(
        back_populates="source_structure",
        uselist=False,
    )
    elements: Mapped[list["ContractStructureElement"]] = relationship(
        back_populates="structure",
        cascade="all, delete-orphan",
        order_by=(
            "ContractStructureElement.block_order, "
            "ContractStructureElement.element_order"
        ),
    )


class ContractStructureElement(Base):
    __tablename__ = "contract_structure_elements"
    __table_args__ = (
        UniqueConstraint(
            "structure_id",
            "block_order",
            "element_order",
            name="uq_contract_structure_source_order",
        ),
        CheckConstraint("block_order >= 0", name="ck_structure_block_order_nonnegative"),
        CheckConstraint(
            "element_order >= 0", name="ck_structure_element_order_nonnegative"
        ),
        CheckConstraint(
            "hierarchy_level >= 0", name="ck_structure_hierarchy_level_nonnegative"
        ),
        CheckConstraint(
            "page_number IS NULL OR page_number > 0",
            name="ck_structure_page_number_positive",
        ),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_structure_confidence_range",
        ),
        CheckConstraint(
            "element_type IN "
            "('title', 'heading', 'section', 'subsection', 'paragraph', "
            "'numbered_list', 'bulleted_list', 'table', 'unclassified')",
            name="ck_structure_element_type",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    structure_id: Mapped[int] = mapped_column(
        ForeignKey("contract_version_structures.id", ondelete="CASCADE"),
        nullable=False,
    )
    source_block_id: Mapped[int] = mapped_column(
        ForeignKey("contract_extraction_blocks.id", ondelete="CASCADE"),
        nullable=False,
    )
    block_order: Mapped[int] = mapped_column(Integer, nullable=False)
    element_order: Mapped[int] = mapped_column(Integer, nullable=False)
    element_type: Mapped[StructureElementType] = mapped_column(
        Enum(
            StructureElementType,
            name="structure_element_type",
            native_enum=False,
            values_callable=lambda values: [item.value for item in values],
            create_constraint=False,
            length=24,
        ),
        nullable=False,
    )
    text: Mapped[str] = mapped_column(Text, nullable=False)
    section_number: Mapped[str | None] = mapped_column(String(100), nullable=True)
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("contract_structure_elements.id", ondelete="CASCADE"),
        nullable=True,
    )
    hierarchy_level: Mapped[int] = mapped_column(Integer, nullable=False)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    uncertain: Mapped[bool] = mapped_column(nullable=False)

    structure: Mapped[ContractVersionStructure] = relationship(
        back_populates="elements"
    )
    source_block: Mapped[ContractExtractionBlock] = relationship(
        back_populates="structure_elements"
    )
    parent: Mapped["ContractStructureElement | None"] = relationship(
        remote_side="ContractStructureElement.id",
        back_populates="children",
    )
    children: Mapped[list["ContractStructureElement"]] = relationship(
        back_populates="parent"
    )
    normalization_links: Mapped[
        list["ContractNormalizedBlockStructureElement"]
    ] = relationship(
        back_populates="structure_element",
        cascade="all, delete-orphan",
    )


class ContractVersionNormalization(Base):
    __tablename__ = "contract_version_normalizations"
    __table_args__ = (
        UniqueConstraint(
            "contract_version_id", name="uq_contract_version_normalization_version"
        ),
        UniqueConstraint(
            "source_extraction_id",
            name="uq_contract_version_normalization_extraction",
        ),
        UniqueConstraint(
            "source_structure_id",
            name="uq_contract_version_normalization_structure",
        ),
        Index("uq_normalization_id_version", "id", "contract_version_id", unique=True),
        CheckConstraint(
            "status IN ('processing', 'completed', 'failed')",
            name="ck_contract_normalization_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    contract_version_id: Mapped[int] = mapped_column(
        ForeignKey("contract_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    source_extraction_id: Mapped[int] = mapped_column(
        ForeignKey("contract_version_extractions.id", ondelete="CASCADE"),
        nullable=False,
    )
    source_structure_id: Mapped[int | None] = mapped_column(
        ForeignKey("contract_version_structures.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[DocumentProcessingStatus] = mapped_column(
        Enum(
            DocumentProcessingStatus,
            name="text_normalization_status",
            native_enum=False,
            values_callable=lambda values: [item.value for item in values],
            create_constraint=False,
            length=16,
        ),
        nullable=False,
    )
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    ruleset_version: Mapped[str] = mapped_column(String(32), nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    version: Mapped[ContractVersion] = relationship(back_populates="normalization")
    source_extraction: Mapped[ContractVersionExtraction] = relationship(
        back_populates="normalization"
    )
    source_structure: Mapped[ContractVersionStructure | None] = relationship(
        back_populates="normalization"
    )
    blocks: Mapped[list["ContractNormalizedBlock"]] = relationship(
        back_populates="normalization",
        cascade="all, delete-orphan",
        order_by="ContractNormalizedBlock.unit_index",
    )


class ContractNormalizedBlock(Base):
    __tablename__ = "contract_normalized_blocks"
    __table_args__ = (
        UniqueConstraint(
            "normalization_id",
            "source_extraction_block_id",
            name="uq_normalized_block_source",
        ),
        UniqueConstraint(
            "normalization_id",
            "unit_index",
            name="uq_normalized_block_unit_index",
        ),
        CheckConstraint("unit_index >= 0", name="ck_normalized_unit_index_nonnegative"),
        CheckConstraint("block_order >= 0", name="ck_normalized_block_order_nonnegative"),
        CheckConstraint(
            "page_number IS NULL OR page_number > 0",
            name="ck_normalized_page_number_positive",
        ),
        CheckConstraint(
            "block_type IN ('page', 'paragraph', 'table')",
            name="ck_normalized_block_type",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    normalization_id: Mapped[int] = mapped_column(
        ForeignKey("contract_version_normalizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    source_extraction_block_id: Mapped[int] = mapped_column(
        ForeignKey("contract_extraction_blocks.id", ondelete="CASCADE"),
        nullable=False,
    )
    unit_index: Mapped[int] = mapped_column(Integer, nullable=False)
    block_order: Mapped[int] = mapped_column(Integer, nullable=False)
    block_type: Mapped[ExtractionBlockType] = mapped_column(
        Enum(
            ExtractionBlockType,
            name="normalized_block_type",
            native_enum=False,
            values_callable=lambda values: [item.value for item in values],
            create_constraint=False,
            length=16,
        ),
        nullable=False,
    )
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    normalized_text: Mapped[str] = mapped_column(Text, nullable=False)

    normalization: Mapped[ContractVersionNormalization] = relationship(
        back_populates="blocks"
    )
    source_extraction_block: Mapped[ContractExtractionBlock] = relationship()
    source_structure_elements: Mapped[
        list["ContractNormalizedBlockStructureElement"]
    ] = relationship(
        back_populates="normalized_block",
        cascade="all, delete-orphan",
        order_by="ContractNormalizedBlockStructureElement.element_order",
    )


class ContractNormalizedBlockStructureElement(Base):
    __tablename__ = "contract_normalized_block_structure_elements"
    __table_args__ = (
        UniqueConstraint(
            "normalized_block_id",
            "structure_element_id",
            name="uq_normalized_structure_element_link",
        ),
        UniqueConstraint(
            "normalized_block_id",
            "element_order",
            name="uq_normalized_structure_element_order",
        ),
        CheckConstraint(
            "element_order >= 0",
            name="ck_normalized_structure_element_order_nonnegative",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    normalized_block_id: Mapped[int] = mapped_column(
        ForeignKey("contract_normalized_blocks.id", ondelete="CASCADE"),
        nullable=False,
    )
    structure_element_id: Mapped[int] = mapped_column(
        ForeignKey("contract_structure_elements.id", ondelete="CASCADE"),
        nullable=False,
    )
    element_order: Mapped[int] = mapped_column(Integer, nullable=False)

    normalized_block: Mapped[ContractNormalizedBlock] = relationship(
        back_populates="source_structure_elements"
    )
    structure_element: Mapped[ContractStructureElement] = relationship()


class ContractVersionQualityAssessment(Base):
    __tablename__ = "contract_version_quality_assessments"
    __table_args__ = (
        UniqueConstraint(
            "contract_version_id", name="uq_contract_version_quality_assessment"
        ),
        UniqueConstraint(
            "source_extraction_id",
            name="uq_contract_quality_assessment_extraction",
        ),
        CheckConstraint(
            "status IN ('processing', 'completed', 'failed')",
            name="ck_contract_quality_assessment_status",
        ),
        UniqueConstraint(
            "source_structure_id",
            name="uq_contract_quality_assessment_structure",
        ),
        CheckConstraint(
            "quality_level IS NULL OR quality_level IN "
            "('clear', 'warnings', 'insufficient')",
            name="ck_contract_quality_level",
        ),
        CheckConstraint(
            "block_count >= 0",
            name="ck_contract_quality_block_count_nonnegative",
        ),
        CheckConstraint(
            "non_whitespace_char_count >= 0",
            name="ck_contract_quality_char_count_nonnegative",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    contract_version_id: Mapped[int] = mapped_column(
        ForeignKey("contract_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    source_extraction_id: Mapped[int] = mapped_column(
        ForeignKey("contract_version_extractions.id", ondelete="CASCADE"),
        nullable=False,
    )
    source_structure_id: Mapped[int | None] = mapped_column(
        ForeignKey("contract_version_structures.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[DocumentProcessingStatus] = mapped_column(
        Enum(
            DocumentProcessingStatus,
            name="quality_assessment_processing_status",
            native_enum=False,
            values_callable=lambda values: [item.value for item in values],
            create_constraint=False,
            length=16,
        ),
        nullable=False,
    )
    quality_level: Mapped[ExtractionQualityLevel | None] = mapped_column(
        Enum(
            ExtractionQualityLevel,
            name="extraction_quality_level",
            native_enum=False,
            values_callable=lambda values: [item.value for item in values],
            create_constraint=False,
            length=16,
        ),
        nullable=True,
    )
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    block_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    non_whitespace_char_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    assessed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    version: Mapped[ContractVersion] = relationship(
        back_populates="quality_assessment"
    )
    source_extraction: Mapped[ContractVersionExtraction] = relationship(
        back_populates="quality_assessment"
    )
    source_structure: Mapped[ContractVersionStructure | None] = relationship(
        back_populates="quality_assessment"
    )
    warnings: Mapped[list["ContractQualityWarning"]] = relationship(
        back_populates="assessment",
        cascade="all, delete-orphan",
        order_by="ContractQualityWarning.warning_index",
    )


class ContractQualityWarning(Base):
    __tablename__ = "contract_quality_warnings"
    __table_args__ = (
        UniqueConstraint(
            "assessment_id",
            "warning_index",
            name="uq_contract_quality_warning_index",
        ),
        CheckConstraint(
            "warning_index >= 0",
            name="ck_contract_quality_warning_index_nonnegative",
        ),
        CheckConstraint(
            "severity IN ('warning', 'error')",
            name="ck_contract_quality_warning_severity",
        ),
        CheckConstraint(
            "page_number IS NULL OR page_number > 0",
            name="ck_contract_quality_warning_page_positive",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    assessment_id: Mapped[int] = mapped_column(
        ForeignKey("contract_version_quality_assessments.id", ondelete="CASCADE"),
        nullable=False,
    )
    warning_index: Mapped[int] = mapped_column(Integer, nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[QualityWarningSeverity] = mapped_column(
        Enum(
            QualityWarningSeverity,
            name="quality_warning_severity",
            native_enum=False,
            values_callable=lambda values: [item.value for item in values],
            create_constraint=False,
            length=16,
        ),
        nullable=False,
    )
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    source_extraction_block_id: Mapped[int | None] = mapped_column(
        ForeignKey("contract_extraction_blocks.id", ondelete="SET NULL"),
        nullable=True,
    )
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)

    assessment: Mapped[ContractVersionQualityAssessment] = relationship(
        back_populates="warnings"
    )
    source_extraction_block: Mapped[ContractExtractionBlock | None] = relationship()
