import type { Incident, Severity } from "@/types";

export type StatusGroup = "ALL" | "NEW" | "VERIFIED" | "ASSIGNED" | "DONE";
export const STATUS_GROUPS: Array<{ id: StatusGroup; label: string }> = [
  { id: "ALL", label: "All" }, { id: "NEW", label: "New" }, { id: "VERIFIED", label: "Verified" }, { id: "ASSIGNED", label: "In hand" }, { id: "DONE", label: "Closed" },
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
    .sort((a, b) => RANK[b.severity] - RANK[a.severity] || b.priorityScore - a.priorityScore || b.updatedAt.localeCompare(a.updatedAt));
}

/** How many incidents each status group holds, so chips can show counts. */
export function groupCounts(incidents: Incident[]): Record<StatusGroup, number> {
  const counts: Record<StatusGroup, number> = { ALL: incidents.length, NEW: 0, VERIFIED: 0, ASSIGNED: 0, DONE: 0 };
  for (const i of incidents) counts[statusGroup(i.status)] += 1;
  return counts;
}
