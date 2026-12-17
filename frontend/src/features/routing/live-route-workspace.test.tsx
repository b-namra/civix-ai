import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Coordinate } from "@/types/routing";
import { LiveRouteWorkspace } from "./live-route-workspace";

const picks: Coordinate[] = [{ lat: 27.6931, lon: 85.2811 }, { lat: 27.6907, lon: 85.319 }];
vi.mock("./routing-map", () => ({
  RoutingMap: ({ onPick, showRoads, showGrid, liveBlocked, proposedRoute, closures }: { onPick: (p: Coordinate) => void; showRoads: boolean; showGrid: boolean; liveBlocked?: boolean; proposedRoute?: number[][]; closures?: GeoJSON.FeatureCollection }) => (
    <div aria-label="routing map" data-roads={String(showRoads)} data-grid={String(showGrid)} data-blocked={String(!!liveBlocked)} data-proposed={String(!!proposedRoute)} data-closures={String(closures?.features.length ?? 0)}>
      <button onClick={() => onPick(picks[0])}>pick start</button>
      <button onClick={() => onPick(picks[1])}>pick destination</button>
    </div>
  ),
}));

const route = { id: "r1", mode: "FASTEST", vehicle: "MOTORCYCLE", geometry: { type: "LineString", coordinates: [[85.2811, 27.6931], [85.319, 27.6907]] }, distance_m: 5377, duration_seconds: 558, risk_score: null, road_segments: [], warnings: [], origin_snap_distance_m: 9, destination_snap_distance_m: 43, calculation_ms: 21, provenance: {}, data_freshness: { state: "NO_HAZARD_DATA" }, depart_at: "2026-12-17T10:00:00Z", arrive_at: "2026-12-17T10:09:18Z" };
const detour = { ...route, id: "r2", distance_m: 6280, duration_seconds: 618, geometry: { type: "LineString", coordinates: [[85.2811, 27.6931], [85.3, 27.7], [85.319, 27.6907]] } };
const status = { mode: "live", topology_source: "osm", import_version: "osm-test", osm_base: "2026-12-17T16:37:28Z", attribution: "© OpenStreetMap contributors (ODbL)", hazard_data: "none", junctions: 2, stretches: 1, bounds: { west: 85.18, south: 27.57, east: 85.56, north: 27.83 } };
const closure = { id: "u1", kind: "CLOSED", cause: "CONSTRUCTION", status: "ACTIVE", road_names: ["Tripureshwor Marg"], allowed_vehicles: [], slowdown_factor: null, starts_at: "2026-12-17T09:00:00Z", expected_end_at: "2026-12-17T14:00:00Z", updated_at: "2026-12-17T09:00:00Z", geometry: { type: "MultiLineString", coordinates: [[[85.31, 27.69], [85.312, 27.69]]] } };
const tripOk = { trip_id: "r1", revision: 1, state: "OK", route_id: "r1", progress_s: 5, remaining_s: 553, eta: "2026-12-17T10:09:18Z", blockage: null, proposal: null, checked_at: "2026-12-17T10:00:05Z", check_ms: 40, route: null };
const blockage = { road: "Tripureshwor Marg", message: "Tripureshwor Marg is closed for construction.", cause: "CONSTRUCTION", kind: "CLOSED", update_id: "u1", expected_end_at: "2026-12-17T14:00:00Z", segment_id: "st-1", seconds_ahead: 240 };
const tripWarned = { ...tripOk, revision: 2, state: "BLOCKED_AHEAD", blockage, proposal: { id: "p1", kind: "BLOCKED_AHEAD", message: "Tripureshwor Marg ahead is closed. Here is a way around it.", created_at: "2026-12-17T10:01:00Z", blockage, old_eta: "2026-12-17T10:09:18Z", new_eta: "2026-12-17T10:10:18Z", old_remaining_s: 500, new_remaining_s: 560, saving_s: -60, retry_after: null, route: detour } };

/** A stand-in EventSource the test can push events into. */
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

beforeEach(() => { FakeEventSource.last = undefined; vi.stubGlobal("EventSource", FakeEventSource); });
afterEach(() => vi.unstubAllGlobals());

function renderLive(fetchImpl: (url: string, init?: RequestInit) => Response) {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => fetchImpl(String(url), init));
  vi.stubGlobal("fetch", fetchMock);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  render(<QueryClientProvider client={client}><LiveRouteWorkspace /></QueryClientProvider>);
  return fetchMock;
}
const json = (body: unknown, statusCode = 200) => new Response(JSON.stringify(body), { status: statusCode, headers: { "Content-Type": "application/json" } });
const api = (url: string) => {
  if (url.endsWith("/routing/network")) return json(status);
  if (url.endsWith("/road-updates/public")) return json([closure]);
  if (url.endsWith("/routes/r1/accept")) return json({ ...tripOk, revision: 3, route: detour });
  return json(route);
};

