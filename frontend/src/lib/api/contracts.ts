import { ApiError, requestBlob, requestJson } from "./client";
import type {
  ContractCreateInput,
  ContractListParams,
  ContractRead,
  ContractVersionExtractionRead,
  ContractVersionNormalizationRead,
  ContractVersionQualityAssessmentRead,
  ContractVersionStructureRead,
  ContractVersionClauseStatusRead,
  ContractVersionClauseReviewsRead,
  ContractClauseReviewInput,
  ContractClauseReviewRead,
  ContractTagUpdateInput,
  ContractUpdateInput,
  ContractVersionRead,
  ContractVersionRiskAssessmentStatusRead,
  ContractRiskAssessmentSummaryRead,
  ContractRiskFindingRead,
  ContractRiskEvidenceRead,
  ContractRiskReviewEventRead,
  ContractRiskFindingReviewsRead,
  ContractRiskReviewInput,
} from "./types";

function validateVersionIds(contractId: number, versionId: number): void {
  if (!Number.isSafeInteger(contractId) || contractId < 1) {
    throw new RangeError("contractId must be a positive integer.");
  }
  if (!Number.isSafeInteger(versionId) || versionId < 1) {
    throw new RangeError("versionId must be a positive integer.");
  }
}

function requireObject<T extends object>(
  result: T | undefined,
  message: string,
): T {
  if (typeof result !== "object" || result === null) {
    throw new ApiError(message, 200);
  }
  return result;
}

function buildContractQuery(params: ContractListParams): string {
  const query = new URLSearchParams();
  const scalarParams = [
    "q",
    "client_id",
    "effective_date_from",
    "effective_date_to",
    "expiration_date_from",
    "expiration_date_to",
    "status",
    "category_id",
  ] as const;

  for (const key of scalarParams) {
    const value = params[key];
    if (value !== undefined && String(value).trim()) {
      query.set(key, String(value));
    }
  }

  for (const tagId of params.tag_ids ?? []) {
    query.append("tag_ids", String(tagId));
  }

  const encoded = query.toString();
  return encoded ? `?${encoded}` : "";
}

export async function getContracts(
  params: ContractListParams = {},
  signal?: AbortSignal,
): Promise<ContractRead[]> {
  const result = await requestJson<ContractRead[]>(
    `/api/contracts${buildContractQuery(params)}`,
    { signal },
  );
  if (!Array.isArray(result)) {
    throw new ApiError("The API returned an empty or invalid contract list.", 200);
  }
  return result;
}

export async function getContract(
  contractId: number,
  signal?: AbortSignal,
): Promise<ContractRead> {
  if (!Number.isSafeInteger(contractId) || contractId < 1) {
    throw new RangeError("contractId must be a positive integer.");
  }

  const result = await requestJson<ContractRead>(
    `/api/contracts/${encodeURIComponent(String(contractId))}`,
    { signal },
  );
  if (typeof result !== "object" || result === null) {
    throw new ApiError("The API returned an empty or invalid contract.", 200);
  }
  return result;
}

export async function getContractVersions(
  contractId: number,
  signal?: AbortSignal,
): Promise<ContractVersionRead[]> {
  if (!Number.isSafeInteger(contractId) || contractId < 1) {
    throw new RangeError("contractId must be a positive integer.");
  }

  const result = await requestJson<ContractVersionRead[]>(
    `/api/contracts/${encodeURIComponent(String(contractId))}/versions`,
    { signal },
  );
  if (!Array.isArray(result)) {
    throw new ApiError("The API returned an invalid contract version list.", 200);
  }
  return result;
}

export async function uploadContractVersion(
  contractId: number,
  file: File,
  signal?: AbortSignal,
): Promise<ContractVersionRead> {
  if (!Number.isSafeInteger(contractId) || contractId < 1) {
    throw new RangeError("contractId must be a positive integer.");
  }

  const formData = new FormData();
  formData.append("file", file);
  const result = await requestJson<ContractVersionRead>(
    `/api/contracts/${encodeURIComponent(String(contractId))}/versions`,
    { method: "POST", body: formData, signal },
  );
  if (typeof result !== "object" || result === null) {
    throw new ApiError("The API returned an invalid contract version.", 201);
  }
  return result;
}

