export type AppTab = "map" | "alerts" | "report" | "activity" | "profile";
export type MapMode = "overall" | "roads" | "rain" | "water" | "hazards";
export type VerificationState =
  "VERIFIED" | "COMMUNITY_REPORTED" | "AI_PROVISIONAL" | "FORECAST";
export type Severity = "normal" | "elevated" | "significant" | "severe";
export interface Coordinate {
  latitude: number;
  longitude: number;
}
export interface Evidence {
  id: string;
  kind: "photo" | "video" | "official" | "weather";
  source: string;
  timestamp: string;
  verification: VerificationState;
  approximateLocation: string;
  corroborations: number;
}
export interface CitizenIncident {
  id: string;
  category: string;
  title: string;
  severity: Severity;
  verification: VerificationState;
  locationName: string;
  coordinate: Coordinate;
  firstSeen: string;
  lastConfirmed: string;
  observationCount: number;
  roadImpact?: {
    state: "CAUTION" | "DISRUPTED" | "CLOSED";
    addedMinutes?: number;
    addedKm?: number;
    freshness: string;
    official: boolean;
  };
  evidence: Evidence[];
  municipalityStatus: string;
  publicState: string;
  resolutionState?: string;
}
export interface HeatComponent {
  label: string;
  value: number;
  explanation: string;
}
export interface HeatZone {
  id: string;
  name: string;
  coordinate: Coordinate;
  level: Severity;
  score: number;
  rainfall: number;
  observed: boolean;
  incidentIds: string[];
  components: HeatComponent[];
  updatedAt: string;
}
export interface PublicAlert {
  id: string;
  title: string;
  body: string;
  severity: Severity;
  area: string;
  issuedAt: string;
  incidentId: string;
  zoneId: string;
  read: boolean;
}
export interface ReportActivity {
  id: string;
  title: string;
  locationName: string;
  submittedAt: string;
  status:
    | "SUBMITTED"
    | "AI_ANALYZED"
    | "UNDER_REVIEW"
    | "VERIFIED"
    | "ACKNOWLEDGED"
    | "ASSIGNED"
    | "IN_PROGRESS"
    | "RESOLVED";
  linkedIncidentId?: string;
  strengthenedCount?: number;
}
export interface SavedArea {
  id: string;
  label: string;
  name: string;
  coordinate: Coordinate;
  radiusM: number;
}
export interface PublicSituation {
  incidents: CitizenIncident[];
  zones: HeatZone[];
  alerts: PublicAlert[];
  fetchedAt: string;
  cached: boolean;
  demo: boolean;
}
