import { expect, it } from "vitest";
import { STAFF_WORDS } from "./i18n-staff";
import { tr } from "./i18n";

const vars = (s: string) => (s.match(/\{\w+\}/g) ?? []).sort().join();
it("every staff word has English and Nepali with the same placeholders", () => {
  for (const [key, w] of Object.entries(STAFF_WORDS)) {
    expect(w.en.trim(), key).not.toBe("");
    expect(w.ne.trim(), key).not.toBe("");
    expect(vars(w.ne), key).toBe(vars(w.en));
  }
});
it("fills placeholders", () => {
  expect(tr("ne", "shownOf", { n: 3, m: 9 })).toBe("९ मध्ये ३ देखाइएको".replace("९", "9").replace("३", "3"));
  expect(tr("en", "shownOf", { n: 3, m: 9 })).toBe("3 of 9 shown");
});
