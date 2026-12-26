export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export async function apiRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      ...init,
      credentials: "same-origin",
      headers: {
        ...(init.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
        ...init.headers,
      },
    });
  } catch {
    throw new ApiError("The service could not be reached. Check the connection and try again.", 0, "network_error");
  }

  let body: unknown;
  try {
    body = await response.json();
  } catch {
    throw new ApiError("The service returned invalid JSON.", response.status, "invalid_response");
  }

  if (!response.ok) {
    const root = isRecord(body) ? body.error : undefined;
    const error = isRecord(root) ? root : null;
    throw new ApiError(
      typeof error?.message === "string" ? error.message : `The request failed (HTTP ${response.status}).`,
      response.status,
      typeof error?.code === "string" ? error.code : "request_failed",
    );
  }

  return body as T;
}

export function jsonBody(value: unknown): string {
  return JSON.stringify(value);
}
