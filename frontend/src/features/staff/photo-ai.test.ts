import { describe, expect, it } from "vitest";
import { boxStyle, damageLabel, percent } from "./photo-ai";

describe("photo AI display", () => {
  it("places a box by its 0-1 fractions", () => {
    expect(boxStyle([0.37, 0.3881, 0.4811, 0.4632])).toEqual({ left: "37.00%", top: "38.81%", width: "11.11%", height: "7.51%" });
  });
  it("clamps boxes to the photo and drops broken ones", () => {
    expect(boxStyle([-0.1, 0.5, 1.2, 1])).toEqual({ left: "0.00%", top: "50.00%", width: "100.00%", height: "50.00%" });
    expect(boxStyle([0.5, 0.5, 0.4, 0.6])).toBeNull();
    expect(boxStyle([0.1, 0.2])).toBeNull();
    expect(boxStyle([0.1, Number.NaN, 0.3, 0.4])).toBeNull();
  });
  it("names damage in both languages and shows confidence as a percentage", () => {
    expect(damageLabel("pothole", "en")).toBe("Pothole");
    expect(damageLabel("crack", "ne")).toBe("चर्केको सडक");
    expect(damageLabel("alligator_crack", "en")).toBe("Alligator crack");
    expect(percent(0.5953)).toBe("60%");
  });
});
