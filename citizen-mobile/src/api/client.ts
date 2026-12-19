import AsyncStorage from "@react-native-async-storage/async-storage";
import { demoSituation } from "../data/demo";
import { severityFromScore } from "../domain";
import type {
  CitizenIncident,
  HeatZone,
  PublicAlert,
  PublicSituation,
} from "../types";

const API_URL =
  process.env.EXPO_PUBLIC_CIVIX_API_URL ?? "http://localhost:8000/api/v1";
const DATA_MODE = process.env.EXPO_PUBLIC_CIVIX_DATA_MODE ?? "demo";
const CACHE_KEY = "civix.public-situation.v1";

interface PublicIncidentRow {
  id: string;
  category: string;
  subtype?: string;
  latitude: number | null;
  longitude: number | null;
  severity: number | null;
  confidence: number | null;
  first_seen_at: string | null;
  last_seen_at: string | null;
  public_state: string;
  status: string;
  observation_count: number;
  public_media: string[];
}
interface PublicHeatRow {
  id: string;
  name: string;
  latitude: number;
  longitude: number;
  score: number;
  level: string;
  rainfall: number | null;
  observed: boolean;
  incident_ids: string[];
  components: { label: string; value: number; explanation: string }[];
  computed_at: string;
}
interface PublicAlertRow {
  id: string;
  title: string;
  body: string;
  severity: number;
  area: string;
  issued_at: string;
  incident_id: string;
  zone_id: string;
}

async function fetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: {
      Accept: "application/json",
      ...(init?.body ? { "Content-Type": "application/json" } : {}),
      ...init?.headers,
    },
  });
  if (!response.ok)
    throw new Error(`Civix public API returned ${response.status}`);
  return response.json() as Promise<T>;
}

function incidentFromApi(row: PublicIncidentRow): CitizenIncident {
  const verification =
    row.public_state === "VERIFIED_PUBLIC" ||
    row.public_state === "PUBLIC_ALERT" ||
    row.public_state === "RESOLVED_PUBLIC"
      ? "VERIFIED"
      : row.public_state === "AI_PROVISIONAL"
        ? "AI_PROVISIONAL"
        : "COMMUNITY_REPORTED";
  return {
    id: row.id,
    category: row.category,
    title: (row.subtype ?? row.category)
      .replaceAll("_", " ")
      .toLowerCase()
      .replace(/^./, (value) => value.toUpperCase()),
    severity: severityFromScore(row.severity ?? 0),
    verification,
    locationName: "Approximate public location",
    coordinate: {
      latitude: row.latitude ?? 27.7,
      longitude: row.longitude ?? 85.325,
    },
    firstSeen: row.first_seen_at ?? new Date().toISOString(),
    lastConfirmed: row.last_seen_at ?? new Date().toISOString(),
    observationCount: row.observation_count,
    municipalityStatus: row.status.replaceAll("_", " "),
    publicState: row.public_state,
    resolutionState:
      row.public_state === "RESOLVED_PUBLIC"
        ? "Pending community confirmation"
        : undefined,
    evidence: row.public_media.map((_, index) => ({
      id: `${row.id}-media-${index}`,
      kind: "photo",
      source: "Privacy-redacted public evidence",
      timestamp: row.last_seen_at ?? new Date().toISOString(),
      verification,
      approximateLocation: "Approximate public location",
      corroborations: row.observation_count,
    })),
  };
}

function zoneFromApi(row: PublicHeatRow): HeatZone {
  return {
    id: row.id,
    name: row.name,
    coordinate: { latitude: row.latitude, longitude: row.longitude },
    score: row.score,
    level: severityFromScore(row.score),
    rainfall: row.rainfall ?? 0,
    observed: row.observed,
    incidentIds: row.incident_ids,
    components: row.components,
    updatedAt: row.computed_at,
  };
}

export async function loadPublicSituation(
  latitude = 27.7,
  longitude = 85.325,
): Promise<PublicSituation> {
  if (DATA_MODE === "demo") return demoSituation;
  try {
    const [incidentRows, heatRows, alertRows] = await Promise.all([
      fetchJson<PublicIncidentRow[]>(
        `/public/nearby?latitude=${latitude}&longitude=${longitude}&radius_m=12000`,
      ),
      fetchJson<PublicHeatRow[]>(
        `/public/map/heatmap?latitude=${latitude}&longitude=${longitude}&radius_m=12000`,
      ),
      fetchJson<PublicAlertRow[]>(
        `/public/alerts?latitude=${latitude}&longitude=${longitude}&radius_m=12000`,
      ),
    ]);
    const situation: PublicSituation = {
      incidents: incidentRows.map(incidentFromApi),
      zones: heatRows.map(zoneFromApi),
      alerts: alertRows.map((row): PublicAlert => ({
        id: row.id,
        title: row.title,
        body: row.body,
        severity: severityFromScore(row.severity),
        area: row.area,
        issuedAt: row.issued_at,
        incidentId: row.incident_id,
        zoneId: row.zone_id,
        read: false,
      })),
      fetchedAt: new Date().toISOString(),
      cached: false,
      demo: false,
    };
    await AsyncStorage.setItem(CACHE_KEY, JSON.stringify(situation));
    return situation;
  } catch (error) {
    const cached = await AsyncStorage.getItem(CACHE_KEY);
    if (cached)
      return { ...(JSON.parse(cached) as PublicSituation), cached: true };
    throw error;
  }
}
