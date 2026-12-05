import { ApiError, requestJson } from "./client";
import type {
  CategoryRead,
  ClientRead,
  NamedResourceInput,
  TagRead,
} from "./types";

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

export function getClient(
  clientId: number,
  signal?: AbortSignal,
): Promise<ClientRead> {
  assertPositiveId(clientId, "clientId");
  return getResource<ClientRead>(
    `/api/clients/${encodeURIComponent(String(clientId))}`,
    "client",
    signal,
  );
}

export function createClient(input: NamedResourceInput): Promise<ClientRead> {
  return writeNamedResource<ClientRead>(
    "/api/clients",
    "POST",
    input,
    "client",
  );
}

export function updateClient(
  clientId: number,
  input: NamedResourceInput,
): Promise<ClientRead> {
  assertPositiveId(clientId, "clientId");
  return writeNamedResource<ClientRead>(
    `/api/clients/${encodeURIComponent(String(clientId))}`,
    "PATCH",
    input,
    "client",
  );
}

export function getCategories(signal?: AbortSignal): Promise<CategoryRead[]> {
  return getList<CategoryRead>("/api/categories", "category", signal);
}

export function createCategory(
  input: NamedResourceInput,
): Promise<CategoryRead> {
  return writeNamedResource<CategoryRead>(
    "/api/categories",
    "POST",
    input,
    "category",
  );
}

export function updateCategory(
  categoryId: number,
  input: NamedResourceInput,
): Promise<CategoryRead> {
  assertPositiveId(categoryId, "categoryId");
  return writeNamedResource<CategoryRead>(
    `/api/categories/${encodeURIComponent(String(categoryId))}`,
    "PATCH",
    input,
    "category",
  );
}

export function getTags(signal?: AbortSignal): Promise<TagRead[]> {
  return getList<TagRead>("/api/tags", "tag", signal);
}

export function createTag(input: NamedResourceInput): Promise<TagRead> {
  return writeNamedResource<TagRead>("/api/tags", "POST", input, "tag");
}

async function getResource<T extends object>(
  path: string,
  resourceName: string,
  signal?: AbortSignal,
): Promise<T> {
  const result = await requestJson<T>(path, { signal });
  if (typeof result !== "object" || result === null) {
    throw new ApiError(`The API returned an empty or invalid ${resourceName}.`, 200);
  }
  return result;
}

async function writeNamedResource<T extends object>(
  path: string,
  method: "POST" | "PATCH",
  input: NamedResourceInput,
  resourceName: string,
): Promise<T> {
  const result = await requestJson<T>(path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
  if (typeof result !== "object" || result === null) {
    throw new ApiError(`The API returned an empty or invalid ${resourceName}.`, 200);
  }
  return result;
}

function assertPositiveId(id: number, name: string): void {
  if (!Number.isSafeInteger(id) || id < 1) {
    throw new RangeError(`${name} must be a positive integer.`);
  }
}
