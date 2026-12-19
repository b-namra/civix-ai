import { describe, expect, it } from "vitest";
import { english, nepali, translate } from "./i18n";

const keys = Object.keys(english) as (keyof typeof english)[];
const vars = (text: string) => [...text.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();

describe("English and Nepali", () => {
  it("has Nepali text for every English string", () => {
    expect(Object.keys(nepali).sort()).toEqual([...keys].sort());
    for (const key of keys) expect(nepali[key].trim().length, key).toBeGreaterThan(0);
  });

  it("uses the same placeholders in both languages", () => {
    for (const key of keys) expect(vars(nepali[key]), key).toEqual(vars(english[key]));
  });

  it("is really written in Devanagari, apart from the app's own name and codes", () => {
    const untranslated = keys.filter((key) => {
      const text = nepali[key];
      return !/[\u0900-\u097f]/.test(text);
    });
    expect(untranslated).toEqual([]);
  });

  it("fills in values", () => {
    expect(translate("en", "gpsFound", { m: 8 })).toBe("Position found (±8 m)");
    expect(translate("ne", "answerBy", { d: 3 })).toContain("3");
  });

  it("carries the required sign-in prompt word for word in English", () => {
    expect(english.signInPrompt).toBe("Sign in so your report counts toward road status.");
  });
});
