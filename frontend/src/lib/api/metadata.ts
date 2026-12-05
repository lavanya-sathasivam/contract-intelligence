import { ApiError, requestJson } from "./client";
import type { MetadataSuggestionsRead } from "./types";

export async function suggestContractMetadata(
  file: File,
  signal?: AbortSignal,
): Promise<MetadataSuggestionsRead> {
  const formData = new FormData();
  formData.append("file", file);

  const result = await requestJson<MetadataSuggestionsRead>(
    "/api/contracts/suggestions",
    {
      method: "POST",
      body: formData,
      signal,
    },
  );
  if (
    typeof result !== "object" ||
    result === null ||
    typeof result.suggestions !== "object" ||
    result.suggestions === null
  ) {
    throw new ApiError(
      "The API returned an empty or invalid metadata suggestion response.",
      200,
    );
  }
  return result;
}
