import { describe, expect, it } from "vitest";
import type { Overview } from "@/lib/api/overview";
import { boundsOf, busyAreas, heatCellsToFeatures, summarise } from "./overview-model";

const zero = { count: 0, km: 0 };
const base = (over: Partial<Overview> = {}): Overview => ({
  generated_at: "2026-12-22T07:00:00Z", cache_seconds: 60, filters: { category: null, window: "7d" }, disclaimer: "",
  sources: { rain: { available: false, last_success_at: null, checked_at: null }, rain_forecast: { available: true, last_success_at: null, checked_at: null }, incidents: { latest_change_at: null }, road_verdicts: { latest_at: null }, official_road_updates: { latest_change_at: null }, official_alerts: { latest_published_at: null } },
  heatmap: { cell_m: 350, min_cell_count: 3, cells: [], hidden_cells: 0 },
  roads: { network_available: true, statuses: { CLOSED: zero, RESTRICTED: zero, LIKELY_BLOCKED: zero, CAUTION: zero, FLOOD_PRONE: { ...zero, raining_count: 0 } }, layer: null },
  warnings: { scheduled_closures: { within_hours: 72, items: [] }, official_alerts: [], rain_forecast: { available: true, message: null, last_success_at: null, horizon_hours: 24, warnings: [] } },
  areas: [], ...over,
});

describe("summarise", () => {
  it("says quiet when nothing is reported", () => { expect(summarise(base()).quiet).toBe(true); });
  it("counts closed, likely blocked, and caution with restricted together", () => {
    const o = base();
    o.roads.statuses.CLOSED = { count: 2, km: 1 }; o.roads.statuses.LIKELY_BLOCKED = { count: 1, km: 0.2 }; o.roads.statuses.CAUTION = { count: 3, km: 1 }; o.roads.statuses.RESTRICTED = { count: 2, km: 1 };
    expect(summarise(o)).toMatchObject({ closed: 2, likelyBlocked: 1, caution: 5, quiet: false });
  });
  it("knows when the rain forecast is down, has warnings, or is clear", () => {
    const down = base(); down.warnings.rain_forecast.available = false;
    expect(summarise(down).rain.state).toBe("forecast-down");
    const wet = base(); wet.warnings.rain_forecast.warnings = [{ cell_id: "a", center: { lat: 1, lon: 1 } }, { cell_id: "b", center: { lat: 1, lon: 1 } }];
    expect(summarise(wet).rain).toEqual({ state: "warnings", places: 2 });
    expect(summarise(base()).rain.state).toBe("clear");
  });
});

describe("geometry helpers", () => {
  it("makes a square from a cell's bounds", () => {
    const f = heatCellsToFeatures([{ cell_id: "c", center: { lat: 0, lon: 0 }, bounds: { south: 1, west: 2, north: 3, east: 4 }, count: 3, by_category: {}, intensity: 1 }]);
    expect((f.features[0].geometry as GeoJSON.Polygon).coordinates[0]).toEqual([[2, 1], [4, 1], [4, 3], [2, 3], [2, 1]]);
  });
  it("finds the bounds of a multi-line", () => {
    expect(boundsOf({ type: "MultiLineString", coordinates: [[[85.3, 27.6], [85.4, 27.7]], [[85.2, 27.8]]] })).toEqual([85.2, 27.6, 85.4, 27.8]);
    expect(boundsOf({ type: "MultiLineString", coordinates: [] })).toBeNull();
  });
});

describe("busyAreas", () => {
  it("drops areas and wards with nothing and puts the busiest first", () => {
    const t = (inc: number) => ({ open_incidents: { total: inc, by_category: {} }, roads_not_ok: { total: 0, by_status: {} }, active_warnings: { official_alerts: 0, scheduled_closures: 0, rain_forecast_cells: 0 } });
    const o = base({ areas: [
      { municipality: { code: "A", name: "A" }, ...t(1), wards_loaded: false, wards: null },
      { municipality: { code: "B", name: "B" }, ...t(5), wards_loaded: true, wards: [{ ward: { code: "1", name: "1" }, ...t(0) }, { ward: { code: "2", name: "2" }, ...t(5) }] },
      { municipality: { code: "C", name: "C" }, ...t(0), wards_loaded: false, wards: null },
    ] });
    const out = busyAreas(o);
    expect(out.map((a) => a.municipality?.code)).toEqual(["B", "A"]);
    expect(out[0].wards.map((w) => w.ward.code)).toEqual(["2"]);
  });
});
