import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { MapRoute, RideMapProps } from "./ride-map";
import { RideApp } from "./ride-app";

// The real map needs WebGL; this stand-in shows what would be drawn.
vi.mock("./ride-map", () => ({
  RideMap: (p: RideMapProps) => <div aria-label="map" data-routes={p.routes.map((r: MapRoute) => `${r.id}${r.selected ? "*" : ""}${r.blocked ? "!" : ""}`).join(",")} data-proposed={String(!!p.proposed)} data-camera={p.camera} data-closures={String(p.closures.length)} />,
}));

const places = {
  thap: [{ id: "p-thap", name: "Thapathali", secondary_name: "थापाथली", kind: "junction", label: "Junction", lat: 27.6907, lon: 85.319, distance_m: null }],
  kal: [{ id: "p-kal", name: "Kalanki", secondary_name: null, kind: "junction", label: "Junction", lat: 27.6931, lon: 85.2811, distance_m: null }],
};
const seg = (id: string, name: string, length_m: number) => ({ id, physical_segment_id: id, name, highway_class: "primary", length_m, access: "yes", partial: false });
const route = (id: string, vehicle: string, mode: string, duration: number) => ({
  id, mode, vehicle, geometry: { type: "LineString", coordinates: [[85.2811, 27.6931], [85.3, 27.6931], [85.3, 27.6907], [85.319, 27.6907]] },
  distance_m: 4300, duration_seconds: duration, risk_score: null, road_segments: [seg(`${id}-1`, "Kalanki Road", 1870), seg(`${id}-2`, "Tripureshwor Marg", 2140)],
  warnings: [], origin_snap_distance_m: 5, destination_snap_distance_m: 5, calculation_ms: 20, provenance: {}, data_freshness: { state: "NO_HAZARD_DATA" },
  depart_at: "2026-12-18T10:00:00Z", arrive_at: new Date(Date.parse("2026-12-18T10:00:00Z") + duration * 1000).toISOString(), explanation: [],
});
const detour = { ...route("detour", "MOTORCYCLE", "FASTEST", 618), geometry: { type: "LineString", coordinates: [[85.2811, 27.6931], [85.3, 27.7], [85.319, 27.6907]] } };
const closure = { id: "u1", kind: "CLOSED", cause: "CONSTRUCTION", status: "ACTIVE", road_names: ["Tripureshwor Marg"], allowed_vehicles: [], slowdown_factor: null, starts_at: "2026-12-18T09:00:00Z", expected_end_at: "2026-12-18T14:00:00Z", updated_at: "2026-12-18T09:00:00Z", geometry: { type: "MultiLineString", coordinates: [[[85.31, 27.6907], [85.312, 27.6907]]] } };
const tripOk = { trip_id: "MOTORCYCLE-FASTEST", revision: 1, state: "OK", route_id: "MOTORCYCLE-FASTEST", progress_s: 60, remaining_s: 498, eta: "2026-12-18T10:09:18Z", blockage: null, proposal: null, checked_at: "2026-12-18T10:01:00Z", check_ms: 30, route: null };
const blockage = { road: "Tripureshwor Marg", message: "Tripureshwor Marg is closed for construction.", cause: "CONSTRUCTION", kind: "CLOSED", update_id: "u1", expected_end_at: "2026-12-18T14:00:00Z", segment_id: "s2", seconds_ahead: 240 };
const tripWarned = { ...tripOk, revision: 2, state: "BLOCKED_AHEAD", blockage, proposal: { id: "p1", kind: "BLOCKED_AHEAD", message: "Tripureshwor Marg ahead is closed. Here is a way around it.", created_at: "2026-12-18T10:01:00Z", blockage, old_eta: "2026-12-18T10:09:18Z", new_eta: "2026-12-18T10:10:18Z", old_remaining_s: 498, new_remaining_s: 558, saving_s: -60, retry_after: null, route: detour } };

class FakeEventSource {
  static last: FakeEventSource | undefined;
  static CLOSED = 2;
  readyState = 1;
  onerror: (() => void) | null = null;
  listeners: Record<string, Array<(e: MessageEvent<string>) => void>> = {};
  constructor(readonly url: string) { FakeEventSource.last = this; }
  addEventListener(name: string, fn: (e: MessageEvent<string>) => void) { (this.listeners[name] ??= []).push(fn); }
  push(name: string, data: unknown) { for (const fn of this.listeners[name] ?? []) fn(new MessageEvent(name, { data: JSON.stringify(data) })); }
  close() { this.readyState = 2; }
}

