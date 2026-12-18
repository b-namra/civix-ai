import { describe, expect, it } from "vitest";
import { routeProgress } from "./progress";
import { bannerText, buildManeuvers } from "./turns";

// About 300 m east along Road A, then about 220 m north along Road B: a left turn.
const line = [[85.3, 27.7], [85.3015, 27.7], [85.303, 27.7], [85.303, 27.701], [85.303, 27.702]];
const segments = [{ name: "Road A", length_m: 296 }, { name: "Road B", length_m: 222 }];

describe("turn instructions from the route line", () => {
  it("names the turn, its side and the next road", () => {
    const steps = buildManeuvers(line, segments);
    expect(steps.map((s) => s.type)).toEqual(["depart", "turn", "arrive"]);
    expect(steps[0].text).toBe("Head east on Road A");
    expect(steps[1]).toMatchObject({ side: "left", road: "Road B", text: "Turn left onto Road B" });
    expect(bannerText(steps[1], 200)).toBe("In 200 m turn left onto Road B");
  });

  it("follows progress along the route and spots leaving it", () => {
    const steps = buildManeuvers(line, segments);
    const midway = routeProgress(line, 120, steps, [85.3015, 27.7]);
    expect(midway.next?.road).toBe("Road B");
    expect(midway.toNextM).toBeGreaterThan(130);
    expect(midway.toNextM).toBeLessThan(170);
    expect(midway.offRoute).toBe(false);
    expect(midway.remainingS).toBeGreaterThan(80);
    const away = routeProgress(line, 120, steps, [85.3015, 27.7012]);
    expect(away.offRoute).toBe(true);
  });
});
