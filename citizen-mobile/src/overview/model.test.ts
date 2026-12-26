import { describe, expect, it } from "vitest";
import { busyAreas, heatCellsToFeatures, heatColour, summarise, type Overview } from "./model";

const zero = { count: 0, km: 0 };
const base = (): Overview => ({
  generated_at: "2026-12-23T08:00:00Z",
  heatmap: { cells: [] },
  roads: {
    network_available: true,
    statuses: { CLOSED: zero, RESTRICTED: zero, LIKELY_BLOCKED: zero, CAUTION: zero, FLOOD_PRONE: zero },
    layer: null,
  },
  warnings: { scheduled_closures: { items: [] }, official_alerts: [], rain_forecast: { available: true, warnings: [] } },
  areas: [],
});
const tally = (open: number) => ({
  open_incidents: { total: open, by_category: {} },
  roads_not_ok: { total: 0, by_status: {} },
  active_warnings: { official_alerts: 0, scheduled_closures: 0, rain_forecast_cells: 0 },
});

describe("overview model", () => {
  it("says quiet when there is nothing to report", () => {
    expect(summarise(base()).quiet).toBe(true);
  });
  it("counts restricted roads with caution and reports the rain forecast state", () => {
    const o = base();
    o.roads.statuses.CAUTION = { count: 2, km: 1 };
    o.roads.statuses.RESTRICTED = { count: 1, km: 1 };
    o.warnings.rain_forecast = { available: false, warnings: [] };
    const s = summarise(o);
    expect(s.caution).toBe(3);
    expect(s.rain.state).toBe("forecast-down");
    expect(s.quiet).toBe(false);
  });
  it("lists only areas with something to show, busiest first", () => {
    const o = base();
    o.areas = [
      { municipality: { code: "a", name: "A" }, wards: null, ...tally(1) },
      { municipality: { code: "b", name: "B" }, wards: null, ...tally(5) },
      { municipality: { code: "c", name: "C" }, wards: null, ...tally(0) },
    ];
    expect(busyAreas(o).map((a) => a.municipality?.code)).toEqual(["b", "a"]);
  });
  it("draws a heat cell as a closed polygon", () => {
    const [feature] = heatCellsToFeatures([
      { cell_id: "x", center: { lat: 1, lon: 1 }, bounds: { south: 0, west: 0, north: 1, east: 1 }, count: 3, by_category: {}, intensity: 1 },
    ]).features;
    const ring = (feature!.geometry as GeoJSON.Polygon).coordinates[0]!;
    expect(ring[0]).toEqual(ring[ring.length - 1]);
  });
  it("makes busier cells darker", () => {
    const alpha = (c: string) => Number(c.split(",")[3]!.replace(")", ""));
    expect(alpha(heatColour(1))).toBeGreaterThan(alpha(heatColour(0.1)));
    expect(alpha(heatColour(9))).toBe(alpha(heatColour(1)));
  });
});
