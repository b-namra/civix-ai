/** Turn the API's "my reports" rows into the app's own shape. Pure, so it is tested alone. */
import type { MyIncident, MyReport, RoadStatus } from "./status";

export interface MineRow {
  observation_id: string;
  client_id: string | null;
  category: string | null;
  description: string | null;
  latitude: number | null;
  longitude: number | null;
  observed_at: string | null;
  received_at: string | null;
  incident: {
    id: string;
    status: string;
    resolved_at: string | null;
    confirmed_by_reporter: boolean;
    can_respond: boolean;
    respond_until: string | null;
    resolution: {
      resolution_type: string | null;
      note: string | null;
      after_photo_recorded: boolean;
      after_photo_url: string | null;
    } | null;
  } | null;
  road_status?: { status: RoadStatus["status"]; confidence: number; reasons: string[] } | null;
}

export function reportFromApi(row: MineRow): MyReport {
  const incident = row.incident;
  const mapped: MyIncident | null = incident && {
    id: incident.id,
    status: incident.status,
    resolvedAt: incident.resolved_at,
    confirmedByReporter: incident.confirmed_by_reporter,
    canRespond: incident.can_respond,
    respondUntil: incident.respond_until,
    resolution: incident.resolution && {
      resolutionType: incident.resolution.resolution_type,
      note: incident.resolution.note,
      afterPhotoRecorded: incident.resolution.after_photo_recorded,
      afterPhotoUrl: incident.resolution.after_photo_url,
    },
  };
  return {
    observationId: row.observation_id,
    clientId: row.client_id,
    category: row.category,
    description: row.description,
    latitude: row.latitude,
    longitude: row.longitude,
    observedAt: row.observed_at,
    receivedAt: row.received_at,
    incident: mapped,
    roadStatus: row.road_status ?? null,
  };
}
