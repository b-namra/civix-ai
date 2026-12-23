import type { WordKey } from "@/lib/i18n";
import type { Incident, Severity } from "@/types";

export type StatusGroup = "ALL" | "NEW" | "VERIFIED" | "ASSIGNED" | "DONE";
export const STATUS_GROUPS: Array<{ id: StatusGroup; label: WordKey }> = [
  { id: "ALL", label: "groupAll" }, { id: "NEW", label: "groupNew" }, { id: "VERIFIED", label: "groupVerified" }, { id: "ASSIGNED", label: "groupInHand" }, { id: "DONE", label: "groupClosed" },
];
const GROUP_OF: Record<string, StatusGroup> = {
  DETECTED: "NEW", UNVERIFIED: "NEW", REOPENED: "NEW", VERIFIED: "VERIFIED", ACKNOWLEDGED: "VERIFIED", ASSIGNED: "ASSIGNED", IN_PROGRESS: "ASSIGNED", RESOLVED: "DONE", DISMISSED: "DONE",
};
export const statusGroup = (status: string): StatusGroup => GROUP_OF[status] ?? "NEW";

export interface QueueFilter { status: StatusGroup; severity: Severity | "ALL"; category: string; text: string }
export const NO_FILTER: QueueFilter = { status: "ALL", severity: "ALL", category: "ALL", text: "" };
const RANK: Record<Severity, number> = { critical: 5, high: 4, moderate: 3, low: 2, informational: 1 };

/** The incidents that pass every filter, most urgent first (priority, then newest). */
export function applyFilter(incidents: Incident[], filter: QueueFilter): Incident[] {
  const text = filter.text.trim().toLowerCase();
  return incidents
    .filter((i) => (filter.status === "ALL" || statusGroup(i.status) === filter.status)
      && (filter.severity === "ALL" || i.severity === filter.severity)
      && (filter.category === "ALL" || i.category === filter.category)
      && (!text || `${i.title} ${i.locationName} ${i.id} ${i.assignment?.team ?? ""} ${i.assignedAuthority ?? ""}`.toLowerCase().includes(text)))
    .sort((a, b) => RANK[b.severity] - RANK[a.severity] || (b.priorityScore ?? -1) - (a.priorityScore ?? -1) || b.updatedAt.localeCompare(a.updatedAt));
}

/** How many incidents each status group holds, so chips can show counts. */
export function groupCounts(incidents: Incident[]): Record<StatusGroup, number> {
  const counts: Record<StatusGroup, number> = { ALL: incidents.length, NEW: 0, VERIFIED: 0, ASSIGNED: 0, DONE: 0 };
  for (const i of incidents) counts[statusGroup(i.status)] += 1;
  return counts;
}