async function planTrip() {
  const user = userEvent.setup();
  await user.click(screen.getByRole("radio", { name: /motorbike/i }));
  await user.click(screen.getByRole("button", { name: "pick start" }));
  await user.click(screen.getByRole("button", { name: "pick destination" }));
  return user;
}

it("plans a route from two map clicks and shows official closures but no risk grid", async () => {
  const fetchMock = renderLive(api);
  expect(screen.getByLabelText("routing map")).toHaveAttribute("data-grid", "false");
  await planTrip();
  expect(await screen.findByText("5.4 km")).toBeInTheDocument();
  expect(screen.getByText("9 min")).toBeInTheDocument();
  expect(screen.getByText(/time is an estimate/i)).toBeInTheDocument();
  const planCall = fetchMock.mock.calls.find(([url]) => String(url).endsWith("/routes/plan"));
  expect(JSON.parse(String(planCall?.[1]?.body))).toMatchObject({ origin: picks[0], destination: picks[1], vehicle: "MOTORCYCLE" });
  expect(JSON.parse(String(planCall?.[1]?.body))).not.toHaveProperty("depart_at");
  expect(await screen.findByText("Tripureshwor Marg")).toBeInTheDocument();
  expect(screen.getByText(/construction/i, { selector: "p" })).toBeInTheDocument();
  expect(screen.getByLabelText("routing map")).toHaveAttribute("data-closures", "1");
  expect(screen.queryByText(/officer/i)).not.toBeInTheDocument();
  const urls = fetchMock.mock.calls.map(([url]) => String(url));
  expect(urls.some((url) => url.includes("/routing/context") || url.includes("/risk/"))).toBe(false);
});

it("warns when a road ahead closes, shows old and new times, and switches on accept", async () => {
  const fetchMock = renderLive(api);
  const user = await planTrip();
  await screen.findByText("5.4 km");
  await waitFor(() => expect(FakeEventSource.last?.url).toMatch(/\/routes\/r1\/events$/));
  act(() => FakeEventSource.last?.push("status", tripOk));
  expect(screen.queryByLabelText("Route warning")).not.toBeInTheDocument();

  act(() => FakeEventSource.last?.push("status", tripWarned));
  const warning = await screen.findByLabelText("Route warning");
  expect(warning).toHaveTextContent("A road ahead is closed");
  expect(warning).toHaveTextContent("Tripureshwor Marg");
  expect(warning).toHaveTextContent("1 min later, but your road is closed");
  expect(screen.getByLabelText("routing map")).toHaveAttribute("data-blocked", "true");
  expect(screen.getByLabelText("routing map")).toHaveAttribute("data-proposed", "true");

  await user.click(screen.getByRole("button", { name: "Take new route" }));
  await waitFor(() => expect(screen.queryByLabelText("Route warning")).not.toBeInTheDocument());
  expect(screen.getByText("6.3 km")).toBeInTheDocument();
  expect(screen.getByLabelText("routing map")).toHaveAttribute("data-blocked", "false");
  const accept = fetchMock.mock.calls.find(([url]) => String(url).endsWith("/routes/r1/accept"));
  expect(JSON.parse(String(accept?.[1]?.body))).toEqual({ proposal_id: "p1" });
});

it("falls back to polling when the event stream is closed", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  try {
    const fetchMock = renderLive((url) => (url.endsWith("/routes/r1/live") ? json(tripOk) : api(url)));
    await planTrip();
    await screen.findByText("5.4 km");
    await waitFor(() => expect(FakeEventSource.last).toBeDefined());
    act(() => { const es = FakeEventSource.last!; es.readyState = 2; es.onerror?.(); });
    await waitFor(() => expect(fetchMock.mock.calls.some(([url]) => String(url).endsWith("/routes/r1/live"))).toBe(true));
    expect(await screen.findByText(/every 15 seconds/i)).toBeInTheDocument();
  } finally { vi.useRealTimers(); }
});

it("says when the start is on a closed road and offers a later time when nothing is open", async () => {
  const noRoute = { detail: { code: "NO_SAFE_ROUTE", message: "Every way to the destination is closed.", details: { retry_after: "2026-12-17T14:00:00+00:00" } } };
  renderLive((url) => (url.endsWith("/routes/plan") ? json(noRoute, 422) : api(url)));
  const user = await planTrip();
  const alert = await screen.findByText(/every way to the destination is closed/i);
  expect(alert).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: /plan for 19:45 instead/i }));
  expect(screen.getByLabelText("Departure time (Kathmandu time)")).toHaveValue("2026-12-17T19:45");
});
