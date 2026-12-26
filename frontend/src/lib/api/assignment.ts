import type { Incident } from "@/types";

interface EventRow { event_type: string; timestamp: string; metadata?: Record<string, unknown> | null }

/**
 * Who the incident is assigned to now: the team and due time on its latest `incident_assigned`
 * event. The API puts them in the event's metadata; it does not send the assignment notes.
 */
export function assignmentFromEvents(events: EventRow[] | undefined): Incident["assignment"] {
  const latest = [...(events ?? [])].filter((e) => e.event_type === "incident_assigned").sort((a, b) => Date.parse(b.timestamp) - Date.parse(a.timestamp))[0];
  const team = latest?.metadata?.team;
  if (typeof team !== "string" || !team) return undefined;
  const due = latest.metadata?.due_at;
  return { team, dueAt: typeof due === "string" ? due : "", notes: "" };
}
