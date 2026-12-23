import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { outsideServiceArea, photoProblem, REPORT_CATEGORIES, ReportError, submitReport } from "./report";
import { officialToken } from "./road-updates";

const file = (type: string, size = 10) => new File([new Uint8Array(size)], "p", { type });

describe("report categories", () => {
  it("offers the six categories, each mapped to a backend category", () => {
    expect(REPORT_CATEGORIES.map((c) => c.id)).toEqual(["road_damage", "garbage", "illegal_dumping", "waterlogging", "obstruction", "other"]);
    expect(REPORT_CATEGORIES.find((c) => c.id === "obstruction")?.api).toBe("ROAD_OBSTRUCTION");
    expect(REPORT_CATEGORIES.find((c) => c.id === "garbage")?.api).toBe("GARBAGE");
    expect(REPORT_CATEGORIES.find((c) => c.id === "illegal_dumping")?.api).toBe("ILLEGAL_DUMPING");
  });
});

describe("outsideServiceArea", () => {
  it("follows the outline of the 18 served municipalities, not a box", () => {
    expect(outsideServiceArea(27.7172, 85.324)).toBe(false); // Thamel
    expect(outsideServiceArea(27.671, 85.4298)).toBe(false); // Bhaktapur
    expect(outsideServiceArea(27.6931, 85.2811)).toBe(false); // Kalanki
    expect(outsideServiceArea(27.6192, 85.5388)).toBe(true); // Dhulikhel: inside the old box, not served
    expect(outsideServiceArea(27.6329, 85.5216)).toBe(true); // Banepa
    expect(outsideServiceArea(28.2, 83.98)).toBe(true); // Pokhara
  });
});

describe("photoProblem", () => {
  it("accepts JPEG and PNG, refuses other types and huge files", () => {
    expect(photoProblem(file("image/jpeg"))).toBeNull();
    expect(photoProblem(file("image/gif"))).toMatch(/JPEG or PNG/);
    expect(photoProblem(file("image/png", 26 * 1024 * 1024))).toMatch(/too large/);
  });
});

describe("submitReport", () => {
  beforeEach(() => { sessionStorage.clear(); });
  afterEach(() => { vi.unstubAllGlobals(); });

  it("asks for a sign-in before sending anything", async () => {
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);
    await expect(submitReport({ category: "other", latitude: 27.7, longitude: 85.3, description: "", photo: null })).rejects.toMatchObject({ kind: "sign_in" });
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("sends the mapped category with the person's token", async () => {
    officialToken.set("tok");
    const fetchSpy = vi.fn(async () => new Response(JSON.stringify({ observation_id: "o1", duplicate: false, road_status: "caution", road_link: { message: "Linked to the road 4 m from the report." } }), { status: 202 }));
    vi.stubGlobal("fetch", fetchSpy);
    const result = await submitReport({ category: "garbage", latitude: 27.7, longitude: 85.3, description: " bags ", photo: null });
    expect(result).toMatchObject({ observationId: "o1", roadMessage: "Linked to the road 4 m from the report." });
    const [, init] = fetchSpy.mock.calls[0] as unknown as [string, RequestInit];
    const body = JSON.parse(init.body as string);
    expect(body).toMatchObject({ category_suggested: "GARBAGE", description: "bags", media_asset_ids: [], raw_metadata: { picked: "garbage" } });
    expect((init.headers as Record<string, string>).Authorization).toBe("Bearer tok");
  });

  it("clears an ended sign-in and says so", async () => {
    officialToken.set("old");
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: "Not authenticated" }), { status: 401 })));
    const error = await submitReport({ category: "other", latitude: 1, longitude: 1, description: "", photo: null }).catch((e) => e);
    expect(error).toBeInstanceOf(ReportError);
    expect(error.kind).toBe("sign_in");
    expect(officialToken.get()).toBeFalsy();
  });
});
