import enum
from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Enum,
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

    extraction: Mapped[ContractVersionExtraction] = relationship(
        back_populates="blocks"
    )
