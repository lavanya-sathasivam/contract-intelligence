export type ContractStatus =
  | "Draft"
  | "Active"
  | "Expired"
  | "Terminated"
  | "Archived";

export interface ClientRead {
  id: number;
  name: string;
  created_at: string;
  updated_at: string;
}

export interface CategoryRead {
  id: number;
  name: string;
  created_at: string;
}

export interface TagRead {
  id: number;
  name: string;
  created_at: string;
}

export interface NamedResourceInput {
  name: string;
}

export interface ContractRead {
  id: number;
  title: string;
  client_id: number | null;
  client: ClientRead | null;
  effective_date: string | null;
  expiration_date: string | null;
  status: ContractStatus;
  category_id: number | null;
  category: CategoryRead | null;
  tags: TagRead[];
  version_count: number;
  created_at: string;
  updated_at: string;
}

export interface ContractVersionRead {
  id: number;
  version_number: number;
  original_filename: string;
  content_type: string;
  file_size: number;
  sha256: string;
  processing_status: DocumentProcessingStatus;
  processing_started_at: string | null;
  processing_completed_at: string | null;
  processing_error: string | null;
  uploaded_at: string;
}

export type DocumentProcessingStatus =
  | "pending"
  | "processing"
  | "completed"
  | "failed";

export interface ExtractedTextBlockRead {
  block_index: number;
  block_type: "page" | "paragraph" | "table";
  page_number: number | null;
  text: string;
  paragraph_style: string | null;
  list_format: string | null;
  list_level: number | null;
}

export interface ContractVersionExtractionRead {
  contract_id: number;
  version_id: number;
  status: DocumentProcessingStatus;
  extracted_at: string;
  error: string | null;
  blocks: ExtractedTextBlockRead[];
}

export type StructureElementType =
  | "title"
  | "heading"
  | "section"
  | "subsection"
  | "paragraph"
  | "numbered_list"
  | "bulleted_list"
  | "table"
  | "unclassified";

export interface ContractStructureElementRead {
  id: number;
  source_block_id: number;
  block_order: number;
  element_order: number;
  element_type: StructureElementType;
  text: string;
  section_number: string | null;
  parent_id: number | null;
  hierarchy_level: number;
  page_number: number | null;
  confidence: number;
  uncertain: boolean;
}

export interface ContractVersionStructureRead {
  contract_id: number;
  version_id: number;
  source_extraction_id: number;
  status: "pending" | "processing" | "completed" | "failed";
  error: string | null;
  started_at: string | null;
  recognized_at: string | null;
  elements: ContractStructureElementRead[];
}

export interface ContractNormalizedBlockRead {
  id: number;
  source_extraction_block_id: number;
  unit_index: number;
  block_order: number;
  block_type: "page" | "paragraph" | "table";
  page_number: number | null;
  normalized_text: string;
  source_structure_element_ids: number[];
}

export interface ContractVersionNormalizationRead {
  contract_id: number;
  version_id: number;
  source_extraction_id: number;
  source_structure_id: number | null;
  status: DocumentProcessingStatus;
  error: string | null;
  ruleset_version: string;
  started_at: string | null;
  completed_at: string | null;
  blocks: ContractNormalizedBlockRead[];
}

export interface ContractQualityWarningRead {
  id: number;
  warning_index: number;
  code: string;
  severity: "warning" | "error";
  explanation: string;
  source_extraction_block_id: number | null;
  page_number: number | null;
}

export interface ContractVersionQualityAssessmentRead {
  contract_id: number;
  version_id: number;
  source_extraction_id: number;
  source_structure_id: number | null;
  status: DocumentProcessingStatus;
  quality_level: "clear" | "warnings" | "insufficient" | null;
  error: string | null;
  block_count: number | null;
  non_whitespace_char_count: number | null;
  started_at: string | null;
  assessed_at: string | null;
  scope_note: string;
  warnings: ContractQualityWarningRead[];
}

export type ClauseAnalysisStatus =
  | "pending"
  | "processing"
  | "completed"
  | "failed"
  | "superseded";

