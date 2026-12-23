import { apiRequest } from "./http";

export type OverviewWindow = "24h" | "7d" | "30d";
/** The six report categories, as the overview filter takes them. */
export const OVERVIEW_CATEGORIES = ["ROAD_DAMAGE", "GARBAGE", "ILLEGAL_DUMPING", "WATERLOGGING", "ROAD_OBSTRUCTION", "OTHER"] as const;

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
export interface RoadCount { count: number; km: number | null }
export interface RoadFeature {
  type: "Feature";
  id?: string;
  properties: { road_stretch_id: string; status: OverviewRoadStatus; name: string | null; percentile?: number };
  geometry: GeoJSON.LineString;
}
export interface ScheduledClosure {
  id: string; kind: string; cause: string; road_names: string[]; municipality: string | null;
  starts_at: string; expected_end_at: string | null; stretches: number; geometry: GeoJSON.MultiLineString;
}
export interface OfficialAlert { id: string; title: string; body: string | null; severity: number | null; category: string; issued_at: string; expires_at: string | null }
export interface RainWarning { cell_id: string; center: { lat: number; lon: number }; [key: string]: unknown }
export interface AreaTally {
  open_incidents: { total: number; by_category: Record<string, number> };
  roads_not_ok: { total: number; by_status: Record<string, number> };
  active_warnings: { official_alerts: number; scheduled_closures: number; rain_forecast_cells: number };
}
export interface OverviewArea extends AreaTally {
  municipality: { code: string; name: string } | null;
  note?: string;
  wards_loaded: boolean;
  wards: Array<AreaTally & { ward: { code: string; name: string } }> | null;
}
export interface Overview {
  generated_at: string;
  cache_seconds: number;
  filters: { category: string | null; window: OverviewWindow };
  disclaimer: string;
  sources: {
    rain: { available: boolean; last_success_at: string | null; checked_at: string | null };
    rain_forecast: { available: boolean; last_success_at: string | null; checked_at: string | null };
    incidents: { latest_change_at: string | null };
    road_verdicts: { latest_at: string | null };
    official_road_updates: { latest_change_at: string | null };
    official_alerts: { latest_published_at: string | null };
  };
  heatmap: { cell_m: number; min_cell_count: number; cells: HeatCell[]; hidden_cells: number };
  roads: {
    network_available: boolean;
    /** True while the server is still loading the road map. The road figures are then not final. */
    loading?: boolean;
    statuses: Record<Exclude<OverviewRoadStatus, "FLOOD_PRONE">, RoadCount> & { FLOOD_PRONE: RoadCount & { raining_count?: number; rain_available?: boolean } };
    layer: { type: "FeatureCollection"; truncated: boolean; features: RoadFeature[] } | null;
  };
  warnings: {
    scheduled_closures: { within_hours: number; items: ScheduledClosure[] };
    official_alerts: OfficialAlert[];
    rain_forecast: { available: boolean; message: string | null; last_success_at: string | null; horizon_hours: number; warnings: RainWarning[] };
  };
  areas: OverviewArea[];
}

/** How long one overview request may take before the page stops waiting. Tests shorten it. */
export const overviewTimeout = { ms: 30_000, loadingPollMs: 3_000 };

/** True when the request ran out of time, as opposed to the API answering with an error. */
export function isOverviewTimeout(error: unknown): boolean {
  return error instanceof DOMException && error.name === "TimeoutError";
}

/**
 * GET /overview: public, the same for everyone. The first answer after the server starts
 * can be slow on a big road map, so the limit is generous but not endless. The limit applies
 * even when the caller (react-query) passes its own signal, which only cancels.
 */
export function getOverview(opts: { category?: string | null; window: OverviewWindow }, signal?: AbortSignal): Promise<Overview> {
  const params = new URLSearchParams({ window: opts.window });
  if (opts.category) params.set("category", opts.category);
  const limit = AbortSignal.timeout(overviewTimeout.ms);
  return apiRequest(`/overview?${params}`, { signal: signal ? AbortSignal.any([signal, limit]) : limit });
}
