import enum
from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from app.models.contract import (
    ContractStatus,
    DocumentProcessingStatus,
    ExtractionBlockType,
    ExtractionQualityLevel,
    QualityWarningSeverity,
    StructureElementType,
    StructureRecognitionStatus,
)


NonEmptyName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
ClientName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
ContractTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class ClientCreate(BaseModel):
    name: ClientName


class ClientUpdate(BaseModel):
    name: ClientName


class ClientRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    created_at: datetime
    updated_at: datetime


class SuggestionStatus(str, enum.Enum):
    SUGGESTED = "suggested"
    UNAVAILABLE = "unavailable"
    AMBIGUOUS = "ambiguous"


class TextFieldSuggestion(BaseModel):
    value: str | None
    status: SuggestionStatus
    reason: str | None = None


class DateFieldSuggestion(BaseModel):
    value: date | None
    status: SuggestionStatus
    reason: str | None = None


class ContractMetadataSuggestions(BaseModel):
    title: TextFieldSuggestion
    client: TextFieldSuggestion
    effective_date: DateFieldSuggestion
    expiration_date: DateFieldSuggestion


class MetadataSuggestionsRead(BaseModel):
    suggestions: ContractMetadataSuggestions


class CategoryCreate(BaseModel):
    name: NonEmptyName


class CategoryUpdate(BaseModel):
    name: NonEmptyName


class CategoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    created_at: datetime


class TagCreate(BaseModel):
    name: NonEmptyName


class TagRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    created_at: datetime


class ContractVersionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    version_number: int
    original_filename: str
    content_type: str
    file_size: int
    sha256: str
    processing_status: DocumentProcessingStatus
    processing_started_at: datetime | None
    processing_completed_at: datetime | None
    processing_error: str | None
    uploaded_at: datetime


class ExtractedTextBlockRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    block_index: int
    block_type: ExtractionBlockType
    page_number: int | None
    text: str
    paragraph_style: str | None
    list_format: str | None
    list_level: int | None


class ContractVersionExtractionRead(BaseModel):
    contract_id: int
    version_id: int
    status: DocumentProcessingStatus
    extracted_at: datetime
    error: str | None
    blocks: list[ExtractedTextBlockRead]


class ContractStructureElementRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source_block_id: int
    block_order: int
    element_order: int
    element_type: StructureElementType
    text: str
    section_number: str | None
    parent_id: int | None
    hierarchy_level: int
    page_number: int | None
    confidence: float
    uncertain: bool


class ContractVersionStructureRead(BaseModel):
    contract_id: int
    version_id: int
    source_extraction_id: int
    status: StructureRecognitionStatus
    error: str | None
    started_at: datetime | None
    recognized_at: datetime | None
    elements: list[ContractStructureElementRead]


class ContractNormalizedBlockRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source_extraction_block_id: int
    unit_index: int
    block_order: int
    block_type: ExtractionBlockType
    page_number: int | None
    normalized_text: str
    source_structure_element_ids: list[int]


class ContractVersionNormalizationRead(BaseModel):
    contract_id: int
    version_id: int
    source_extraction_id: int
    source_structure_id: int | None
    status: DocumentProcessingStatus
    error: str | None
    ruleset_version: str
    started_at: datetime | None
    completed_at: datetime | None
    blocks: list[ContractNormalizedBlockRead]


class ContractQualityWarningRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    warning_index: int
    code: str
    severity: QualityWarningSeverity
    explanation: str
    source_extraction_block_id: int | None
    page_number: int | None


class ContractVersionQualityAssessmentRead(BaseModel):
    contract_id: int
    version_id: int
    source_extraction_id: int
    source_structure_id: int | None
    status: DocumentProcessingStatus
    quality_level: ExtractionQualityLevel | None
    error: str | None
    block_count: int | None
    non_whitespace_char_count: int | None
    started_at: datetime | None
    assessed_at: datetime | None
    scope_note: str
    warnings: list[ContractQualityWarningRead]


class ContractRead(BaseModel):
    id: int
    title: str
    client_id: int | None
    client: ClientRead | None
    effective_date: date | None
    expiration_date: date | None
    status: ContractStatus
    category_id: int | None
    category: CategoryRead | None
    tags: list[TagRead]
    version_count: int
    created_at: datetime
    updated_at: datetime


class ContractUpdate(BaseModel):
    title: ContractTitle | None = None
    client_id: int | None = Field(default=None, ge=1)
    effective_date: date | None = None
    expiration_date: date | None = None
    status: ContractStatus | None = None
    category_id: int | None = Field(default=None, ge=1)
    tag_ids: list[int] | None = None

    @field_validator("tag_ids")
    @classmethod
    def tag_ids_must_be_unique(cls, value: list[int] | None) -> list[int] | None:
        if value is not None and len(value) != len(set(value)):
            raise ValueError("tag_ids must not contain duplicates.")
        if value is not None and any(tag_id < 1 for tag_id in value):
            raise ValueError("tag_ids must contain positive integers.")
        return value


class ContractTagUpdate(BaseModel):
    tag_ids: list[int]

    @field_validator("tag_ids")
    @classmethod
    def tag_ids_must_be_unique(cls, value: list[int]) -> list[int]:
        if len(value) != len(set(value)):
            raise ValueError("tag_ids must not contain duplicates.")
        if any(tag_id < 1 for tag_id in value):
            raise ValueError("tag_ids must contain positive integers.")
        return value
