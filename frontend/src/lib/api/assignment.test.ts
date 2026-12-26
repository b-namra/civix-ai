import { describe, expect, it } from "vitest";
import { assignmentFromEvents } from "./assignment";

describe("assignmentFromEvents", () => {
  it("is empty for an incident nobody has been assigned", () => {
    expect(assignmentFromEvents([{ event_type: "incident_created", timestamp: "2026-12-22T10:00:00Z" }])).toBeUndefined();
    expect(assignmentFromEvents(undefined)).toBeUndefined();
  });

  it("uses the latest assignment, so a reassignment wins", () => {
    const got = assignmentFromEvents([
      { event_type: "incident_assigned", timestamp: "2026-12-22T10:00:00Z", metadata: { team: "Ward crew", due_at: "2030-01-01T00:00:00+00:00" } },
      { event_type: "incident_assigned", timestamp: "2026-12-22T11:00:00Z", metadata: { team: "Roads unit", due_at: "2030-02-01T00:00:00+00:00" } },
      { event_type: "incident_resolved", timestamp: "2026-12-22T12:00:00Z" },
    ]);
    expect(got).toEqual({ team: "Roads unit", dueAt: "2030-02-01T00:00:00+00:00", notes: "" });
  });
});
