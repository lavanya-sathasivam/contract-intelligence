import { ApiError, requestJson } from "./client";
import type { ContractListParams, ContractRead } from "./types";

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
    signal,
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
    signal,
  );
  if (typeof result !== "object" || result === null) {
    throw new ApiError("The API returned an empty or invalid contract.", 200);
  }
  return result;
}