const json = (body: unknown) => new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } });
let calls: Array<{ url: string; body?: string }> = [];
beforeEach(() => {
  calls = [];
  window.localStorage.clear();
  vi.stubGlobal("EventSource", FakeEventSource);
  vi.stubGlobal("fetch", vi.fn(async (input: string, init?: RequestInit) => {
    const url = String(input);
    calls.push({ url, body: init?.body as string | undefined });
    if (url.includes("/places/search")) return json(url.includes("q=thap") ? places.thap : url.includes("q=kal") ? places.kal : []);
    if (url.endsWith("/road-updates/public")) return json([closure]);
    if (url.endsWith("/routes/plan")) {
      const body = JSON.parse(String(init?.body)) as { vehicle: string; mode: string };
      return json(route(`${body.vehicle}-${body.mode}`, body.vehicle, body.mode, body.vehicle === "FOOT" ? 3200 : body.vehicle === "CAR" ? 700 : 558));
    }
    if (url.endsWith("/accept")) return json({ ...tripOk, revision: 3, route: detour });
    if (url.endsWith("/keep")) return json({ ...tripWarned, revision: 3, proposal: null });
    return json({});
  }));
});
afterEach(() => vi.unstubAllGlobals());

async function startTrip() {
  const user = userEvent.setup();
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><RideApp /></QueryClientProvider>);
  await waitFor(() => expect(screen.getByLabelText("map")).toHaveAttribute("data-closures", "1"));
  await user.click(screen.getByRole("button", { name: "Where to?" }));
  await user.type(screen.getByPlaceholderText("Where to?"), "thap");
  await user.click(await screen.findByRole("button", { name: /Thapathali/ }));
  // No GPS in the test, so it asks for the start next.
  await user.type(screen.getByPlaceholderText("Choose start"), "kal");
  await user.click(await screen.findByRole("button", { name: /Kalanki/ }));
  await waitFor(() => expect(screen.getByRole("radio", { name: /Motorbike/ })).toHaveTextContent("9 min"));
  expect(screen.getByLabelText("map")).toHaveAttribute("data-camera", "overview");
  await user.click(screen.getByRole("button", { name: "Choose motorbike route" }));
  expect(screen.getByLabelText("Closures on the way")).toHaveTextContent("Tripureshwor Marg: closed, construction");
  await user.click(screen.getByRole("button", { name: "Start" }));
  await waitFor(() => expect(FakeEventSource.last?.url).toContain("/routes/MOTORCYCLE-FASTEST/events"));
  act(() => FakeEventSource.last!.push("status", tripOk));
  return user;
}

it("plans a trip from search, then shows turn-by-turn directions", async () => {
  await startTrip();
  expect(screen.getByLabelText("map")).toHaveAttribute("data-camera", "follow");
  expect(screen.getByLabelText("Next turn")).toHaveTextContent(/turn right onto Tripureshwor Marg/i);
  expect(screen.getByLabelText("Trip summary")).toHaveTextContent("arrive 15:54");
  expect(screen.getByText(/No GPS, so your position is estimated/)).toBeInTheDocument();
  expect(JSON.parse(window.localStorage.getItem("civix.recent-places.v1")!).map((s: { name: string }) => s.name)).toEqual(["Thapathali", "Kalanki"]);
});

it("shows the reroute banner with old and new arrival, and accepts the new route", async () => {
  const user = await startTrip();
  act(() => FakeEventSource.last!.push("status", tripWarned));
  const banner = await screen.findByRole("alert", { name: "Route warning" });
  expect(banner).toHaveTextContent("A road ahead is closed");
  expect(screen.getByLabelText("Arrival time")).toHaveTextContent("Arrive 15:54 → 15:55 (1 min later, but your road is closed)");
  expect(screen.getByLabelText("map")).toHaveAttribute("data-proposed", "true");
  expect(screen.getByLabelText("map")).toHaveAttribute("data-routes", "MOTORCYCLE-FASTEST*!");
  await user.click(screen.getByRole("button", { name: "Accept new route" }));
  await waitFor(() => expect(screen.getByLabelText("map")).toHaveAttribute("data-routes", "detour*"));
  expect(calls.some((c) => c.url.endsWith("/routes/MOTORCYCLE-FASTEST/accept") && c.body === JSON.stringify({ proposal_id: "p1" }))).toBe(true);
  expect(screen.queryByRole("alert", { name: "Route warning" })).not.toBeInTheDocument();
});

it("keeps the current route when asked", async () => {
  const user = await startTrip();
  act(() => FakeEventSource.last!.push("status", tripWarned));
  await user.click(await screen.findByRole("button", { name: "Keep my route anyway" }));
  await waitFor(() => expect(screen.queryByRole("alert", { name: "Route warning" })).not.toBeInTheDocument());
  expect(calls.some((c) => c.url.endsWith("/routes/MOTORCYCLE-FASTEST/keep"))).toBe(true);
  expect(screen.getByLabelText("map")).toHaveAttribute("data-routes", "MOTORCYCLE-FASTEST*!");
});