export async function processContractVersion(
  contractId: number,
  versionId: number,
  signal?: AbortSignal,
): Promise<ContractVersionRead> {
  if (!Number.isSafeInteger(contractId) || contractId < 1) {
    throw new RangeError("contractId must be a positive integer.");
  }
  if (!Number.isSafeInteger(versionId) || versionId < 1) {
    throw new RangeError("versionId must be a positive integer.");
  }

  const result = await requestJson<ContractVersionRead>(
    `/api/contracts/${encodeURIComponent(String(contractId))}/versions/${encodeURIComponent(String(versionId))}/process`,
    { method: "POST", signal },
  );
  if (typeof result !== "object" || result === null) {
    throw new ApiError("The API returned an invalid processing status.", 200);
  }
  return result;
}

export async function getContractVersionExtraction(
  contractId: number,
  versionId: number,
  signal?: AbortSignal,
): Promise<ContractVersionExtractionRead> {
  if (!Number.isSafeInteger(contractId) || contractId < 1) {
    throw new RangeError("contractId must be a positive integer.");
  }
  if (!Number.isSafeInteger(versionId) || versionId < 1) {
    throw new RangeError("versionId must be a positive integer.");
  }

  const result = await requestJson<ContractVersionExtractionRead>(
    `/api/contracts/${encodeURIComponent(String(contractId))}/versions/${encodeURIComponent(String(versionId))}/extraction`,
    { signal },
  );
  if (typeof result !== "object" || result === null) {
    throw new ApiError("The API returned invalid extracted content.", 200);
  }
  return result;
}

export async function getContractVersionStructure(
  contractId: number,
  versionId: number,
  signal?: AbortSignal,
): Promise<ContractVersionStructureRead> {
  validateVersionIds(contractId, versionId);
  const result = await requestJson<ContractVersionStructureRead>(
    `/api/contracts/${encodeURIComponent(String(contractId))}/versions/${encodeURIComponent(String(versionId))}/structure`,
    { signal },
  );
  return requireObject(result, "The API returned invalid document structure.");
}

export async function recognizeContractVersionStructure(
  contractId: number,
  versionId: number,
  signal?: AbortSignal,
): Promise<ContractVersionStructureRead> {
  validateVersionIds(contractId, versionId);
  const result = await requestJson<ContractVersionStructureRead>(
    `/api/contracts/${encodeURIComponent(String(contractId))}/versions/${encodeURIComponent(String(versionId))}/structure`,
    { method: "POST", signal },
  );
  return requireObject(result, "The API returned invalid document structure.");
}

export async function getContractVersionNormalization(
  contractId: number,
  versionId: number,
  signal?: AbortSignal,
): Promise<ContractVersionNormalizationRead> {
  validateVersionIds(contractId, versionId);
  const result = await requestJson<ContractVersionNormalizationRead>(
    `/api/contracts/${encodeURIComponent(String(contractId))}/versions/${encodeURIComponent(String(versionId))}/normalization`,
    { signal },
  );
  return requireObject(result, "The API returned invalid normalized text.");
}

export async function normalizeContractVersion(
  contractId: number,
  versionId: number,
  signal?: AbortSignal,
): Promise<ContractVersionNormalizationRead> {
  validateVersionIds(contractId, versionId);
  const result = await requestJson<ContractVersionNormalizationRead>(
    `/api/contracts/${encodeURIComponent(String(contractId))}/versions/${encodeURIComponent(String(versionId))}/normalize`,
    { method: "POST", signal },
  );
  return requireObject(result, "The API returned invalid normalized text.");
}

export async function getContractVersionQuality(
  contractId: number,
  versionId: number,
  signal?: AbortSignal,
): Promise<ContractVersionQualityAssessmentRead> {
  validateVersionIds(contractId, versionId);
  const result = await requestJson<ContractVersionQualityAssessmentRead>(
    `/api/contracts/${encodeURIComponent(String(contractId))}/versions/${encodeURIComponent(String(versionId))}/quality`,
    { signal },
  );
  return requireObject(result, "The API returned invalid extraction quality.");
}