export type ClauseClassificationStatus = "classified" | "unclassified";
export type ClauseSegmentType = "clause" | "unassigned";
export type ClauseReviewStatus = "reviewed" | "needs_review";

export interface ContractClauseSourceSpanRead {
  id: number;
  source_block_id: number;
  span_order: number;
  start_char: number;
  end_char: number;
  page_number: number | null;
}

export interface ContractClauseRead {
  id: number;
  parent_clause_id: number | null;
  source_order: number;
  hierarchy_level: number;
  clause_number: string | null;
  heading: string | null;
  text: string;
  category: string | null;
  classification_rule: string | null;
  classification_evidence: string | null;
  boundary_rule: string | null;
  boundary_evidence: string | null;
  boundary_uncertainty_reason: string | null;
  boundary_confidence: number;
  classification_confidence: number | null;
  uncertain: boolean;
  classification_status: ClauseClassificationStatus;
  segment_type: ClauseSegmentType;
  source_spans: ContractClauseSourceSpanRead[];
}

export interface ContractSourceCoverageRangeRead {
  start_char: number;
  end_char: number;
  clause_id: number | null;
  source_order: number | null;
  segment_type: ClauseSegmentType | null;
}

export interface ContractSourceBlockCoverageRead {
  source_block_id: number;
  block_index: number;
  page_number: number | null;
  text_length: number;
  represented_ranges: ContractSourceCoverageRangeRead[];
  unassigned_ranges: ContractSourceCoverageRangeRead[];
  uncovered_ranges: [number, number][];
  uncovered_non_whitespace_char_count: number;
}

export interface ContractVersionClauseAnalysisRead {
  id: number;
  contract_version_id: number;
  source_extraction_id: number;
  source_structure_id: number | null;
  source_normalization_id: number | null;
  ruleset_version: string;
  status: ClauseAnalysisStatus;
  started_at: string;
  completed_at: string | null;
  failure_detail: string | null;
  classification_ruleset_version: string | null;
  classified_at: string | null;
  clauses: ContractClauseRead[];
  source_coverage_status: string;
  source_coverage_errors: string[];
  source_coverage: ContractSourceBlockCoverageRead[];
}

export interface ContractVersionClauseStatusRead {
  contract_id: number;
  version_id: number;
  source_extraction_id: number;
  status: ClauseAnalysisStatus;
  latest_attempt_id: number | null;
  failure_detail: string | null;
  current_analysis: ContractVersionClauseAnalysisRead | null;
  analysis_history: ContractVersionClauseAnalysisRead[];
}

export interface ContractClauseReviewEventRead {
  id: number;
  clause_id: number;
  analysis_id: number;
  review_status: ClauseReviewStatus;
  corrections: Record<string, string | number | null>;
  changed_fields: string[];
  created_at: string;
}

export interface ContractClauseReviewRead {
  contract_id: number;
  version_id: number;
  clause_id: number;
  analysis_id: number;
  is_current: boolean;
  review_status: ClauseReviewStatus | null;
  corrections: Record<string, string | number | null>;
  history: ContractClauseReviewEventRead[];
}

export interface ContractVersionClauseReviewsRead {
  contract_id: number;
  version_id: number;
  analysis_id: number | null;
  is_current: boolean;
  clauses: ContractClauseReviewRead[];
}

export interface ContractClauseReviewInput {
  review_status: ClauseReviewStatus;
  category?: string | null;
  heading?: string | null;
  parent_clause_id?: number | null;
  corrected_text?: string | null;
}

export type SuggestionStatus = "suggested" | "unavailable" | "ambiguous";

export interface TextFieldSuggestion {
  value: string | null;
  status: SuggestionStatus;
  reason: string | null;
}

export interface DateFieldSuggestion {
  value: string | null;
  status: SuggestionStatus;
  reason: string | null;
}

export interface ContractMetadataSuggestions {
  title: TextFieldSuggestion;
  client: TextFieldSuggestion;
  effective_date: DateFieldSuggestion;
  expiration_date: DateFieldSuggestion;
}

export interface MetadataSuggestionsRead {
  suggestions: ContractMetadataSuggestions;
}

