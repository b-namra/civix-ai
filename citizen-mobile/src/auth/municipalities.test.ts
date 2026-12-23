import { describe, expect, it } from "vitest";
import { fetchMunicipalities, guessMunicipality, nearestMunicipality, shortMunicipalityName, usernameProblem } from "./municipalities";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const centres = [
  { code: "KMC", at: { latitude: 27.7172, longitude: 85.324 } },
  { code: "LMC", at: { latitude: 27.6644, longitude: 85.3188 } },
  { code: "BMC", at: { latitude: 27.671, longitude: 85.4298 } },
];

describe("sign-up municipality choices", () => {
  it("lists municipalities by short name, once each, without the road layer", async () => {
    const urls: string[] = [];
    const fetchImpl = (async (url: string) => {
      urls.push(url);
      return json({ areas: [
        { municipality: { code: "LMC", name: "Lalitpur Metropolitan City" } },
        { municipality: { code: "KMC", name: "Kathmandu Metropolitan City" } },
        { municipality: { code: "KMC", name: "Kathmandu Metropolitan City" } },
        { municipality: null },
      ] });
    }) as unknown as typeof fetch;
    const list = await fetchMunicipalities("http://api/v1", fetchImpl);
    expect(list.map((m) => shortMunicipalityName(m.name))).toEqual(["Kathmandu", "Lalitpur"]);
    expect(urls[0]).toContain("include_layer=false");
  });
  it("rejects when the server fails, so the form can fall back to the default", async () => {
    const fetchImpl = (async () => json({}, 503)) as unknown as typeof fetch;
    await expect(fetchMunicipalities("http://api/v1", fetchImpl)).rejects.toThrow();
  });
  it("guesses the nearest municipality and none when far away", async () => {
    expect(nearestMunicipality({ latitude: 27.668, longitude: 85.42 }, centres)).toBe("BMC");
    expect(nearestMunicipality({ latitude: 28.2, longitude: 83.98 }, centres)).toBeNull();
    const fetchImpl = (async (url: string) => {
      const q = new URL(url).searchParams.get("q");
      const at = { Kathmandu: [27.7172, 85.324], Lalitpur: [27.6644, 85.3188] }[q as string];
      return json(at ? [{ lat: at[0], lon: at[1] }] : []);
    }) as unknown as typeof fetch;
    const choices = [{ code: "KMC", name: "Kathmandu Metropolitan City" }, { code: "LMC", name: "Lalitpur Metropolitan City" }];
    expect(await guessMunicipality("http://api/v1", { latitude: 27.66, longitude: 85.32 }, choices, fetchImpl)).toBe("LMC");
  });
  it("explains a bad username", () => {
    expect(usernameProblem("asha_k")).toBeNull();
    expect(usernameProblem("asha k")).toBe("usernameSpaces");
    expect(usernameProblem("asha@k")).toBe("usernameChars");
    expect(usernameProblem("ab")).toBe("usernameShort");
  });
});
