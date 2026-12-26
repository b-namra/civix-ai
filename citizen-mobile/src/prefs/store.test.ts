import { describe, expect, it } from "vitest";
import { DEFAULT_PREFS, loadPrefs, savePrefs, type KeyValue } from "./store";

const memory = (initial?: string): KeyValue & { value: string | null } => {
  const box = { value: initial ?? null } as KeyValue & { value: string | null };
  box.getItem = async () => box.value;
  box.setItem = async (_k, v) => {
    box.value = v;
  };
  return box;
};

describe("prefs", () => {
  it("starts with English, not onboarded", async () => {
    expect(await loadPrefs(memory())).toEqual(DEFAULT_PREFS);
  });
  it("remembers what was saved", async () => {
    const store = memory();
    await savePrefs({ locale: "ne", onboarded: true, guest: true }, store);
    expect(await loadPrefs(store)).toEqual({ locale: "ne", onboarded: true, guest: true });
  });
  it("falls back to the defaults when the saved text is damaged", async () => {
    expect(await loadPrefs(memory("{nope"))).toEqual(DEFAULT_PREFS);
  });
  it("ignores odd values", async () => {
    expect(await loadPrefs(memory('{"locale":"fr","onboarded":"yes"}'))).toEqual(DEFAULT_PREFS);
  });
});