export async function assessContractVersionQuality(
  contractId: number,
  versionId: number,
  signal?: AbortSignal,
): Promise<ContractVersionQualityAssessmentRead> {
  validateVersionIds(contractId, versionId);
  const result = await requestJson<ContractVersionQualityAssessmentRead>(
    `/api/contracts/${encodeURIComponent(String(contractId))}/versions/${encodeURIComponent(String(versionId))}/quality`,
    { method: "POST", signal },
  );
  return requireObject(result, "The API returned invalid extraction quality.");
}

export async function getContractVersionClauses(
  contractId: number,
  versionId: number,
  signal?: AbortSignal,
): Promise<ContractVersionClauseStatusRead> {
  validateVersionIds(contractId, versionId);
  const result = await requestJson<ContractVersionClauseStatusRead>(
    `/api/contracts/${contractId}/versions/${versionId}/clauses`,
    { signal },
  );
  return requireObject(result, "The API returned invalid clause analysis.");
}

export async function runContractVersionClauseAnalysis(
  contractId: number,
  versionId: number,
  retry = false,
  signal?: AbortSignal,
): Promise<ContractVersionClauseStatusRead> {
  validateVersionIds(contractId, versionId);
  const query = retry ? "?retry=true" : "";
  const result = await requestJson<ContractVersionClauseStatusRead>(
    `/api/contracts/${contractId}/versions/${versionId}/clauses${query}`,
    { method: "POST", signal },
  );
  return requireObject(result, "The API returned invalid clause analysis.");
}

export async function getContractVersionClauseReviews(
  contractId: number,
  versionId: number,
  analysisId: number,
  signal?: AbortSignal,
): Promise<ContractVersionClauseReviewsRead> {
  validateVersionIds(contractId, versionId);
  if (!Number.isSafeInteger(analysisId) || analysisId < 1) {
    throw new RangeError("analysisId must be a positive integer.");
  }
  const result = await requestJson<ContractVersionClauseReviewsRead>(
    `/api/contracts/${contractId}/versions/${versionId}/clauses/reviews?analysis_id=${analysisId}`,
    { signal },
  );
  return requireObject(result, "The API returned invalid clause review history.");
}

export async function saveContractClauseReview(
  contractId: number,
  versionId: number,
  clauseId: number,
  input: ContractClauseReviewInput,
  signal?: AbortSignal,
): Promise<ContractClauseReviewRead> {
  validateVersionIds(contractId, versionId);
  if (!Number.isSafeInteger(clauseId) || clauseId < 1) {
    throw new RangeError("clauseId must be a positive integer.");
  }
  const result = await requestJson<ContractClauseReviewRead>(
    `/api/contracts/${contractId}/versions/${versionId}/clauses/${clauseId}/reviews`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
      signal,
    },
  );
  return requireObject(result, "The API returned invalid clause review history.");
}

export function downloadOriginalContract(
  contractId: number,
  signal?: AbortSignal,
): Promise<{ blob: Blob; contentDisposition: string | null }> {
  if (!Number.isSafeInteger(contractId) || contractId < 1) {
    throw new RangeError("contractId must be a positive integer.");
  }

  return requestBlob(
    `/api/contracts/${encodeURIComponent(String(contractId))}/download`,
    { signal },
  );
}

export function downloadContractVersion(
  contractId: number,
  versionId: number,
  signal?: AbortSignal,
): Promise<{ blob: Blob; contentDisposition: string | null }> {
  if (!Number.isSafeInteger(contractId) || contractId < 1) {
    throw new RangeError("contractId must be a positive integer.");
  }
  if (!Number.isSafeInteger(versionId) || versionId < 1) {
    throw new RangeError("versionId must be a positive integer.");
  }

  return requestBlob(
    `/api/contracts/${encodeURIComponent(String(contractId))}/versions/${encodeURIComponent(String(versionId))}/download`,
    { signal },
  );
}

