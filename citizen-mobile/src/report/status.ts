/** What the citizen sees about a report, derived from what the API says about its incident. */
export interface MyReport {
  observationId: string;
  clientId: string | null;
  category: string | null;
  description: string | null;
  latitude: number | null;
  longitude: number | null;
  observedAt: string | null;
  receivedAt: string | null;
  incident: MyIncident | null;
  roadStatus?: RoadStatus | null;
  /** What the photo check said, once it has run. Null when the report has no photo. */
  photoAi?: PhotoAi | null;
}

export interface PhotoAi {
  status: "assessed" | "pending" | "failed" | "not_assessed";
  /** The strongest findings, best first. */
  detections: { label: string; category: string | null; confidence: number }[];
}

export interface MyIncident {
  id: string;
  status: string;
  resolvedAt: string | null;
  confirmedByReporter: boolean;
  canRespond: boolean;
  respondUntil: string | null;
  resolution: {
    resolutionType: string | null;
    note: string | null;
    afterPhotoRecorded: boolean;
    afterPhotoUrl: string | null;
  } | null;
}

/**
 * What the road-evidence rules concluded about the road a report is on. The API may attach
 * this to a report; when it does not, the app shows nothing rather than guessing.
 */
export interface RoadStatus {
  status: "CLOSED" | "LIKELY_BLOCKED" | "CAUTION" | "OPEN" | "UNKNOWN";
  confidence: number;
  /** Reason codes, e.g. "CITIZEN_BLOCKED", "ANONYMOUS_IGNORED". */
  reasons: string[];
}

export type Stage =
  | "received"
  | "review"
  | "verified"
  | "assigned"
  | "in_progress"
  | "fixed"
  | "confirmed"
  | "reopened"
  | "closed";

/** The steps shown as a progress line, in order. Reopened and closed sit outside it. */
export const PROGRESS: Stage[] = [
  "received",
  "review",
  "verified",
  "assigned",
  "in_progress",
  "fixed",
  "confirmed",
];

export function stageOf(report: MyReport): Stage {
  const incident = report.incident;
  if (!incident) return "received";
  switch (incident.status) {
    case "DETECTED":
    case "UNVERIFIED":
      return "review";
    case "VERIFIED":
    case "ACKNOWLEDGED":
      return "verified";
    case "ASSIGNED":
      return "assigned";
    case "IN_PROGRESS":
      return "in_progress";
    case "RESOLVED":
      return incident.confirmedByReporter ? "confirmed" : "fixed";
    case "REOPENED":
      return "reopened";
    case "DISMISSED":
      return "closed";
    default:
      return "review";
  }
}

/** Index of the current step in PROGRESS; -1 when the report is outside the line. */
export function progressIndex(stage: Stage): number {
  return PROGRESS.indexOf(stage);
}

/** Has the municipality marked it fixed and is the reporter still allowed to answer? */
export function canAnswer(report: MyReport, now: number = Date.now()): boolean {
  const incident = report.incident;
  if (!incident || incident.status !== "RESOLVED" || incident.confirmedByReporter) return false;
  if (!incident.canRespond) return false;
  return !incident.respondUntil || Date.parse(incident.respondUntil) >= now;
}

/** Whole days left to answer (rounded up), or null when no window applies. */
export function daysLeft(report: MyReport, now: number = Date.now()): number | null {
  const until = report.incident?.respondUntil;
  if (!until) return null;
  return Math.max(0, Math.ceil((Date.parse(until) - now) / 86_400_000));
}

/** Key of the plain-words line for a road status (see i18n). */
export function roadStatusKey(
  status: RoadStatus["status"],
): "roadClosed" | "roadLikelyBlocked" | "roadCaution" | "roadOpen" | "roadUnknown" {
  return {
    CLOSED: "roadClosed",
    LIKELY_BLOCKED: "roadLikelyBlocked",
    CAUTION: "roadCaution",
    OPEN: "roadOpen",
    UNKNOWN: "roadUnknown",
  }[status] as ReturnType<typeof roadStatusKey>;
}

/** Was this report left out of the count because nobody was signed in? */
export function wasNotCounted(status: RoadStatus | null | undefined): boolean {
  return Boolean(status?.reasons.includes("ANONYMOUS_IGNORED"));
}
