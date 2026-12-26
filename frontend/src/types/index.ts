export type Severity = "critical" | "high" | "moderate" | "low" | "informational";
export type FreshnessState = "live" | "fresh" | "stale" | "unavailable";
export type DataKind = "observed" | "derived" | "prediction" | "ai-summary";

export interface GeoPoint { latitude: number; longitude: number }
export interface Provenance {
  provider: string;
  upstreamSource?: string;
  observedAt: string;
  fetchedAt: string;
  freshness: FreshnessState;
  confidence?: number;
  transformation?: string;
}

export interface IncidentEvent {
  id: string;
  timestamp: string;
  title: string;
  detail?: string;
  source: string;
  kind: DataKind;
}

export interface Incident {
  id: string;
  title: string;
  category: string;
  locationName: string;
  location: GeoPoint;
  status: string;
  severity: Severity;
  /** null until the incident has been scored; never shown as 0. */
  severityScore: number | null;
  priorityScore: number | null;
  confidence: number | null;
  firstDetected: string;
  updatedAt: string;
  observationCount: number;
  assignedAuthority?: string;
  summary: string;
  affectedInfrastructure: string[];
  nearbyFacilities: string[];
  riskFactors: string[];
  provenance: Provenance;
  timeline: IncidentEvent[];
  verificationState?: "VERIFIED" | "COMMUNITY_REPORTED" | "AI_PROVISIONAL" | "REJECTED";
  publicState?: "PRIVATE_REVIEW" | "COMMUNITY_REPORTED" | "AI_PROVISIONAL" | "VERIFIED_PUBLIC" | "PUBLIC_ALERT" | "SUPPRESSED" | "RESOLVED";
  ward?: string;
  road?: string;
  aiAssessment?: { classification: string; confidence: number; characteristics: string[]; uncertainty: string; modelVersion: string };
  evidence?: EvidenceItem[];
  assignment?: { team: string; dueAt: string; notes: string };
  roadImpact?: { state: "CAUTION" | "DISRUPTED" | "CLOSED"; segments: string[]; addedMinutes?: number; confidence: number };
}

export interface EvidenceItem {
  id: string;
  kind: "photo" | "video" | "official";
  source: "Citizen observation" | "Municipal officer" | "Official provider";
  timestamp: string;
  verification: string;
  thumbnail?: string;
}

export interface CivicHeatCell {
  id: string;
  name: string;
  center: GeoPoint;
  pressure: number;
  priority: number;
  rainfall: number;
  water: number;
  updatedAt: string;
  incidentIds: string[];
  components: { label: string; value: number; explanation: string }[];
}

export interface Observation {
  id: string;
  timestamp: string;
  source: string;
  type: string;
  locationName: string;
  location: GeoPoint;
  confidence: number;
  linkedIncident?: string;
  indicator: string;
  normalized: boolean;
  provenance: Provenance;
}

export interface Facility {
  id: string;
  name: string;
  type: "hospital" | "police" | "fire" | "school" | "bridge" | "government" | "evacuation";
  locationName: string;
  location: GeoPoint;
  status: "operational" | "limited" | "disrupted";
  access: string;
  nearbyIncidentIds: string[];
  provenance: Provenance;
}

export interface EnvironmentMetric {
  id: string;
  label: string;
  value: string;
  trend: string;
  status: Severity;
  kind: DataKind;
  provenance: Provenance;
}

export interface CivixDataset {
  incidents: Incident[];
  observations: Observation[];
  facilities: Facility[];
  weather: EnvironmentMetric[];
  hydrology: EnvironmentMetric[];
  hazards: EnvironmentMetric[];
  traffic: EnvironmentMetric[];
  fetchedAt: string;
  demo: boolean;
  heatCells?: CivicHeatCell[];
}
