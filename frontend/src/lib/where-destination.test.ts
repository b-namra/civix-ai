import { describe, expect, it } from "vitest";
import { destinationText, type Where } from "./where";
import { matchIncidents } from "@/components/dashboard/incident-search";
import type { Incident } from "@/types";

const nagarjun: Where = { road: null, near_road: null, municipality: { code: "NAGARJUN", name: "Nagarjun Municipality", name_ne: "नागार्जुन नगरपालिका" }, ward: { name: "Nagarjun-03", name_ne: null, number: 3 } };

describe("where a report goes", () => {
  it("says the municipality and ward before and after sending, in both languages", () => {
    expect(destinationText(nagarjun, "en", "before")).toBe("This will go to Nagarjun Municipality, ward 3");
    expect(destinationText(nagarjun, "en", "after")).toBe("Sent to Nagarjun Municipality, ward 3");
    expect(destinationText(nagarjun, "ne", "before")).toBe("यो रिपोर्ट नागार्जुन नगरपालिका, वडा नं. ३ मा जानेछ");
    expect(destinationText(nagarjun, "ne", "after")).toBe("नागार्जुन नगरपालिका, वडा नं. ३ मा पठाइयो");
  });
  it("leaves the ward out when unknown, and says nothing outside every municipality", () => {
    expect(destinationText({ ...nagarjun, ward: null }, "en", "before")).toBe("This will go to Nagarjun Municipality");
    expect(destinationText({ ...nagarjun, municipality: null }, "en", "before")).toBeNull();
    expect(destinationText(undefined, "en", "after")).toBeNull();
  });
});

describe("command centre search", () => {
  const inc = (id: string, category: string) => ({ id, category, title: category.toLowerCase().replace("_", " ") } as unknown as Incident);
  const list = [inc("50d99aab-247b-4be5", "ROAD_DAMAGE"), inc("b27857ad-1c36", "GARBAGE")];
  it("finds by ID, by type in English or Nepali, and nothing for one letter", () => {
    expect(matchIncidents(list, "50d99").map((i) => i.id)).toEqual(["50d99aab-247b-4be5"]);
    expect(matchIncidents(list, "road damage").map((i) => i.category)).toEqual(["ROAD_DAMAGE"]);
    expect(matchIncidents(list, "फोहोर").map((i) => i.category)).toEqual(["GARBAGE"]);
    expect(matchIncidents(list, "r")).toEqual([]);
  });
});

import { areaText } from "./where";
import { applyAlertUpdate, splitAlerts } from "./alerts-state";
import type { UserAlert } from "@/types/alerts";

describe("nearest ward", () => {
  it("says when the ward was assigned as the nearest one", () => {
    const w: Where = { road: null, near_road: null, municipality: { code: "KMC", name: "Kathmandu Metropolitan City", name_ne: "काठमाडौँ महानगरपालिका" }, ward: { name: "Kathmandu-19", name_ne: null, number: 19, assigned: "NEAREST" } };
    expect(areaText(w, "en")).toBe("Kathmandu Metropolitan City ward 19 (nearest ward)");
    expect(areaText(w, "ne")).toBe("काठमाडौँ महानगरपालिका वडा नं. 19 (नजिकको वडा)");
    expect(areaText({ ...w, ward: { ...w.ward!, assigned: "IN_WARD" } }, "en")).toBe("Kathmandu Metropolitan City ward 19");
  });
});

describe("official alerts that end", () => {
  const base = (over: Partial<UserAlert>): UserAlert => ({ id: "a1", kind: "OFFICIAL", status: null, source: "OFFICIAL", stretch_id: null, subscription_id: null, title: { en: "T", ne: "T" }, body: { en: "B", ne: "B" }, delivery: "DELIVERED", created_at: "2026-12-26T10:00:00Z", read_at: null, data: { area_alert_id: "x", version: 1 }, area_alert: { id: "x", status: "ACTIVE", label: { en: "Active", ne: "सक्रिय" }, in_force: true, version: 1, sent_at: null, expires_at: null, ended_at: null, ends_at: null }, ...over });
  it("replaces an alert by id on alert_update and moves it to history", () => {
    const list = { unread: 1, alerts: [base({})] };
    const ended = base({ area_alert: { ...base({}).area_alert!, status: "ENDED", label: { en: "Ended", ne: "समाप्त" }, in_force: false } });
    const next = applyAlertUpdate(list, ended)!;
    expect(next.alerts).toHaveLength(1);
    expect(next.unread).toBe(0);
    expect(splitAlerts(next.alerts)).toEqual({ active: [], ended: [ended] });
  });
  it("keeps only the newest copy of an alert sent again, and other alerts stay active", () => {
    const v1 = base({ id: "c1" }), v2 = base({ id: "c2", data: { area_alert_id: "x", version: 2 }, created_at: "2026-12-26T11:00:00Z" });
    const road = base({ id: "r", kind: "ROAD_STATUS", source: "OFFICIAL", data: {}, area_alert: null });
    expect(splitAlerts([v1, v2, road]).active.map((a) => a.id)).toEqual(["c2", "r"]);
    expect(applyAlertUpdate({ unread: 0, alerts: [v1] }, base({ id: "zzz" }))!.alerts).toEqual([v1]);
  });
});
