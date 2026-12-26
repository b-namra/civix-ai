import type { Coordinate, LiveRoute, Vehicle } from "./routing";

export type RoadUpdateKind = "CLOSED" | "VEHICLE_RESTRICTION" | "ONE_WAY" | "SLOW";
export type RoadUpdateCause = "CONSTRUCTION" | "WATERLOGGING" | "FLOOD" | "FALLEN_TREE" | "ACCIDENT" | "LANDSLIDE" | "EVENT" | "OTHER";
export type RoadUpdateDirection = "BOTH" | "FORWARD" | "BACKWARD";
export type RoadUpdateStatus = "PLANNED" | "ACTIVE" | "ENDED";

export interface Official {
  username: string;
  display_name: string | null;
  role: string;
  municipality_id: string | null;
  municipality_name: string | null;
  session_expires_at: string;
}

export interface LoginResult { token: string; token_type: string; expires_at: string; official: Official }

export interface SelectedStretch {
  stretch_id: string;
  name: string;
  highway_class: string | null;
  length_m: number;
  one_way_on_map: boolean;
  mapped_directions: Array<"FORWARD" | "BACKWARD">;
  /** Direction of travel along the stored geometry for a two-click selection, else null. */
  direction: "FORWARD" | "BACKWARD" | null;
  geometry: GeoJSON.LineString;
}

export interface Selection { stretches: SelectedStretch[]; total_length_m: number; note: string }

/** One piece of a part-selection: only `from_m` to `to_m` of the stretch, in the clicked direction. */
export interface SpanPiece {
  stretch_id: string; name: string; highway_class: string | null;
  from_m: number; to_m: number; stretch_length_m: number; length_m: number;
  direction: "FORWARD" | "BACKWARD"; one_way_on_map: boolean; mapped_directions: Array<"FORWARD" | "BACKWARD">;
  geometry: GeoJSON.LineString;
}
export interface SpanDetail {
  alternative: number;
  alternatives: Array<{ length_m: number; roads: string[] }>;
  length_m: number;
  start_point: Coordinate; end_point: Coordinate;
  snap_distance_m: number;
  towards_end: string | null; towards_start: string | null;
  other_roads_near_start: string[];
}
export interface SpanSelection { stretches: SpanPiece[]; total_length_m: number; note: string; detail: SpanDetail }

export interface RoadUpdateSegment { stretch_id: string; direction: RoadUpdateDirection; from_m?: number | null; to_m?: number | null }

export interface RoadUpdateInput {
  kind: RoadUpdateKind;
  cause: RoadUpdateCause;
  segments: RoadUpdateSegment[];
  allowed_vehicles: Vehicle[];
  slowdown_factor: number | null;
  starts_at: string | null;
  expected_end_at: string | null;
  note: string | null;
  /** Set after the staff member confirmed a selection longer than 1 km. */
  confirm_long?: boolean;
}

export interface RoadUpdate extends RoadUpdateInput {
  id: string;
  municipality_id: string;
  status: RoadUpdateStatus;
  ended_at: string | null;
  road_names: string[];
  geometry: GeoJSON.MultiLineString;
  created_by: string | null;
  updated_by: string | null;
  created_at: string;
  updated_at: string;
  version: number;
  on_current_map: boolean;
  /** Metres of road covered. */
  length_m?: number;
  /** An "until reopened" update in force for more than 24 hours. */
  reminder_due?: boolean;
}

export interface RoadUpdateEvent {
  action: "CREATED" | "EDITED" | "ENDED_EARLY" | "EXTENDED";
  at: string;
  by: string | null;
  reason: string | null;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
}

/** What anyone can see: no staff names, no internal notes. */
export interface PublicRoadUpdate {
  id: string;
  kind: RoadUpdateKind;
  cause: RoadUpdateCause;
  status: RoadUpdateStatus;
  road_names: string[];
  allowed_vehicles: Vehicle[];
  slowdown_factor: number | null;
  starts_at: string;
  expected_end_at: string | null;
  updated_at: string;
  geometry: GeoJSON.MultiLineString;
}

export interface Blockage {
  road: string;
  message: string;
  cause: string | null;
  kind: string | null;
  update_id: string | null;
  expected_end_at: string | null;
  segment_id: string | null;
  seconds_ahead: number;
}

export interface Proposal {
  id: string;
  kind: "BLOCKED_AHEAD" | "FASTER_ROUTE" | "NO_ROUTE";
  message: string;
  created_at: string;
  blockage: Blockage | null;
  old_eta: string | null;
  new_eta: string | null;
  old_remaining_s: number | null;
  new_remaining_s: number | null;
  saving_s: number | null;
  retry_after: string | null;
  route: LiveRoute | null;
}

export interface TripStatus {
  trip_id: string;
  revision: number;
  state: "OK" | "BLOCKED_AHEAD" | "NO_ROUTE";
  route_id: string;
  progress_s: number;
  remaining_s: number;
  eta: string;
  blockage: Blockage | null;
  proposal: Proposal | null;
  checked_at: string | null;
  check_ms: number;
  route: LiveRoute | null;
}

export const CAUSE_LABELS: Record<RoadUpdateCause, string> = {
  CONSTRUCTION: "Construction", WATERLOGGING: "Waterlogging", FLOOD: "Flood", FALLEN_TREE: "Fallen tree",
  ACCIDENT: "Accident", LANDSLIDE: "Landslide", EVENT: "Event", OTHER: "Other",
};
export const KIND_LABELS: Record<RoadUpdateKind, string> = {
  CLOSED: "Closed", VEHICLE_RESTRICTION: "Some vehicles only", ONE_WAY: "One-way", SLOW: "Slow or difficult",
};
