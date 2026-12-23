/** One small JSON helper for the read endpoints. It adds the session when there is one. */
import { getAuthToken } from "../auth";
import { API_URL } from "../report/config";
import { errorFrom } from "../report/upload";

export interface HttpOptions extends RequestInit {
  /** Give up after this long. The first /overview answer after a server start can be slow. */
  timeoutMs?: number;
  /** Send the session token if there is one (default true). */
  auth?: boolean;
}

export async function apiRequest<T>(path: string, options: HttpOptions = {}): Promise<T> {
  const { timeoutMs = 20_000, auth = true, ...init } = options;
  const token = auth ? await getAuthToken() : undefined;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const outer = init.signal;
  const relay = () => controller.abort();
  outer?.addEventListener("abort", relay);
  try {
    const response = await fetch(`${API_URL}${path}`, {
      ...init,
      signal: controller.signal,
      headers: {
        Accept: "application/json",
        ...(init.body ? { "Content-Type": "application/json" } : {}),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...init.headers,
      },
    });
    if (!response.ok) throw await errorFrom(response);
    return (response.status === 204 ? undefined : await response.json()) as T;
  } finally {
    clearTimeout(timer);
    outer?.removeEventListener("abort", relay);
  }
}
