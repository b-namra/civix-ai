import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import type { Coordinate } from "@/types/routing";
import { LiveRouteWorkspace } from "./live-route-workspace";

const picks: Coordinate[] = [{ lat: 27.6931, lon: 85.2811 }, { lat: 27.6907, lon: 85.319 }];
vi.mock("./routing-map", () => ({
  RoutingMap: ({ onPick, showRoads, showGrid }: { onPick: (p: Coordinate) => void; showRoads: boolean; showGrid: boolean }) => (
    <div aria-label="routing map" data-roads={String(showRoads)} data-grid={String(showGrid)}>
      <button onClick={() => onPick(picks[0])}>pick start</button>
      <button onClick={() => onPick(picks[1])}>pick destination</button>
    </div>
  ),
}));

const route = { id: "r1", mode: "FASTEST", vehicle: "MOTORCYCLE", geometry: { type: "LineString", coordinates: [[85.2811, 27.6931], [85.319, 27.6907]] }, distance_m: 5377, duration_seconds: 558, risk_score: null, road_segments: [], warnings: [], origin_snap_distance_m: 9, destination_snap_distance_m: 43, calculation_ms: 21, provenance: {}, data_freshness: { state: "NO_HAZARD_DATA" } };
const status = { mode: "live", topology_source: "osm", import_version: "osm-test", osm_base: "2026-12-17T16:37:28Z", attribution: "© OpenStreetMap contributors (ODbL)", hazard_data: "none", junctions: 2, stretches: 1, bounds: { west: 85.18, south: 27.57, east: 85.56, north: 27.83 } };

afterEach(() => vi.unstubAllGlobals());

function renderLive(fetchImpl: (url: string, init?: RequestInit) => Response) {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => fetchImpl(String(url), init));
  vi.stubGlobal("fetch", fetchMock);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  render(<QueryClientProvider client={client}><LiveRouteWorkspace /></QueryClientProvider>);
  return fetchMock;
}
const json = (body: unknown, statusCode = 200) => new Response(JSON.stringify(body), { status: statusCode, headers: { "Content-Type": "application/json" } });

it("plans a route from two map clicks with the chosen vehicle and loads no road network or risk grid", async () => {
  const user = userEvent.setup();
  const fetchMock = renderLive((url) => (url.endsWith("/routing/network") ? json(status) : json(route)));
  expect(screen.getByText("No hazard data yet")).toBeInTheDocument();
  expect(screen.getByLabelText("routing map")).toHaveAttribute("data-roads", "false");
  expect(screen.getByLabelText("routing map")).toHaveAttribute("data-grid", "false");
  await user.click(screen.getByRole("radio", { name: /motorbike/i }));
  await user.click(screen.getByRole("button", { name: "pick start" }));
  await user.click(screen.getByRole("button", { name: "pick destination" }));
  expect(await screen.findByText("5.4 km")).toBeInTheDocument();
  expect(screen.getByText("9 min")).toBeInTheDocument();
  expect(screen.getByText(/time is an estimate/i)).toBeInTheDocument();
  const planCall = fetchMock.mock.calls.find(([url]) => String(url).endsWith("/routes/plan"));
  expect(JSON.parse(String(planCall?.[1]?.body))).toMatchObject({ origin: picks[0], destination: picks[1], vehicle: "MOTORCYCLE" });
  const urls = fetchMock.mock.calls.map(([url]) => String(url));
  expect(urls.some((url) => url.includes("/routing/context") || url.includes("/risk/"))).toBe(false);
  expect(screen.getAllByText(/OpenStreetMap contributors/).length).toBeGreaterThan(0);
});

it("shows the server's message when no map has been imported", async () => {
  const user = userEvent.setup();
  const missing = { detail: { code: "ROAD_NETWORK_NOT_IMPORTED", message: "No road map has been imported yet." } };
  renderLive(() => json(missing, 503));
  await user.click(screen.getByRole("button", { name: "pick start" }));
  await user.click(screen.getByRole("button", { name: "pick destination" }));
  await waitFor(() => expect(screen.getAllByRole("alert").some((el) => /no road map has been imported/i.test(el.textContent ?? ""))).toBe(true));
});
