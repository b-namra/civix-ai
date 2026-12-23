import { beforeEach, describe, expect, it } from "vitest";
import { readChoice, setChoice, THEME_HEAD_SCRIPT } from "./theme";

describe("colour mode", () => {
  beforeEach(() => { localStorage.clear(); document.documentElement.className = ""; document.documentElement.removeAttribute("data-theme"); });
  it("remembers the choice and applies it to the page", () => {
    expect(readChoice()).toBe("system");
    setChoice("dark");
    expect(readChoice()).toBe("dark");
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
  });
  it("the head script sets the mode before the page draws (no flash)", () => {
    localStorage.setItem("civix.theme", "dark");
    new Function(THEME_HEAD_SCRIPT)();
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
  });
});
