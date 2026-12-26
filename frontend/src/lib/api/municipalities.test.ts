import { describe, expect, it } from "vitest";
import { nearestMunicipality, shortMunicipalityName, usernameProblem } from "./municipalities";

describe("municipality helpers", () => {
  it("shortens names", () => {
    expect(shortMunicipalityName("Kathmandu Metropolitan City")).toBe("Kathmandu");
    expect(shortMunicipalityName("Lalitpur Metropolitan City")).toBe("Lalitpur");
    expect(shortMunicipalityName("Bhaktapur Municipality")).toBe("Bhaktapur");
    expect(shortMunicipalityName("Municipality")).toBe("Municipality");
  });
  const centres = [
    { code: "KMC", at: { lat: 27.7172, lon: 85.324 } },
    { code: "LMC", at: { lat: 27.6644, lon: 85.3188 } },
    { code: "BMC", at: { lat: 27.671, lon: 85.4298 } },
  ];
  it("picks the nearest centre, and none when far away", () => {
    expect(nearestMunicipality({ lat: 27.668, lon: 85.42 }, centres)).toBe("BMC");
    expect(nearestMunicipality({ lat: 27.665, lon: 85.31 }, centres)).toBe("LMC");
    expect(nearestMunicipality({ lat: 28.2, lon: 83.98 }, centres)).toBeNull();
    expect(nearestMunicipality({ lat: 27.7, lon: 85.3 }, [])).toBeNull();
  });
  it("explains a bad username", () => {
    expect(usernameProblem("")).toBeNull();
    expect(usernameProblem("asha_k.1-2")).toBeNull();
    expect(usernameProblem("asha k")).toMatch(/spaces/);
    expect(usernameProblem("asha@k")).toMatch(/only letters/);
    expect(usernameProblem("नमस्ते")).toMatch(/only letters/);
    expect(usernameProblem("ab")).toMatch(/at least 3/);
  });
});
