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
