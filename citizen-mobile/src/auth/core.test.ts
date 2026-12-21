import { describe, expect, it } from "vitest";
import { AuthError, createAuth, type TokenStore } from "./core";

const SECRET = "tok-SECRET-should-never-be-printed";

function fakeStore(initial: string | null = null): TokenStore & { value: string | null } {
  const store = {
    value: initial,
    get: async () => store.value,
    set: async (token: string) => void (store.value = token),
    clear: async () => void (store.value = null),
  };
  return store;
}

type Call = { url: string; init: RequestInit };
function fakeApi(handler: (url: string, init: RequestInit) => Response | Promise<Response>) {
  const calls: Call[] = [];
  const fetchImpl = (async (url: string, init: RequestInit = {}) => {
    calls.push({ url, init });
    return handler(url, init);
  }) as unknown as typeof fetch;
  return { calls, fetchImpl };
}
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const citizen = {
  username: "asha",
  display_name: "Asha",
  role: "CITIZEN",
  municipality_name: "Kathmandu",
  session_expires_at: "2026-07-02T00:00:00Z",
};

describe("citizen sign-in", () => {
  it("registers a citizen without ever sending a role, and keeps the token in the store", async () => {
    const store = fakeStore();
    const api = fakeApi(() => json(201, { token: SECRET, expires_at: "x", official: citizen }));
    const auth = createAuth({ store, apiUrl: "http://api/v1", municipalityCode: "kathmandu", fetchImpl: api.fetchImpl });
    const account = await auth.register({ username: " Asha ", password: "a long password", displayName: "Asha" });
    expect(account).toMatchObject({ username: "asha", role: "CITIZEN", municipalityName: "Kathmandu" });
    expect(store.value).toBe(SECRET);
    const [call] = api.calls;
    expect(call!.url).toBe("http://api/v1/auth/register");
    expect(JSON.parse(call!.init.body as string)).toEqual({
      username: "Asha",
      password: "a long password",
      municipality_code: "kathmandu",
      display_name: "Asha",
    });
    expect(call!.init.body as string).not.toMatch(/role/i);
  });

  it("refuses and discards a session if the server made anything but a citizen", async () => {
    const store = fakeStore();
    const api = fakeApi((url) =>
      url.endsWith("/logout") ? new Response(null, { status: 204 }) : json(201, { token: SECRET, account: { ...citizen, role: "SYSTEM_ADMIN" } }),
    );
    const auth = createAuth({ store, apiUrl: "http://api/v1", fetchImpl: api.fetchImpl });
    await expect(auth.register({ username: "mallory", password: "a long password" })).rejects.toMatchObject({
      code: "NOT_A_CITIZEN",
    });
    expect(store.value).toBeNull();
    expect(api.calls.at(-1)!.url).toMatch(/logout$/);
  });

  it("logs in with either shape the API uses and sends the token as a bearer header afterwards", async () => {
    const store = fakeStore();
    const api = fakeApi((url) =>
      url.endsWith("/auth/login")
        ? json(200, { token: SECRET, account: citizen })
        : json(200, citizen),
    );
    const auth = createAuth({ store, apiUrl: "http://api/v1", fetchImpl: api.fetchImpl });
    expect((await auth.login("asha", "pw")).username).toBe("asha");
    expect(await auth.getToken()).toBe(SECRET);
    await auth.restore();
    const me = api.calls.find((c) => c.url.endsWith("/auth/me"))!;
    expect((me.init.headers as Record<string, string>).Authorization).toBe(`Bearer ${SECRET}`);
  });

  it("maps failures to codes without ever putting the token or password in a message", async () => {
    const cases: [number, unknown, string][] = [
      [401, { detail: { code: "LOGIN_FAILED", message: "Wrong username or password." } }, "LOGIN_FAILED"],
      [429, { detail: { code: "TOO_MANY_ATTEMPTS", message: "later" } }, "TOO_MANY_ATTEMPTS"],
    ];
    for (const [status, body, code] of cases) {
      const auth = createAuth({ store: fakeStore(), apiUrl: "http://api/v1", fetchImpl: fakeApi(() => json(status, body)).fetchImpl });
      const error = (await auth.login("asha", "hunter2-password").catch((e) => e)) as AuthError;
      expect(error.code).toBe(code);
      expect(error.message).not.toContain("hunter2-password");
    }
    const taken = createAuth({ store: fakeStore(), apiUrl: "http://api/v1", fetchImpl: fakeApi(() => json(409, { detail: { code: "USERNAME_TAKEN", message: "taken" } })).fetchImpl });
    await expect(taken.register({ username: "asha", password: "a long password" })).rejects.toMatchObject({ code: "USERNAME_TAKEN" });
    const short = createAuth({ store: fakeStore(), apiUrl: "http://api/v1", fetchImpl: fakeApi(() => json(422, { detail: { code: "INVALID_SIGNUP", message: "short" } })).fetchImpl });
    await expect(short.register({ username: "asha", password: "short" })).rejects.toMatchObject({ code: "INVALID_SIGNUP" });
    const down = createAuth({ store: fakeStore(), apiUrl: "http://api/v1", fetchImpl: (async () => { throw new TypeError("fetch failed"); }) as unknown as typeof fetch });
    await expect(down.login("a", "b")).rejects.toMatchObject({ code: "NETWORK" });
  });

  it("keeps how long to wait after a sign-up limit, and names an unavailable sign-in", async () => {
    const limited = createAuth({
      store: fakeStore(),
      apiUrl: "http://api/v1",
      fetchImpl: fakeApi(
        () =>
          new Response(JSON.stringify({ detail: { code: "TOO_MANY_ATTEMPTS" } }), {
            status: 429,
            headers: { "Retry-After": "240" },
          }),
      ).fetchImpl,
    });
    await expect(limited.register({ username: "asha", password: "a long password" })).rejects.toMatchObject({
      code: "TOO_MANY_ATTEMPTS",
      retryAfterSeconds: 240,
    });
    const down = createAuth({
      store: fakeStore(),
      apiUrl: "http://api/v1",
      fetchImpl: fakeApi(() => json(503, { detail: { code: "SIGN_IN_UNAVAILABLE" } })).fetchImpl,
    });
    await expect(down.login("asha", "pw")).rejects.toMatchObject({ code: "SIGN_IN_UNAVAILABLE" });
  });

  it("signs out on the phone even when the network is down", async () => {
    const store = fakeStore(SECRET);
    const auth = createAuth({ store, apiUrl: "http://api/v1", fetchImpl: (async () => { throw new TypeError("offline"); }) as unknown as typeof fetch });
    await auth.logout();
    expect(store.value).toBeNull();
    expect(await auth.getToken()).toBeUndefined();
  });

  it("drops a token the server no longer accepts, but keeps it while offline", async () => {
    const expired = fakeStore(SECRET);
    const gone = createAuth({ store: expired, apiUrl: "http://api/v1", fetchImpl: fakeApi(() => json(401, {})).fetchImpl });
    expect(await gone.restore()).toBeNull();
    expect(expired.value).toBeNull();

    const offline = fakeStore(SECRET);
    const away = createAuth({ store: offline, apiUrl: "http://api/v1", fetchImpl: (async () => { throw new TypeError("offline"); }) as unknown as typeof fetch });
    expect(await away.restore()).toBeNull();
    expect(offline.value).toBe(SECRET);
  });
});
