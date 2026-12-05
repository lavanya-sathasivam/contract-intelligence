export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly detail?: unknown,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function getErrorMessage(body: unknown, status: number): string {
  if (typeof body === "string" && body.trim()) {
    return body;
  }

  if (typeof body === "object" && body !== null && "detail" in body) {
    const detail = body.detail;
    if (typeof detail === "string" && detail.trim()) {
      return detail;
    }
    if (Array.isArray(detail)) {
      const messages = detail
        .map((item) => {
          if (typeof item === "object" && item !== null && "msg" in item) {
            return String(item.msg);
          }
          return "";
        })
        .filter(Boolean);
      if (messages.length > 0) {
        return messages.join("; ");
      }
    }
  }

  return `Request failed with HTTP ${status}.`;
}

export async function requestJson<T>(
  path: string,
  init: RequestInit = {},
): Promise<T | undefined> {
  const response = await fetch(path, { ...init, cache: "no-store" });
  const responseText = await response.text();
  let body: unknown;

  if (responseText.trim()) {
    try {
      body = JSON.parse(responseText);
    } catch {
      if (response.ok) {
        throw new ApiError(
          `The API returned invalid JSON (HTTP ${response.status}).`,
          response.status,
          responseText,
        );
      }
      body = responseText;
    }
  }

  if (!response.ok) {
    throw new ApiError(
      getErrorMessage(body, response.status),
      response.status,
      body,
    );
  }

  if (response.status === 204 || !responseText.trim()) {
    return undefined;
  }

  return body as T;
}

export async function requestBlob(
  path: string,
  init: RequestInit = {},
): Promise<{ blob: Blob; contentDisposition: string | null }> {
  const response = await fetch(path, { ...init, cache: "no-store" });
  if (!response.ok) {
    const responseText = await response.text();
    let body: unknown;

    if (responseText.trim()) {
      try {
        body = JSON.parse(responseText);
      } catch {
        body = responseText;
      }
    }

    throw new ApiError(
      getErrorMessage(body, response.status),
      response.status,
      body,
    );
  }

  return {
    blob: await response.blob(),
    contentDisposition: response.headers.get("content-disposition"),
  };
}
