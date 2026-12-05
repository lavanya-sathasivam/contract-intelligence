import { ApiError, requestJson } from "./client";
import type { CategoryRead, ClientRead, TagRead } from "./types";

async function getList<T>(
  path: string,
  resourceName: string,
  signal?: AbortSignal,
): Promise<T[]> {
  const result = await requestJson<T[]>(path, { signal });
  if (!Array.isArray(result)) {
    throw new ApiError(
      `The API returned an empty or invalid ${resourceName} list.`,
      200,
    );
  }
  return result;
}

export function getClients(signal?: AbortSignal): Promise<ClientRead[]> {
  return getList<ClientRead>("/api/clients", "client", signal);
}

export function getCategories(signal?: AbortSignal): Promise<CategoryRead[]> {
  return getList<CategoryRead>("/api/categories", "category", signal);
}

export function getTags(signal?: AbortSignal): Promise<TagRead[]> {
  return getList<TagRead>("/api/tags", "tag", signal);
}
