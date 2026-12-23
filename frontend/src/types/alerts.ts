/** The signed-in person's alerts and followed areas (GET /alerts, /alerts/subscriptions). */
export interface Words { en: string; ne: string }

export interface UserAlert {
  id: string;
  kind: "ROAD_STATUS" | "RAIN" | string;
  status: "CLOSED" | "LIKELY_BLOCKED" | null | string;
  source: "OFFICIAL" | "CITIZEN_REPORTS" | "RAIN_HEURISTIC" | string;
  stretch_id: string | null;
  subscription_id: string | null;
  title: Words;
  body: Words;
  delivery: string;
  created_at: string;
  read_at: string | null;
}

export interface AlertList { unread: number; alerts: UserAlert[] }

export interface FollowedArea {
  id: string;
  kind: "AREA" | "TRIP";
  name: string;
  latitude: number | null;
  longitude: number | null;
  radius_m: number | null;
  trip_id: string | null;
  stretches: number;
  active: boolean;
  expires_at: string | null;
}

export interface Account { username: string; display_name: string | null; role: string; municipality_name: string | null; ward_codes?: string[] }
