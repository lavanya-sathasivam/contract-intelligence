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
