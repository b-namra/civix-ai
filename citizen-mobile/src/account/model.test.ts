import { describe, expect, it } from "vitest";
import { bilingual, classifyFailure, HttpError, inLocale } from "../report/queue";
import { cleanTime, deleteReady, outsideServiceArea, plannedTripBody, toggleDay } from "./model";

describe("account rules", () => {
  it("deleting needs a password and the exact phrase", () => {
    expect(deleteReady("", "DELETE MY ACCOUNT")).toBe(false);
    expect(deleteReady("pw", "delete my account")).toBe(false);
    expect(deleteReady("pw", "DELETE MY ACCOUNT")).toBe(true);
  });
  it("knows when a spot is outside the valley", () => {
    expect(outsideServiceArea(27.7, 85.32)).toBe(false);
    expect(outsideServiceArea(28.4, 84.1)).toBe(true);
    expect(outsideServiceArea(27.7, 86.0)).toBe(true);
  });
  it("uses the real outline of the 18 municipalities, not a box", () => {
    expect(outsideServiceArea(27.7172, 85.3240)).toBe(false); // Thamel
    expect(outsideServiceArea(27.6710, 85.4298)).toBe(false); // Bhaktapur
    expect(outsideServiceArea(27.6931, 85.2811)).toBe(false); // Kalanki
    expect(outsideServiceArea(27.6192, 85.5388)).toBe(true); // Dhulikhel: inside the old box, not served
    expect(outsideServiceArea(27.6329, 85.5216)).toBe(true); // Banepa
  });
  it("reads a time of day", () => {
    expect(cleanTime("8:05")).toBe("08:05");
    expect(cleanTime("24:00")).toBeNull();
    expect(cleanTime("soon")).toBeNull();
  });
  it("toggles days and keeps them sorted", () => {
    expect(toggleDay([0, 2], 1)).toEqual([0, 1, 2]);
    expect(toggleDay([0, 1, 2], 1)).toEqual([0, 2]);
  });
  it("builds the planned-trip body the server expects", () => {
    const body = plannedTripBody("A → B", { origin: { lat: 1, lon: 2 }, destination: { lat: 3, lon: 4 }, vehicle: "CAR", mode: "SAFEST", departs_at: "08:00", days: [0, 4] });
    expect(body.kind).toBe("PLANNED");
    expect(body.plan.days).toEqual([0, 4]);
  });
});

describe("a message the server wrote in both languages", () => {
  it("keeps the Nepali text of a refused report and shows the person's language", () => {
    const outcome = classifyFailure(new HttpError(422, "Outside the service area.", "OUTSIDE_SERVICE_AREA", "सेवा क्षेत्र बाहिर।"));
    expect(outcome.kind).toBe("rejected");
    const reason = outcome.kind === "rejected" ? outcome.reason : "";
    expect(inLocale(reason, "ne")).toBe("सेवा क्षेत्र बाहिर।");
    expect(inLocale(reason, "en")).toBe("Outside the service area.");
    expect(inLocale("plain English", "ne")).toBe("plain English");
    expect(bilingual("a", "b")).toContain("a");
  });
});