export interface ContractCreateInput {
  title: string;
  client_id?: number;
  effective_date?: string;
  expiration_date?: string;
  status: ContractStatus;
  category_id?: number;
  tag_ids?: number[];
}

export interface ContractUpdateInput {
  title: string;
  client_id: number | null;
  effective_date: string | null;
  expiration_date: string | null;
  status: ContractStatus;
  category_id: number | null;
}

export interface ContractTagUpdateInput {
  tag_ids: number[];
}

export interface ContractListParams {
  q?: string;
  client_id?: number;
  effective_date_from?: string;
  effective_date_to?: string;
  expiration_date_from?: string;
  expiration_date_to?: string;
  status?: ContractStatus;
  category_id?: number;
  tag_ids?: number[];
}

export type RiskAssessmentStatus =
  | "pending"
  | "processing"
  | "completed"
  | "failed"
  | "superseded";

export type RiskProvisionalSeverity =
  | "low"
  | "medium"
  | "high"
  | "critical"
  | "unknown";

export type RiskConfidence = "strong" | "moderate";

export type RiskTaxonomyCategory =
  | "liability_exclusions"
  | "indemnification"
  | "termination_renewal"
  | "payment_financial_terms"
  | "warranties_remedies"
  | "intellectual_property"
  | "confidentiality_data_handling"
  | "dispute_resolution_governing_law";

export type RiskReviewDecision = "confirmed" | "dismissed" | "needs_more_context";

export interface ContractRiskAssessmentSummaryRead {
  id: number;
  contract_id: number;
  version_id: number;
  clause_analysis_id: number;
  source_extraction_id: number;
  taxonomy_version: string;
  ruleset_version: string;
  status: RiskAssessmentStatus;
  started_at: string;
  completed_at: string | null;
  failure_detail: string | null;
  finding_count: number;
  is_current: boolean;
}

export interface ContractVersionRiskAssessmentStatusRead {
  contract_id: number;
  version_id: number;
  source_extraction_id: number | null;
  current_analysis_id: number | null;
  current_assessment_id: number | null;
  is_current: boolean;
  latest_attempt_id: number | null;
  latest_attempt_status: RiskAssessmentStatus | null;
  latest_attempt_failure_detail: string | null;
  assessment_history: ContractRiskAssessmentSummaryRead[];
}

export interface ContractRiskEvidenceRead {
  id: number;
  finding_id: number;
  assessment_id: number;
  clause_analysis_id: number;
  source_clause_id: number | null;
  effective_clause_id: number;
  effective_clause_number: string | null;
  effective_clause_heading: string | null;
  source_clause_number: string | null;
  source_clause_heading: string | null;
  source_extraction_id: number;
  source_block_id: number;
  source_block_index: number;
  page_number: number | null;
  evidence_order: number;
  start_char: number;
  end_char: number;
  excerpt: string;
  condition_code: string;
}

export interface ContractRiskReviewEventRead {
  id: number;
  finding_id: number;
  assessment_id: number;
  decision: RiskReviewDecision;
  annotation: string | null;
  created_at: string;
}

export interface ContractRiskFindingRead {
  id: number;
  assessment_id: number;
  clause_analysis_id: number;
  clause_id: number;
  clause_number: string | null;
  clause_heading: string | null;
  clause_text: string;
  rule_id: string;
  rule_version: string;
  category: RiskTaxonomyCategory;
  explanation: string;
  matched_conditions: string[];
  provisional_severity: RiskProvisionalSeverity;
  confidence: RiskConfidence;
  uncertainty_codes: string[];
  fingerprint: string;
  evidence: ContractRiskEvidenceRead[];
  latest_review: ContractRiskReviewEventRead | null;
  review_count: number;
  review_history: ContractRiskReviewEventRead[];
}

export interface ContractRiskReviewInput {
  decision: RiskReviewDecision;
  annotation?: string | null;
}

export interface ContractRiskFindingReviewsRead {
  contract_id: number;
  version_id: number;
  assessment_id: number;
  finding_id: number;
  latest_decision: RiskReviewDecision | null;
  latest_annotation: string | null;
  history: ContractRiskReviewEventRead[];
}
