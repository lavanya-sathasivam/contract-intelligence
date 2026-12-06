import enum
from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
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
        CheckConstraint("version_number > 0", name="ck_contract_version_positive"),
        CheckConstraint("file_size > 0", name="ck_contract_version_file_size_positive"),
        CheckConstraint(
            "processing_status IN ('pending', 'processing', 'completed', 'failed')",
            name="ck_contract_version_processing_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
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
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    contract: Mapped["Contract"] = relationship(back_populates="versions")
    extraction: Mapped["ContractVersionExtraction | None"] = relationship(
        back_populates="version",
        cascade="all, delete-orphan",
        uselist=False,
    )
    structure: Mapped["ContractVersionStructure | None"] = relationship(
        back_populates="version",
        cascade="all, delete-orphan",
        uselist=False,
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


class ContractVersionExtraction(Base):
    __tablename__ = "contract_version_extractions"

    id: Mapped[int] = mapped_column(primary_key=True)
    contract_version_id: Mapped[int] = mapped_column(
        ForeignKey("contract_versions.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    extracted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)

    version: Mapped[ContractVersion] = relationship(back_populates="extraction")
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


class ContractExtractionBlock(Base):
    __tablename__ = "contract_extraction_blocks"
    __table_args__ = (
        UniqueConstraint(
            "extraction_id", "block_index", name="uq_contract_extraction_block_index"
        ),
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


class ContractVersionStructure(Base):
    __tablename__ = "contract_version_structures"
    __table_args__ = (
        UniqueConstraint(
            "contract_version_id", name="uq_contract_version_structure_version"
        ),
        UniqueConstraint(
            "source_extraction_id", name="uq_contract_version_structure_extraction"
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

    version: Mapped[ContractVersion] = relationship(back_populates="structure")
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
