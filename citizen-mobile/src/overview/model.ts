/** `GET /overview`: the city in one answer, the same for everyone. Pure helpers are tested. */
export type OverviewWindow = "24h" | "7d" | "30d";
export type OverviewRoadStatus = "CLOSED" | "RESTRICTED" | "LIKELY_BLOCKED" | "CAUTION" | "FLOOD_PRONE";

export interface HeatCell {
  cell_id: string;
  center: { lat: number; lon: number };
  bounds: { south: number; west: number; north: number; east: number };
  count: number;
  by_category: Record<string, number>;
  /** 0 to 1, log-scaled against the busiest cell. */
  intensity: number;
}
export interface RoadCount {
  count: number;
  km: number | null;
}
export interface RoadFeature {
  type: "Feature";
  properties: { road_stretch_id: string; status: OverviewRoadStatus; name: string | null };
  geometry: { type: "LineString"; coordinates: number[][] };
}
export interface ScheduledClosure {
  id: string;
  kind: string;
  cause: string;
  road_names: string[];
  municipality: string | null;
  starts_at: string;
  expected_end_at: string | null;
  stretches: number;
}
export interface OfficialAlert {
  id: string;
  title: string;
  body: string | null;
  severity: number | null;
  category: string;
  issued_at: string;
  expires_at: string | null;
}
export interface AreaTally {
  open_incidents: { total: number; by_category: Record<string, number> };
  roads_not_ok: { total: number; by_status: Record<string, number> };
  active_warnings: { official_alerts: number; scheduled_closures: number; rain_forecast_cells: number };
}
export interface OverviewArea extends AreaTally {
  municipality: { code: string; name: string } | null;
  wards: (AreaTally & { ward: { code: string; name: string } })[] | null;
}
export interface Overview {
  generated_at: string;
  heatmap: { cells: HeatCell[] };
  roads: {
    network_available: boolean;
    statuses: Record<Exclude<OverviewRoadStatus, "FLOOD_PRONE">, RoadCount> & {
      FLOOD_PRONE: RoadCount & { raining_count?: number };
    };
    layer: { features: RoadFeature[]; truncated: boolean } | null;
  };
  warnings: {
    scheduled_closures: { items: ScheduledClosure[] };
    official_alerts: OfficialAlert[];
    rain_forecast: { available: boolean; warnings: unknown[] };
  };
  areas: OverviewArea[];
}

export type RainState = "forecast-down" | "warnings" | "clear";
export interface NowSummary {
  closed: number;
  likelyBlocked: number;
  /** Caution and "restricted" (an official limit that is not a closure) together. */
  caution: number;
  floodRaining: number;
  alerts: number;
  upcoming: number;
  rain: { state: RainState; places: number };
  /** Nothing to report: no road affected, no alert, no heat, nothing upcoming. */
  quiet: boolean;
}

export function summarise(o: Overview): NowSummary {
  const s = o.roads.statuses;
  const places = o.warnings.rain_forecast.warnings.length;
  const rain: RainState = !o.warnings.rain_forecast.available ? "forecast-down" : places > 0 ? "warnings" : "clear";
  const closed = s.CLOSED.count;
  const likelyBlocked = s.LIKELY_BLOCKED.count;
  const caution = s.CAUTION.count + s.RESTRICTED.count;
  const alerts = o.warnings.official_alerts.length;
  const upcoming = o.warnings.scheduled_closures.items.length;
  return {
    closed,
    likelyBlocked,
    caution,
    alerts,
    upcoming,
    floodRaining: s.FLOOD_PRONE.raining_count ?? 0,
    rain: { state: rain, places },
    quiet: closed + likelyBlocked + caution + alerts + upcoming + places + o.heatmap.cells.length === 0,
  };
}

/** The colour of each road status, the same as the web legend. */
export const ROAD_COLOURS: Record<OverviewRoadStatus, string> = {
  CLOSED: "#d92d3a",
  LIKELY_BLOCKED: "#e8590c",
  CAUTION: "#d19a00",
  RESTRICTED: "#d19a00",
  FLOOD_PRONE: "#1c7ed6",
};

const load = (t: AreaTally) =>
  t.open_incidents.total +
  t.roads_not_ok.total +
  t.active_warnings.official_alerts +
  t.active_warnings.scheduled_closures +
  t.active_warnings.rain_forecast_cells;
export const areaLoad = load;

/** Areas worth listing: those with anything to show, busiest first; wards the same way inside. */
export function busyAreas(o: Overview) {
  return o.areas
    .filter((a) => load(a) > 0)
    .map((a) => ({ ...a, wards: (a.wards ?? []).filter((w) => load(w) > 0).sort((x, y) => load(y) - load(x)) }))
    .sort((x, y) => load(y) - load(x));
}

/** One polygon per heat cell, drawn from its bounds. */
export function heatCellsToFeatures(cells: HeatCell[]): GeoJSON.FeatureCollection {
  return {
    type: "FeatureCollection",
    features: cells.map((c) => ({
      type: "Feature",
      properties: { id: c.cell_id, count: c.count, intensity: c.intensity },
      geometry: {
        type: "Polygon",
        coordinates: [
          [
            [c.bounds.west, c.bounds.south],
            [c.bounds.east, c.bounds.south],
            [c.bounds.east, c.bounds.north],
            [c.bounds.west, c.bounds.north],
            [c.bounds.west, c.bounds.south],
          ],
        ],
      },
    })),
  };
}

/** The pale-to-dark red a heat cell gets. */
export function heatColour(intensity: number): string {
  const i = Math.max(0, Math.min(1, intensity));
  const alpha = 0.18 + 0.5 * i;
  return `rgba(217, 45, 58, ${alpha.toFixed(2)})`;
}
