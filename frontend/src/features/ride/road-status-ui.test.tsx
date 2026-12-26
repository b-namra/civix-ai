import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { PublicRoadUpdate } from "@/types/road-updates";
import { RoadLegend, RoadStatusCard } from "./road-status-ui";

const wrap = (ui: React.ReactElement) => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);
afterEach(() => vi.unstubAllGlobals());

const closure: PublicRoadUpdate = { id: "u1", kind: "CLOSED", cause: "CONSTRUCTION", status: "ACTIVE", road_names: ["Ring Road"], allowed_vehicles: [], slowdown_factor: null, starts_at: "2026-12-20T00:00:00Z", expected_end_at: "2026-12-30T10:00:00Z", updated_at: "2026-12-20T00:00:00Z", geometry: { type: "MultiLineString", coordinates: [] } };

it("the legend names the four road statuses and says when nothing is shown", () => {
  render(<RoadLegend dark={false} count={0} />);
  for (const word of ["Closed", "Likely blocked", "Caution", "Flood-prone"]) expect(screen.getByText(word)).toBeInTheDocument();
  expect(screen.getByText("No closures or restrictions right now.")).toBeInTheDocument();
});

it("the legend tells people to tap a road when there is something to see", () => {
  render(<RoadLegend dark={false} count={3} />);
  expect(screen.getByText("Tap a coloured road for details.")).toBeInTheDocument();
});

it("an official closure shows its status, why, who set it and when it ends", () => {
  wrap(<RoadStatusCard pick={{ kind: "update", update: closure }} dark={false} onClose={() => undefined} />);
  expect(screen.getByRole("heading", { name: "Ring Road" })).toBeInTheDocument();
  expect(screen.getByText("Closed", { selector: "p" })).toBeInTheDocument();
  expect(screen.getByText(/Official, set by the municipality/)).toBeInTheDocument();
  expect(screen.getByText(/construction/i)).toBeInTheDocument();
});

it("a tapped route segment shows the status, confidence and reasons the API gives", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ road_stretch_id: "st-1", status: "LIKELY_BLOCKED", confidence: 0.62, reasons: [{ code: "CITIZENS", text: "3 people say the road is blocked.", source: "CITIZEN" }], computed_at: "2026-12-22T00:00:00Z" }), { status: 200 })));
  wrap(<RoadStatusCard pick={{ kind: "segment", segment: { id: "st-1:f", physical_segment_id: "st-1", name: "Kalanki Road", length_m: 300 } }} dark={false} onClose={() => undefined} />);
  expect(await screen.findByText("Likely blocked", { selector: "p" })).toBeInTheDocument();
  expect(screen.getByText("62%")).toBeInTheDocument();
  expect(screen.getByText("3 people say the road is blocked.")).toBeInTheDocument();
});

it("a road with no evidence is not called open", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ road_stretch_id: "st-2", status: "UNKNOWN", confidence: 0, reasons: [{ code: "NO_EVIDENCE", text: "No usable recent evidence.", source: "RISK_TABLE" }], computed_at: "x" }), { status: 200 })));
  wrap(<RoadStatusCard pick={{ kind: "segment", segment: { id: "st-2", physical_segment_id: "st-2", name: "Quiet Lane", length_m: 100 } }} dark={false} onClose={() => undefined} />);
  expect(await screen.findByText("No recent reports", { selector: "p" })).toBeInTheDocument();
  expect(screen.queryByText("Open", { selector: "p" })).not.toBeInTheDocument();
});

it("says so when the road's status can't be loaded", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 500 })));
  wrap(<RoadStatusCard pick={{ kind: "segment", segment: { id: "st-3", physical_segment_id: "st-3", name: "Lane", length_m: 100 } }} dark={false} onClose={() => undefined} />);
  expect(await screen.findByRole("alert")).toHaveTextContent(/can't be loaded/);
});
