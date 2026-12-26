/**
 * Sign-in for the citizen app: register, login, logout and "who am I", with a bearer token.
 *
 * Pure logic with its dependencies passed in, so it is tested without a phone. The
 * token goes to a secure store (see ./index.ts), is only ever sent in an
 * Authorization header, and is never logged or put in an error message.
 *
 * The app can only register citizens: the request has no role field, and if a
 * server answered with any other role the new session is thrown away.
 */
export interface TokenStore {
  get(): Promise<string | null>;
  set(token: string): Promise<void>;
  clear(): Promise<void>;
}

export interface Account {
  username: string;
  displayName: string | null;
  role: string;
  municipalityName: string | null;
  expiresAt: string | null;
}

export type AuthErrorCode =
  | "LOGIN_FAILED"
  | "USERNAME_TAKEN"
  | "INVALID_SIGNUP"
  | "TOO_MANY_ATTEMPTS"
  | "SIGN_IN_UNAVAILABLE"
  | "NOT_A_CITIZEN"
  | "NETWORK"
  | "SERVER";

export class AuthError extends Error {
  constructor(
    readonly code: AuthErrorCode,
    message: string,
    /** From `Retry-After` on a 429, when the server's header is readable. */
    readonly retryAfterSeconds?: number,
  ) {
    super(message);
    this.name = "AuthError";
  }
}

export interface AuthDeps {
  store: TokenStore;
  apiUrl: string;
  /** Municipality new accounts belong to (the API needs one to accept reports). */
  municipalityCode?: string;
  fetchImpl?: typeof fetch;
}

interface LoginBody {
  token?: string;
  expires_at?: string;
  // The API calls the signed-in person "official" or "account" depending on its version.
  account?: AccountBody;
  official?: AccountBody;
}
interface AccountBody {
  username: string;
  display_name?: string | null;
  role: string;
  municipality_name?: string | null;
  session_expires_at?: string | null;
}

export function accountFromApi(body: AccountBody, expiresAt?: string | null): Account {
  return {
    username: body.username,
    displayName: body.display_name ?? null,
    role: body.role,
    municipalityName: body.municipality_name ?? null,
    expiresAt: body.session_expires_at ?? expiresAt ?? null,
  };
}

export interface Auth {
  /** The token for an Authorization header, or undefined when signed out. Never log it. */
  getToken(): Promise<string | undefined>;
  /** On app start: is the stored token still good? Clears it if the server says no. */
  restore(): Promise<Account | null>;
  register(input: {
    username: string;
    password: string;
    displayName?: string;
    municipalityCode?: string;
  }): Promise<Account>;
  login(username: string, password: string): Promise<Account>;
  logout(): Promise<void>;
}

export function createAuth(deps: AuthDeps): Auth {
  const call = deps.fetchImpl ?? ((...args: Parameters<typeof fetch>) => fetch(...args));

  async function post<T>(
    path: string,
    body: unknown,
    token?: string,
  ): Promise<{ status: number; body: T; retryAfter?: number }> {
    let response: Response;
    try {
      response = await call(`${deps.apiUrl}${path}`, {
        method: "POST",
        headers: {
          Accept: "application/json",
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: body === undefined ? undefined : JSON.stringify(body),
      });
    } catch {
      throw new AuthError("NETWORK", "Could not reach Civix.");
    }
    let parsed: unknown = {};
    try {
      parsed = await response.json();
    } catch {
      /* 204 or no body */
    }
    const wait = Number(response.headers.get("Retry-After") ?? "");
    return { status: response.status, body: parsed as T, retryAfter: wait > 0 ? wait : undefined };
  }

  function failure(
    status: number,
    body: unknown,
    fallback: AuthErrorCode,
    retryAfter?: number,
  ): AuthError {
    const detail = (body as { detail?: { code?: string; message?: string } | string } | undefined)?.detail;
    const code = typeof detail === "object" ? detail?.code : undefined;
    const message = typeof detail === "object" ? (detail?.message ?? "") : (detail ?? "");
    if (status === 429)
      return new AuthError("TOO_MANY_ATTEMPTS", message || "Too many attempts. Try later.", retryAfter);
    if (code === "SIGN_IN_UNAVAILABLE") return new AuthError("SIGN_IN_UNAVAILABLE", message);
    if (code === "USERNAME_TAKEN" || (status === 409 && fallback === "INVALID_SIGNUP"))
      return new AuthError("USERNAME_TAKEN", message || "That username is taken.");
    if (code === "LOGIN_FAILED" || status === 401) return new AuthError("LOGIN_FAILED", message || "Wrong username or password.");
    if (status === 422 || status === 400) return new AuthError("INVALID_SIGNUP", message || "Check the details and try again.");
    return new AuthError(fallback === "INVALID_SIGNUP" ? "SERVER" : fallback, message || `Civix returned ${status}`);
  }

  async function accept(body: LoginBody): Promise<Account> {
    const who = body.account ?? body.official;
    if (!body.token || !who) throw new AuthError("SERVER", "Unexpected answer from Civix.");
    await deps.store.set(body.token);
    return accountFromApi(who, body.expires_at);
  }

  return {
    async getToken() {
      return (await deps.store.get()) ?? undefined;
    },

    async restore() {
      const token = await deps.store.get();
      if (!token) return null;
      let response: Response;
      try {
        response = await call(`${deps.apiUrl}/auth/me`, {
          headers: { Accept: "application/json", Authorization: `Bearer ${token}` },
        });
      } catch {
        return null; // offline: keep the token and try again later
      }
      if (response.status === 401 || response.status === 403) {
        await deps.store.clear();
        return null;
      }
      if (!response.ok) return null;
      return accountFromApi((await response.json()) as AccountBody);
    },

    async register(input) {
      const municipality = input.municipalityCode ?? deps.municipalityCode;
      // No role is ever sent: the server makes a citizen, and nothing else.
      const request: Record<string, string> = {
        username: input.username.trim(),
        password: input.password,
      };
      if (municipality) request.municipality_code = municipality;
      if (input.displayName?.trim()) request.display_name = input.displayName.trim();
      const { status, body, retryAfter } = await post<LoginBody>("/auth/register", request);
      if (status !== 200 && status !== 201) throw failure(status, body, "INVALID_SIGNUP", retryAfter);
      const who = body.account ?? body.official;
      if (who && who.role !== "CITIZEN") {
        // The app must never end up signed in as staff by signing up.
        if (body.token) await post("/auth/logout", undefined, body.token);
        throw new AuthError("NOT_A_CITIZEN", "Sign-up must create a citizen account.");
      }
      return accept(body);
    },

    async login(username, password) {
      const { status, body, retryAfter } = await post<LoginBody>("/auth/login", {
        username: username.trim(),
        password,
      });
      if (status !== 200) throw failure(status, body, "LOGIN_FAILED", retryAfter);
      return accept(body);
    },

    async logout() {
      const token = await deps.store.get();
      await deps.store.clear(); // signed out on this phone whatever the network does
      if (token) {
        try {
          await post("/auth/logout", undefined, token);
        } catch {
          /* the server session still expires on its own */
        }
      }
    },
  };
}
