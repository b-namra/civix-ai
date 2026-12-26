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
