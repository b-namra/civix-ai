import { beforeEach, describe, expect, it } from "vitest";
import { applyTheme, isMonoPath, readChoice, setChoice, THEME_HEAD_SCRIPT } from "./theme";

describe("colour mode", () => {
  beforeEach(() => { localStorage.clear(); document.documentElement.className = ""; document.documentElement.removeAttribute("data-theme"); });
  it("only City overview and staff Incidents use the new colours for now", () => {
    expect(["/", "/overview", "/staff/incidents"].every(isMonoPath)).toBe(true);
    expect(["/route", "/staff", "/staff/roads", "/my-reports"].some(isMonoPath)).toBe(false);
  });
  it("remembers the choice and applies it to the page", () => {
    expect(readChoice()).toBe("system");
    setChoice("dark");
    expect(readChoice()).toBe("dark");
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
    applyTheme("/overview");
    expect(document.documentElement.classList.contains("mono")).toBe(true);
    applyTheme("/route");
    expect(document.documentElement.classList.contains("mono")).toBe(false);
  });
  it("the head script sets the mode before the page draws (no flash)", () => {
    localStorage.setItem("civix.theme", "dark");
    new Function(THEME_HEAD_SCRIPT)();
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
  });
});
