import enum
from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from pydantic import model_validator

from app.models.contract import (
    ClauseAnalysisStatus,
    ClauseCategory,
    ClauseClassificationStatus,
    ClauseReviewStatus,
    ClauseSegmentType,
    ContractStatus,
    DocumentProcessingStatus,
    ExtractionBlockType,
    ExtractionQualityLevel,
    QualityWarningSeverity,
    StructureElementType,
    StructureRecognitionStatus,
)
from app.models.risk import (
    RiskAssessmentStatus,
    RiskConfidence,
    RiskProvisionalSeverity,
    RiskReviewDecision,
    RiskTaxonomyCategory,
)


class ContractClauseSourceSpanRead(BaseModel):
    """Offsets are zero-based Unicode code points into original block text; end is exclusive."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    source_block_id: int
    span_order: int
    start_char: int
    end_char: int
    page_number: int | None


class ContractClauseSourceSpanInput(BaseModel):
    """Half-open offsets into the original block, measured in Unicode code points."""
    source_block_id: int = Field(ge=1)
    span_order: int = Field(ge=0)
    start_char: int = Field(ge=0)
    end_char: int = Field(gt=0)

    @model_validator(mode="after")
    def non_empty_range(self):
        if self.end_char <= self.start_char:
            raise ValueError("end_char must be greater than start_char")
        return self

    def validate_original_text(self, text: str) -> "ContractClauseSourceSpanInput":
        if self.end_char > len(text):
            raise ValueError("end_char exceeds the original extraction block text length")
        return self


class ContractClauseRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    parent_clause_id: int | None
    source_order: int
    hierarchy_level: int
    clause_number: str | None
    heading: str | None
    text: str
    # Keep legacy M1 category values readable; M3 writes values from ClauseCategory.
    category: str | None
    classification_rule: str | None
    classification_evidence: str | None
    boundary_rule: str | None
    boundary_evidence: str | None
    boundary_uncertainty_reason: str | None
    boundary_confidence: float
    classification_confidence: float | None
    uncertain: bool
    classification_status: ClauseClassificationStatus
    segment_type: ClauseSegmentType
    source_spans: list[ContractClauseSourceSpanRead]


class ContractSourceCoverageRangeRead(BaseModel):
    start_char: int
    end_char: int
    clause_id: int | None
    source_order: int | None
    segment_type: ClauseSegmentType | None


class ContractSourceBlockCoverageRead(BaseModel):
    source_block_id: int
    block_index: int
    page_number: int | None
    text_length: int
    represented_ranges: list[ContractSourceCoverageRangeRead]
    unassigned_ranges: list[ContractSourceCoverageRangeRead]
    uncovered_ranges: list[tuple[int, int]]
    uncovered_non_whitespace_char_count: int


class ContractVersionClauseAnalysisRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    contract_version_id: int
    source_extraction_id: int
    source_structure_id: int | None
    source_normalization_id: int | None
    ruleset_version: str
    status: ClauseAnalysisStatus
    started_at: datetime
    completed_at: datetime | None
    failure_detail: str | None
    classification_ruleset_version: str | None
    classified_at: datetime | None
    clauses: list[ContractClauseRead]
    source_coverage_status: str = "invalid"
    source_coverage_errors: list[str] = Field(default_factory=list)
    source_coverage: list[ContractSourceBlockCoverageRead] = Field(default_factory=list)


class ContractVersionClauseStatusRead(BaseModel):
    contract_id: int
    version_id: int
    source_extraction_id: int
    status: ClauseAnalysisStatus
    latest_attempt_id: int | None
    failure_detail: str | None
    current_analysis: ContractVersionClauseAnalysisRead | None
    analysis_history: list[ContractVersionClauseAnalysisRead] = Field(default_factory=list)


class ContractClauseReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    review_status: ClauseReviewStatus
    category: ClauseCategory | None = None
    heading: str | None = Field(default=None, max_length=500)
    parent_clause_id: int | None = Field(default=None, ge=1)
    corrected_text: str | None = Field(default=None, max_length=2_000_000)


class ContractClauseReviewEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    clause_id: int
    analysis_id: int
    review_status: ClauseReviewStatus
    corrections: dict[str, object]
    changed_fields: list[str]
    created_at: datetime


class ContractClauseReviewRead(BaseModel):
    contract_id: int
    version_id: int
    clause_id: int
    analysis_id: int
    is_current: bool
    review_status: ClauseReviewStatus | None
    corrections: dict[str, object]
    history: list[ContractClauseReviewEventRead]


class ContractVersionClauseReviewsRead(BaseModel):
    contract_id: int
    version_id: int
    analysis_id: int | None
    is_current: bool
    clauses: list[ContractClauseReviewRead]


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


class ContractRiskAssessmentSummaryRead(BaseModel):
    """Assessment provenance only; there is no aggregate risk score."""

    id: int
    contract_id: int
    version_id: int
    clause_analysis_id: int
    source_extraction_id: int
    taxonomy_version: str
    ruleset_version: str
    status: RiskAssessmentStatus
    started_at: datetime
    completed_at: datetime | None
    failure_detail: str | None
    finding_count: int
    is_current: bool


class ContractRiskAssessmentRead(ContractRiskAssessmentSummaryRead):
    pass


class ContractVersionRiskAssessmentStatusRead(BaseModel):
    contract_id: int
    version_id: int
    source_extraction_id: int | None
    current_analysis_id: int | None
    current_assessment_id: int | None
    is_current: bool
    latest_attempt_id: int | None
    latest_attempt_status: RiskAssessmentStatus | None
    latest_attempt_failure_detail: str | None
    assessment_history: list[ContractRiskAssessmentSummaryRead] = Field(
        default_factory=list
    )


class ContractRiskEvidenceRead(BaseModel):
    """Original-source fragment; offsets are code points and end_char is exclusive."""

    id: int
    finding_id: int
    assessment_id: int
    clause_analysis_id: int
    source_clause_id: int | None
    effective_clause_id: int
    effective_clause_number: str | None
    effective_clause_heading: str | None
    source_clause_number: str | None
    source_clause_heading: str | None
    source_extraction_id: int
    source_block_id: int
    source_block_index: int
    page_number: int | None
    evidence_order: int
    start_char: int
    end_char: int
    excerpt: str
    condition_code: str


class ContractRiskReviewEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    finding_id: int
    assessment_id: int
    decision: RiskReviewDecision
    annotation: str | None
    created_at: datetime


class ContractRiskFindingRead(BaseModel):
    """Deterministic finding plus its source evidence and append-only reviews."""

    id: int
    assessment_id: int
    clause_analysis_id: int
    clause_id: int
    clause_number: str | None
    clause_heading: str | None
    clause_text: str
    rule_id: str
    rule_version: str
    category: RiskTaxonomyCategory
    explanation: str
    matched_conditions: list[str]
    provisional_severity: RiskProvisionalSeverity
    confidence: RiskConfidence
    uncertainty_codes: list[str]
    fingerprint: str
    evidence: list[ContractRiskEvidenceRead]
    latest_review: ContractRiskReviewEventRead | None
    review_count: int
    review_history: list[ContractRiskReviewEventRead]


class ContractRiskReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: RiskReviewDecision
    annotation: str | None = Field(default=None, max_length=5000)

    @field_validator("annotation")
    @classmethod
    def annotation_must_not_be_blank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("annotation must not be blank.")
        return value


class ContractRiskFindingReviewsRead(BaseModel):
    contract_id: int
    version_id: int
    assessment_id: int
    finding_id: int
    latest_decision: RiskReviewDecision | None
    latest_annotation: str | None
    history: list[ContractRiskReviewEventRead]
