import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/** The resolution call must send the after-photo the backend requires, with the bearer token. */
describe("resolveIncident", () => {
  const fetchMock = vi.fn();

  beforeEach(async () => {
    vi.resetModules();
    vi.stubEnv("NEXT_PUBLIC_CIVIX_DATA_MODE", "live");
    vi.stubGlobal("fetch", fetchMock);
    fetchMock.mockReset();
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ status: "RESOLVED" }), { status: 200 }));
    window.sessionStorage.setItem("civix.official.token", "test-token-not-real");
  });
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
    window.sessionStorage.clear();
  });

  it("sends after_photo_media_asset_id and the signed-in token", async () => {
    const { resolveIncident } = await import("./client");
    await resolveIncident("inc-1", "REPAIRED", "Filled and levelled", "11111111-1111-1111-1111-111111111111");
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toMatch(/\/incidents\/inc-1\/resolution$/);
    const body = JSON.parse(init.body as string);
    expect(body).toEqual({
      resolution_type: "REPAIRED",
      notes: "Filled and levelled",
      after_photo_media_asset_id: "11111111-1111-1111-1111-111111111111",
    });
    expect((init.headers as Record<string, string>).Authorization).toBe("Bearer test-token-not-real");
  });

  it("completes an after-photo upload after the PUT, with the token", async () => {
    fetchMock
      .mockResolvedValueOnce(new Response(JSON.stringify({ media_asset_id: "m1", upload_url: "http://s3/put", required_content_type: "image/jpeg" })))
      .mockResolvedValueOnce(new Response(null, { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ state: "UPLOADED" })));
    const { uploadMediaAsset } = await import("./client");
    const photo = { type: "image/jpeg", arrayBuffer: async () => new Uint8Array([255, 216, 255]).buffer } as Blob;
    await expect(uploadMediaAsset(photo)).resolves.toBe("m1");
    const [url, init] = fetchMock.mock.calls[2] as [string, RequestInit];
    expect(url).toMatch(/\/media\/uploads\/m1\/complete$/);
    expect(init.method).toBe("POST");
    expect((init.headers as Record<string, string>).Authorization).toBe("Bearer test-token-not-real");
  });

  it("sends no cookies: the bearer token is the login, and the API does not allow credentialed CORS", async () => {
    const { resolveIncident } = await import("./client");
    await resolveIncident("inc-1", "REPAIRED", "Done", "11111111-1111-1111-1111-111111111111");
    expect((fetchMock.mock.calls[0] as [string, RequestInit])[1].credentials).toBeUndefined();
  });

  it("does not ask the API for staff-only data without a session", async () => {
    window.sessionStorage.clear();
    const { getCivixDataset } = await import("./client");
    await expect(getCivixDataset()).rejects.toThrow(/Sign in/);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("refuses to send a resolution without an after-photo", async () => {
    const { resolveIncident } = await import("./client");
    await expect(resolveIncident("inc-1", "REPAIRED", "Filled and levelled")).rejects.toThrow(/after-photo/);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("no longer sends the old evidence_media_asset_ids placeholder", async () => {
    const { resolveIncident } = await import("./client");
    await resolveIncident("inc-1", "CLEARED", "Cleared", "22222222-2222-2222-2222-222222222222");
    const body = JSON.parse((fetchMock.mock.calls[0] as [string, RequestInit])[1].body as string);
    expect(body).not.toHaveProperty("evidence_media_asset_ids");
  });
});