export async function updateContract(
  contractId: number,
  input: ContractUpdateInput,
  signal?: AbortSignal,
): Promise<ContractRead> {
  if (!Number.isSafeInteger(contractId) || contractId < 1) {
    throw new RangeError("contractId must be a positive integer.");
  }

  const result = await requestJson<ContractRead>(
    `/api/contracts/${encodeURIComponent(String(contractId))}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
      signal,
    },
  );
  if (typeof result !== "object" || result === null) {
    throw new ApiError("The API returned an empty or invalid contract.", 200);
  }
  return result;
}

export async function updateContractTags(
  contractId: number,
  input: ContractTagUpdateInput,
  signal?: AbortSignal,
): Promise<ContractRead> {
  if (!Number.isSafeInteger(contractId) || contractId < 1) {
    throw new RangeError("contractId must be a positive integer.");
  }

  const result = await requestJson<ContractRead>(
    `/api/contracts/${encodeURIComponent(String(contractId))}/tags`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
      signal,
    },
  );
  if (typeof result !== "object" || result === null) {
    throw new ApiError("The API returned an empty or invalid contract.", 200);
  }
  return result;
}

export async function getContractVersionRiskAssessments(
  contractId: number,
  versionId: number,
  signal?: AbortSignal,
): Promise<ContractVersionRiskAssessmentStatusRead> {
  validateVersionIds(contractId, versionId);
  const result = await requestJson<ContractVersionRiskAssessmentStatusRead>(
    `/api/contracts/${contractId}/versions/${versionId}/risk-assessments`,
    { signal },
  );
  return requireObject(result, "The API returned invalid risk assessment status.");
}

export async function runContractVersionRiskAssessment(
  contractId: number,
  versionId: number,
  rerun = false,
  signal?: AbortSignal,
): Promise<ContractVersionRiskAssessmentStatusRead> {
  validateVersionIds(contractId, versionId);
  const query = rerun ? "?rerun=true" : "";
  const result = await requestJson<ContractVersionRiskAssessmentStatusRead>(
    `/api/contracts/${contractId}/versions/${versionId}/risk-assessments${query}`,
    { method: "POST", signal },
  );
  return requireObject(result, "The API returned invalid risk assessment status.");
}

export async function getContractVersionRiskAssessment(
  contractId: number,
  versionId: number,
  assessmentId: number,
  signal?: AbortSignal,
): Promise<ContractRiskAssessmentSummaryRead> {
  validateVersionIds(contractId, versionId);
  if (!Number.isSafeInteger(assessmentId) || assessmentId < 1) {
    throw new RangeError("assessmentId must be a positive integer.");
  }
  const result = await requestJson<ContractRiskAssessmentSummaryRead>(
    `/api/contracts/${contractId}/versions/${versionId}/risk-assessments/${assessmentId}`,
    { signal },
  );
  return requireObject(result, "The API returned invalid risk assessment detail.");
}

export async function getContractVersionRiskFindings(
  contractId: number,
  versionId: number,
  assessmentId: number,
  signal?: AbortSignal,
): Promise<ContractRiskFindingRead[]> {
  validateVersionIds(contractId, versionId);
  if (!Number.isSafeInteger(assessmentId) || assessmentId < 1) {
    throw new RangeError("assessmentId must be a positive integer.");
  }
  const result = await requestJson<ContractRiskFindingRead[]>(
    `/api/contracts/${contractId}/versions/${versionId}/risk-assessments/${assessmentId}/findings`,
    { signal },
  );
  if (!Array.isArray(result)) {
    throw new ApiError("The API returned an invalid findings list.", 200);
  }
  return result;
}

export async function getContractVersionRiskFinding(
  contractId: number,
  versionId: number,
  assessmentId: number,
  findingId: number,
  signal?: AbortSignal,
): Promise<ContractRiskFindingRead> {
  validateVersionIds(contractId, versionId);
  if (!Number.isSafeInteger(assessmentId) || assessmentId < 1) {
    throw new RangeError("assessmentId must be a positive integer.");
  }
  if (!Number.isSafeInteger(findingId) || findingId < 1) {
    throw new RangeError("findingId must be a positive integer.");
  }
  const result = await requestJson<ContractRiskFindingRead>(
    `/api/contracts/${contractId}/versions/${versionId}/risk-assessments/${assessmentId}/findings/${findingId}`,
    { signal },
  );
  return requireObject(result, "The API returned invalid risk finding.");
}

export async function getContractVersionRiskFindingEvidence(
  contractId: number,
  versionId: number,
  assessmentId: number,
  findingId: number,
  signal?: AbortSignal,
): Promise<ContractRiskEvidenceRead[]> {
  validateVersionIds(contractId, versionId);
  if (!Number.isSafeInteger(assessmentId) || assessmentId < 1) {
    throw new RangeError("assessmentId must be a positive integer.");
  }
  if (!Number.isSafeInteger(findingId) || findingId < 1) {
    throw new RangeError("findingId must be a positive integer.");
  }
  const result = await requestJson<ContractRiskEvidenceRead[]>(
    `/api/contracts/${contractId}/versions/${versionId}/risk-assessments/${assessmentId}/findings/${findingId}/evidence`,
    { signal },
  );
  if (!Array.isArray(result)) {
    throw new ApiError("The API returned an invalid evidence list.", 200);
  }
  return result;
}

export async function getContractVersionRiskFindingEvidenceItem(
  contractId: number,
  versionId: number,
  assessmentId: number,
  findingId: number,
  evidenceId: number,
  signal?: AbortSignal,
): Promise<ContractRiskEvidenceRead> {
  validateVersionIds(contractId, versionId);
  if (!Number.isSafeInteger(assessmentId) || assessmentId < 1) {
    throw new RangeError("assessmentId must be a positive integer.");
  }
  if (!Number.isSafeInteger(findingId) || findingId < 1) {
    throw new RangeError("findingId must be a positive integer.");
  }
  if (!Number.isSafeInteger(evidenceId) || evidenceId < 1) {
    throw new RangeError("evidenceId must be a positive integer.");
  }
  const result = await requestJson<ContractRiskEvidenceRead>(
    `/api/contracts/${contractId}/versions/${versionId}/risk-assessments/${assessmentId}/findings/${findingId}/evidence/${evidenceId}`,
    { signal },
  );
  return requireObject(result, "The API returned invalid risk evidence.");
}

export async function getContractVersionRiskFindingReviews(
  contractId: number,
  versionId: number,
  assessmentId: number,
  findingId: number,
  signal?: AbortSignal,
): Promise<ContractRiskFindingReviewsRead> {
  validateVersionIds(contractId, versionId);
  if (!Number.isSafeInteger(assessmentId) || assessmentId < 1) {
    throw new RangeError("assessmentId must be a positive integer.");
  }
  if (!Number.isSafeInteger(findingId) || findingId < 1) {
    throw new RangeError("findingId must be a positive integer.");
  }
  const result = await requestJson<ContractRiskFindingReviewsRead>(
    `/api/contracts/${contractId}/versions/${versionId}/risk-assessments/${assessmentId}/findings/${findingId}/reviews`,
    { signal },
  );
  return requireObject(result, "The API returned invalid risk finding reviews.");
}

export async function saveContractRiskFindingReview(
  contractId: number,
  versionId: number,
  assessmentId: number,
  findingId: number,
  input: ContractRiskReviewInput,
  signal?: AbortSignal,
): Promise<ContractRiskFindingReviewsRead> {
  validateVersionIds(contractId, versionId);
  if (!Number.isSafeInteger(assessmentId) || assessmentId < 1) {
    throw new RangeError("assessmentId must be a positive integer.");
  }
  if (!Number.isSafeInteger(findingId) || findingId < 1) {
    throw new RangeError("findingId must be a positive integer.");
  }
  const result = await requestJson<ContractRiskFindingReviewsRead>(
    `/api/contracts/${contractId}/versions/${versionId}/risk-assessments/${assessmentId}/findings/${findingId}/reviews`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
      signal,
    },
  );
  return requireObject(result, "The API returned invalid risk review history.");
}

export async function createContract(
  file: File,
  metadata: ContractCreateInput,
  signal?: AbortSignal,
): Promise<ContractRead> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("title", metadata.title);
  formData.append("status", metadata.status);

  if (metadata.client_id !== undefined) {
    formData.append("client_id", String(metadata.client_id));
  }
  if (metadata.effective_date) {
    formData.append("effective_date", metadata.effective_date);
  }
  if (metadata.expiration_date) {
    formData.append("expiration_date", metadata.expiration_date);
  }
  if (metadata.category_id !== undefined) {
    formData.append("category_id", String(metadata.category_id));
  }
  for (const tagId of metadata.tag_ids ?? []) {
    formData.append("tag_ids", String(tagId));
  }

  const result = await requestJson<ContractRead>("/api/contracts", {
    method: "POST",
    body: formData,
    signal,
  });
  if (typeof result !== "object" || result === null) {
    throw new ApiError("The API returned an empty or invalid contract.", 201);
  }
  return result;
}
