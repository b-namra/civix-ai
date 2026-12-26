export const API_URL = process.env.NEXT_PUBLIC_CIVIX_API_URL ?? "http://localhost:8000/api/v1";

/** An API error with the server's code and details kept, so screens can react to them. */
export class ApiError extends Error {
  constructor(message: string, readonly status: number, readonly code?: string, readonly details: Record<string, unknown> = {}) {
    super(message);
    this.name = "ApiError";
  }
}

export function toApiError(status: number, body: string): ApiError {
  try {
    const parsed = JSON.parse(body) as { detail?: string | { message?: string; message_ne?: string; code?: string; details?: Record<string, unknown> } };
    if (typeof parsed.detail === "string") return new ApiError(parsed.detail, status);
    if (parsed.detail) return new ApiError(parsed.detail.message ?? `Request failed (${status})`, status, parsed.detail.code, { ...(parsed.detail.details ?? {}), ...(parsed.detail.message_ne ? { message_ne: parsed.detail.message_ne } : {}) });
  } catch { /* not JSON */ }
  return new ApiError(body || `Request failed (${status})`, status);
}

export async function apiRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, { ...init, headers: { Accept: "application/json", "Content-Type": "application/json", ...init?.headers } });
  if (!response.ok) throw toApiError(response.status, await response.text());
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}
