import type { HeatCell, Overview, OverviewRoadStatus, ScheduledClosure } from "@/lib/api/overview";

export type RainState = "forecast-down" | "warnings" | "clear";

export interface NowSummary {
  closed: number;
  likelyBlocked: number;
  /** Caution and "restricted" (an official limit that is not a closure) together. */
  caution: number;
  floodRaining: number;
  alerts: number;
  rain: { state: RainState; places: number };
  /** Nothing to report at all: no road is affected, no alert, no heat cell, nothing upcoming. */
  /** The server is still loading the road map: road figures must not read as zero. */
  roadsLoading: boolean;
  quiet: boolean;
}

export function summarise(o: Overview): NowSummary {
  const s = o.roads.statuses;
  const places = o.warnings.rain_forecast.warnings.length;
  const state: RainState = !o.warnings.rain_forecast.available ? "forecast-down" : places > 0 ? "warnings" : "clear";
  const closed = s.CLOSED.count, likelyBlocked = s.LIKELY_BLOCKED.count, caution = s.CAUTION.count + s.RESTRICTED.count;
  const alerts = o.warnings.official_alerts.length;
  return {
    closed, likelyBlocked, caution, alerts,
    roadsLoading: o.roads.loading === true,
    floodRaining: s.FLOOD_PRONE.raining_count ?? 0,
    rain: { state, places },
    quiet: o.roads.loading !== true && closed + likelyBlocked + caution + alerts + o.heatmap.cells.length + o.warnings.scheduled_closures.items.length + places === 0,
  };
}

/** The layer's colour for each road status, matching the legend. */
export const ROAD_COLOURS: Record<OverviewRoadStatus, string> = {
  CLOSED: "#d92d3a", LIKELY_BLOCKED: "#e8590c", CAUTION: "#d19a00", RESTRICTED: "#d19a00", FLOOD_PRONE: "#1c7ed6",
};

/** One polygon per heat cell, from its bounds. */
export function heatCellsToFeatures(cells: HeatCell[]): GeoJSON.FeatureCollection {
  return {
    type: "FeatureCollection",
    features: cells.map((c) => ({
      type: "Feature",
      properties: { id: c.cell_id, count: c.count, intensity: c.intensity },
      geometry: { type: "Polygon", coordinates: [[[c.bounds.west, c.bounds.south], [c.bounds.east, c.bounds.south], [c.bounds.east, c.bounds.north], [c.bounds.west, c.bounds.north], [c.bounds.west, c.bounds.south]]] },
    })),
  };
}

export function closuresToFeatures(items: ScheduledClosure[]): GeoJSON.FeatureCollection {
  return { type: "FeatureCollection", features: items.map((i) => ({ type: "Feature", properties: { id: i.id }, geometry: i.geometry })) };
}

/** [west, south, east, north] of a line or multi-line geometry, or null if it has no points. */
export function boundsOf(geometry: GeoJSON.LineString | GeoJSON.MultiLineString): [number, number, number, number] | null {
  const points = geometry.type === "LineString" ? geometry.coordinates : geometry.coordinates.flat();
  if (points.length === 0) return null;
  let w = Infinity, s = Infinity, e = -Infinity, n = -Infinity;
  for (const [lon, lat] of points) { w = Math.min(w, lon); e = Math.max(e, lon); s = Math.min(s, lat); n = Math.max(n, lat); }
  return [w, s, e, n];
}

/** Areas worth listing: those with anything to show, busiest first; wards the same way inside. */
export function busyAreas(o: Overview) {
  const load = (t: { open_incidents: { total: number }; roads_not_ok: { total: number }; active_warnings: { official_alerts: number; scheduled_closures: number; rain_forecast_cells: number } }) =>
    t.open_incidents.total + t.roads_not_ok.total + t.active_warnings.official_alerts + t.active_warnings.scheduled_closures + t.active_warnings.rain_forecast_cells;
  return o.areas
    .filter((a) => load(a) > 0)
    .map((a) => ({ ...a, wards: (a.wards ?? []).filter((w) => load(w) > 0).sort((x, y) => load(y) - load(x)) }))
    .sort((x, y) => load(y) - load(x));
}
export const warningsTotal = (t: { active_warnings: { official_alerts: number; scheduled_closures: number; rain_forecast_cells: number } }) =>
  t.active_warnings.official_alerts + t.active_warnings.scheduled_closures + t.active_warnings.rain_forecast_cells;
