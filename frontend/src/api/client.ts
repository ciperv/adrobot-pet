// Typed API client.
//
// Base URL resolution:
//   - If VITE_API_URL is set, requests go directly to that origin
//     (e.g. http://localhost:8000 for local non-docker runs).
//   - Otherwise requests use the relative `/api` path, which is proxied to the
//     backend by the Vite dev server (http://backend:8000) or by nginx in the
//     production Docker image.

const BASE_URL = (import.meta.env.VITE_API_URL ?? "").replace(/\/$/, "");

// Extract a human-readable message from a FastAPI error body.
//
// FastAPI returns `{ "detail": "..." }` for HTTPException and
// `{ "detail": [ { "loc": [...], "msg": "...", "type": "..." }, ... ] }` for
// 422 validation errors. We flatten both shapes into a single string so the
// activity console can show the backend's own explanation (e.g. share math is
// impossible) instead of a raw status code.
export function extractErrorDetail(body: unknown, fallback: string): string {
  if (body && typeof body === "object") {
    const detail = (body as { detail?: unknown }).detail;
    if (typeof detail === "string" && detail.trim() !== "") {
      return detail;
    }
    if (Array.isArray(detail)) {
      const msgs = detail
        .map((item) => {
          if (item && typeof item === "object" && "msg" in item) {
            return String((item as { msg: unknown }).msg);
          }
          return JSON.stringify(item);
        })
        .filter((m) => m.length > 0);
      if (msgs.length > 0) {
        return msgs.join("; ");
      }
    } else if (detail != null) {
      return JSON.stringify(detail);
    }
  }
  return fallback;
}

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function request<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${BASE_URL}${path}`, {
      headers: {
        "Content-Type": "application/json",
        ...(init.headers ?? {}),
      },
      ...init,
    });
  } catch (err) {
    // Network / CORS / proxy failure: surface a clear message, never a raw
    // TypeError object into component state.
    throw new ApiError(
      0,
      `Network error — could not reach the backend at ${BASE_URL || "/api"}`,
    );
  }

  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = (await res.json()) as unknown;
      detail = extractErrorDetail(body, res.statusText);
    } catch {
      // Non-JSON error body (e.g. an HTML error page from a proxy); keep
      // statusText rather than leaking HTML into the UI.
    }
    throw new ApiError(res.status, detail);
  }

  if (res.status === 204) {
    return undefined as T;
  }

  // A 2xx response must be JSON. If a proxy returns HTML or an empty body,
  // throw a clear error instead of bubbling a SyntaxError / non-array value
  // into the arrays the UI consumes.
  const contentType = res.headers.get("content-type") ?? "";
  const raw = await res.text();
  if (raw.trim() === "") {
    return undefined as T;
  }
  if (!contentType.includes("application/json")) {
    throw new ApiError(
      res.status,
      `Expected JSON from ${path} but received ${contentType || "an unknown content type"}`,
    );
  }
  try {
    return JSON.parse(raw) as T;
  } catch {
    throw new ApiError(
      res.status,
      `Invalid JSON in response from ${path}`,
    );
  }
}

// Coerce an API list response into a real array. Guards against an unexpected
// object/empty payload so callers can always use array methods safely.
export function asArray<T>(value: unknown): T[] {
  if (Array.isArray(value)) {
    return value as T[];
  }
  if (value && typeof value === "object") {
    const items = (value as { items?: unknown }).items;
    if (Array.isArray(items)) {
      return items as T[];
    }
  }
  return [];
}

export const api = {
  request,
  get: <T>(path: string) => request<T>(path, { method: "GET" }),
  post: <T>(path: string, body: unknown) =>
    request<T>(path, { method: "POST", body: JSON.stringify(body) }),
  patch: <T>(path: string, body: unknown) =>
    request<T>(path, { method: "PATCH", body: JSON.stringify(body) }),
  del: <T>(path: string) => request<T>(path, { method: "DELETE" }),
};