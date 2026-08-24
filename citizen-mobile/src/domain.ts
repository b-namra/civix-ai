import type {
  CitizenIncident,
  HeatZone,
  Severity,
  VerificationState,
} from "./types";

export function severityFromScore(score: number): Severity {
  if (score >= 0.8) return "severe";
  if (score >= 0.6) return "significant";
  if (score >= 0.35) return "elevated";
  return "normal";
}
export function verificationCopy(state: VerificationState): string {
  return {
    VERIFIED: "Verified by municipality",
    COMMUNITY_REPORTED: "Community reports exist; not officially verified",
    AI_PROVISIONAL: "Civix inference awaiting municipal review",
    FORECAST: "Forecast condition; not an observation",
  }[state];
}
export function canOfferSaferRoute(incident: CitizenIncident): boolean {
  return Boolean(
    incident.roadImpact &&
    ["DISRUPTED", "CLOSED"].includes(incident.roadImpact.state),
  );
}
export function heatZoneExplanation(zone: HeatZone): string[] {
  return zone.components
    .filter((item) => item.value > 0.2)
    .sort((a, b) => b.value - a.value)
    .map((item) => `${item.label}: ${item.explanation}`);
}
export function aroundSummary(incidents: CitizenIncident[]): {
  severe: number;
  moderate: number;
  nearest?: CitizenIncident;
} {
  return {
    severe: incidents.filter((item) => item.severity === "severe").length,
    moderate: incidents.filter(
      (item) => item.severity === "significant" || item.severity === "elevated",
    ).length,
    nearest: incidents[0],
  };
}
export function retryDelay(attempt: number): number {
  return Math.min(30_000, 1000 * 2 ** Math.max(0, attempt));
}
export function demoReportLink(category: string): {
  linkedIncidentId?: string;
  corroborations?: number;
} {
  return category === "ROAD_OBSTRUCTION"
    ? { linkedIncidentId: "CIV-KTM-2402", corroborations: 5 }
    : {};
}
