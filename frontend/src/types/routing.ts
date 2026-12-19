export type Coordinate = { lat: number; lon: number };
export type RouteMode = "FASTEST" | "SAFEST";
export type Vehicle = "CAR" | "MOTORCYCLE" | "FOOT";
export type NowcastFrame = "-3H" | "-1H" | "NOW" | "+1H" | "+3H" | "+6H";

export interface RouteResult {
  id: string;
  mode: RouteMode;
  status: string;
  geometry: { type: "LineString"; coordinates: number[][] };
  distance_m: number;
  duration_seconds: number;
  risk_score: number;
  road_segments: Array<{ id: string; physical_segment_id: string; name: string; highway_class: string; length_m: number; speed_kph: number; speed_source: string; flood_risk: number; bridge: boolean }>;
  warnings: string[];
  explanation: Array<{ type: string; message: string; segment_id?: string; segment_name?: string; source?: string; risk_level?: string }>;
  frame: NowcastFrame;
  provenance: Record<string, unknown>;
  data_freshness: Record<string, unknown>;
}

export interface RouteComparison {
  fastest: RouteResult;
  safest: RouteResult;
  comparison: { distance_delta_m: number; duration_delta_seconds: number; risk_reduction: number };
}

export interface RoutingContext {
  presets: Array<{ name: string; lat: number; lon: number }>;
  roads: GeoJSON.FeatureCollection<GeoJSON.LineString>;
  attribution: string;
  topology_source: string;
  disclaimer: string;
}

export interface RiskGrid extends GeoJSON.FeatureCollection<GeoJSON.Polygon> {
  metadata: { frame: NowcastFrame; cell_size_m: number; source: string; missing_factors: string[]; disclaimer: string };
}

export interface RoadEvidence {
  id: string;
  road_segment_id: string;
  condition: string;
  verification_status: "PENDING" | "VERIFIED" | "REJECTED" | "EXPIRED";
  observed_at: string;
  expires_at: string;
  provenance: Record<string, unknown>;
  notes?: string;
}

/** A route from the live OpenStreetMap network. Risk is null: there is no hazard data yet. */
export interface LiveRoute {
  id: string;
  mode: RouteMode;
  vehicle: Vehicle;
  geometry: { type: "LineString"; coordinates: number[][] };
  distance_m: number;
  /** Estimated from configured speeds, not measured traffic. */
  duration_seconds: number;
  risk_score: number | null;
  road_segments: Array<{ id: string; physical_segment_id: string; name: string; highway_class: string; length_m: number; access: string; partial: boolean }>;
  warnings: string[];
  origin_snap_distance_m: number | null;
  destination_snap_distance_m: number | null;
  calculation_ms: number;
  provenance: Record<string, unknown>;
  data_freshness: { state: string; message?: string };
  depart_at?: string | null;
  arrive_at?: string | null;
  explanation?: Array<{ type: string; message: string; segment_id?: string; segment_name?: string; source?: string }>;
}

export interface RoadNetworkStatus {
  mode: "live" | "demo";
  topology_source: string;
  import_version: string | null;
  osm_base: string | null;
  attribution: string;
  hazard_data: string;
  junctions: number;
  stretches: number;
  bounds: { west: number; south: number; east: number; north: number };
}
