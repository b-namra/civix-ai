import { describe, expect, it } from "vitest";
import {
  demoAlerts,
  demoIncidents,
  demoSituation,
  demoZones,
} from "./data/demo";
import {
  aroundSummary,
  canOfferSaferRoute,
  demoReportLink,
  heatZoneExplanation,
  retryDelay,
  verificationCopy,
} from "./domain";
import { citizenReducer, initialCitizenState } from "./state";

describe("Citizen Civix product behavior", () => {
  it("loads a map-ready public situation with drillable zones", () => {
    expect(demoSituation.zones.length).toBeGreaterThan(0);
    expect(
      demoSituation.incidents.every(
        (item) => item.coordinate.latitude && item.coordinate.longitude,
      ),
    ).toBe(true);
  });
  it("selects a heat zone and exposes its explanation", () => {
    const state = citizenReducer(initialCitizenState, {
      type: "ZONE",
      zone: demoZones[0],
    });
    expect(state.selectedZone?.id).toBe("teku");
    expect(heatZoneExplanation(demoZones[0]!).join(" ")).toMatch(
      /waterlogging|Road accessibility/i,
    );
  });
  it("keeps evidence and public verification language understandable", () => {
    expect(demoIncidents[0]?.evidence.length).toBeGreaterThan(1);
    expect(verificationCopy("VERIFIED")).toBe("Verified by municipality");
    expect(verificationCopy("AI_PROVISIONAL")).toMatch(
      /awaiting municipal review/,
    );
  });
  it("keeps the app useful when location permission is denied", () => {
    const state = citizenReducer(initialCitizenState, {
      type: "LOCATION",
      permission: "denied",
    });
    expect(state.locationPermission).toBe("denied");
    expect(state.tab).toBe("map");
  });
  it("reports duplicate contributions as useful incident strengthening", () => {
    const result = demoReportLink("ROAD_OBSTRUCTION");
    expect(result.linkedIncidentId).toBe("CIV-KTM-2402");
    expect(result.corroborations).toBe(5);
  });
  it("tracks a submitted report in activity", () => {
    const state = citizenReducer(initialCitizenState, {
      type: "REPORT_SUBMITTED",
      activity: {
        id: "new",
        title: "Blocked drain",
        locationName: "Kalimati",
        submittedAt: new Date().toISOString(),
        status: "SUBMITTED",
      },
    });
    expect(state.tab).toBe("activity");
    expect(state.activities[0]?.id).toBe("new");
  });
  it("deep-links an alert to its exact map incident", () => {
    const state = citizenReducer(initialCitizenState, {
      type: "ALERT",
      alert: demoAlerts[0]!,
      incident: demoIncidents[0],
      zone: demoZones[0],
    });
    expect(state.tab).toBe("map");
    expect(state.selectedIncident?.id).toBe(demoAlerts[0]?.incidentId);
  });
  it("only offers a safer route for material road disruption", () => {
    expect(canOfferSaferRoute(demoIncidents[0]!)).toBe(true);
    expect(
      canOfferSaferRoute({ ...demoIncidents[0]!, roadImpact: undefined }),
    ).toBe(false);
  });
  it("stores saved areas without duplicating existing places", () => {
    const area = {
      id: "university",
      label: "University",
      name: "Kirtipur",
      coordinate: { latitude: 27.68, longitude: 85.29 },
      radiusM: 2000,
    };
    const once = citizenReducer(initialCitizenState, {
      type: "SAVE_AREA",
      area,
    });
    const twice = citizenReducer(once, { type: "SAVE_AREA", area });
    expect(twice.savedAreas.filter((item) => item.id === area.id)).toHaveLength(
      1,
    );
  });
  it("summarizes around-me disruption and bounds resilient retry delays", () => {
    const summary = aroundSummary(demoIncidents);
    expect(summary.severe).toBe(1);
    expect(summary.nearest).toBeDefined();
    expect(retryDelay(99)).toBe(30_000);
    const offline = citizenReducer(initialCitizenState, {
      type: "NETWORK",
      offline: true,
    });
    expect(offline.offline).toBe(true);
  });
});
