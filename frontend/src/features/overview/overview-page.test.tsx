import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { setLang } from "@/lib/i18n";
import { overviewTimeout } from "@/lib/api/overview";

vi.mock("@/lib/api/client", async (original) => ({ ...(await original<typeof import("@/lib/api/client")>()), isDemoData: false }));
vi.mock("next/navigation", () => ({ usePathname: () => "/" }));
vi.mock("./overview-map", () => ({ OverviewMap: ({ focus }: { focus?: { nonce: number } }) => <div data-testid="map" data-focus={focus?.nonce ?? ""} /> }));
const { OverviewPage } = await import("./overview-page");

const zero = { count: 0, km: 0 };
const overview = (over: Record<string, unknown> = {}) => ({
  generated_at: "2026-12-22T07:00:00Z", cache_seconds: 60, filters: { category: null, window: "7d" }, disclaimer: "Aggregates only.",
  sources: { rain: { available: false, last_success_at: null, checked_at: null }, rain_forecast: { available: true, last_success_at: "2026-12-22T06:50:00Z", checked_at: null }, incidents: { latest_change_at: null }, road_verdicts: { latest_at: null }, official_road_updates: { latest_change_at: null }, official_alerts: { latest_published_at: null } },
  heatmap: { cell_m: 350, min_cell_count: 3, cells: [], hidden_cells: 0 },
  roads: { network_available: true, statuses: { CLOSED: { count: 2, km: 1 }, RESTRICTED: zero, LIKELY_BLOCKED: { count: 1, km: 0.3 }, CAUTION: { count: 4, km: 2 }, FLOOD_PRONE: { ...zero, raining_count: 0 } }, layer: null },
  warnings: { scheduled_closures: { within_hours: 72, items: [{ id: "c1", kind: "CLOSED", cause: "CONSTRUCTION", road_names: ["Ring Road"], municipality: "KMC", starts_at: "2026-12-23T03:00:00Z", expected_end_at: "2026-12-23T13:00:00Z", stretches: 1, geometry: { type: "MultiLineString", coordinates: [[[85.3, 27.7], [85.31, 27.71]]] } }] }, official_alerts: [{ id: "a1", title: "x", body: null, severity: 1, category: "OTHER", issued_at: "2026-12-22T06:00:00Z", expires_at: null }], rain_forecast: { available: true, message: null, last_success_at: null, horizon_hours: 24, warnings: [] } },
  areas: [{ municipality: { code: "KMC", name: "Kathmandu Metropolitan City" }, open_incidents: { total: 38, by_category: {} }, roads_not_ok: { total: 7, by_status: {} }, active_warnings: { official_alerts: 1, scheduled_closures: 1, rain_forecast_cells: 0 }, wards_loaded: false, wards: null }],
  ...over,
});
const serve = (handler: (url: string) => Response | Promise<Response>) => vi.stubGlobal("fetch", vi.fn(async (url: string) => handler(String(url))));
const view = () => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><OverviewPage /></QueryClientProvider>);
beforeEach(() => { localStorage.clear(); setLang("en"); });
afterEach(() => vi.unstubAllGlobals());

it("shows the numbers, the upcoming closure, the area, and the source note", async () => {
  serve(() => new Response(JSON.stringify(overview()), { status: 200 }));
  view();
  const now = await screen.findByRole("region", { name: "Kathmandu now" });
  expect(within(now).getByText("Roads closed").previousSibling).toHaveTextContent("2");
  expect(within(now).getByText("Likely blocked").previousSibling).toHaveTextContent("1");
  expect(within(now).getByText("Caution").previousSibling).toHaveTextContent("4");
  expect(within(now).getByText(/Active alerts/).closest("div")).toHaveTextContent("1");
  expect(within(now).getByText(/No heavy rain forecast/)).toBeInTheDocument();
  expect(screen.getByText(/Scheduled closure: Ring Road/)).toBeInTheDocument();
  expect(screen.getByText("Kathmandu Metropolitan City")).toBeInTheDocument();
  expect(screen.getByText(/Based on citizen and official reports/)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /Plan a route/ })).toHaveAttribute("href", "/route");
  expect(screen.getByRole("link", { name: /Report a problem/ })).toHaveAttribute("href", "/route?report=1");
});

it("asks the API for the chosen category and window", async () => {
  const urls: string[] = [];
  serve((url) => { urls.push(url); return new Response(JSON.stringify(overview()), { status: 200 }); });
  const user = userEvent.setup();
  view();
  await screen.findByRole("region", { name: "Kathmandu now" });
  await user.click(within(screen.getByRole("group", { name: "Category" })).getByRole("button", { name: "Garbage" }));
  await user.click(within(screen.getByRole("group", { name: "Time window" })).getByRole("button", { name: "24 h" }));
  await vi.waitFor(() => expect(urls.some((u) => u.includes("category=GARBAGE") && u.includes("window=24h"))).toBe(true));
});

it("tapping an upcoming closure moves the map", async () => {
  serve(() => new Response(JSON.stringify(overview()), { status: 200 }));
  const user = userEvent.setup();
  view();
  await user.click(await screen.findByRole("button", { name: /Scheduled closure: Ring Road/ }));
  expect(screen.getByTestId("map")).toHaveAttribute("data-focus", "1");
});

it("says the forecast is down instead of pretending it is dry", async () => {
  const o = overview(); (o.warnings.rain_forecast as { available: boolean }).available = false;
  serve(() => new Response(JSON.stringify(o), { status: 200 }));
  view();
  expect(await screen.findByText("The rain forecast is unavailable right now.")).toBeInTheDocument();
});

it("says so when nothing is reported", async () => {
  const o = overview({ areas: [] });
  o.roads.statuses = { CLOSED: zero, RESTRICTED: zero, LIKELY_BLOCKED: zero, CAUTION: zero, FLOOD_PRONE: { ...zero, raining_count: 0 } } as never;
  o.warnings.scheduled_closures.items = []; o.warnings.official_alerts = [];
  serve(() => new Response(JSON.stringify(o), { status: 200 }));
  view();
  expect(await screen.findByText("No problems reported right now")).toBeInTheDocument();
  expect(screen.getByText(/No closures are scheduled/)).toBeInTheDocument();
});

it("shows a loading state, then 'unavailable' with a retry when the API fails", async () => {
  serve(() => new Response("{}", { status: 503 }));
  const user = userEvent.setup();
  view();
  expect(screen.getByRole("status", { name: /Loading the city overview/ })).toBeInTheDocument();
  expect(await screen.findByRole("alert", {}, { timeout: 5000 })).toHaveTextContent("The city overview is unavailable right now");
  await user.click(screen.getByRole("button", { name: "Try again" }));
});

it("stops waiting for a request that never answers, and offers a retry", async () => {
  const seen: AbortSignal[] = [];
  let hang = true;
  vi.stubGlobal("fetch", (_url: unknown, init?: RequestInit) => {
    if (!hang) return Promise.resolve(new Response(JSON.stringify(overview()), { status: 200 }));
    seen.push(init!.signal!);
    return new Promise((_, reject) => init!.signal!.addEventListener("abort", () => reject(init!.signal!.reason)));
  });
  overviewTimeout.ms = 150;
  try {
    const user = userEvent.setup();
    view();
    expect(screen.getByRole("status", { name: /Loading the city overview/ })).toBeInTheDocument();
    const alert = await screen.findByRole("alert", {}, { timeout: 3000 });
    expect(alert).toHaveTextContent("The city overview is unavailable right now");
    expect(alert).toHaveTextContent(/taking too long/);
    expect(seen).toHaveLength(1); // a timeout is not retried behind the user's back
    hang = false;
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Kathmandu now")).toBeInTheDocument();
  } finally { overviewTimeout.ms = 30_000; }
});

it("while the road map loads, says so, shows no road numbers, and fills in by itself", async () => {
  let loading = true;
  serve(() => new Response(JSON.stringify(loading
    ? overview({ roads: { network_available: false, loading: true, statuses: { CLOSED: zero, RESTRICTED: zero, LIKELY_BLOCKED: zero, CAUTION: zero, FLOOD_PRONE: zero }, layer: null } })
    : overview()), { status: 200 }));
  overviewTimeout.loadingPollMs = 80;
  try {
    view();
    expect(await screen.findByText(/Road status is loading/)).toBeInTheDocument();
    const now = screen.getByRole("region", { name: "Kathmandu now" });
    expect(within(now).getAllByText("—")).toHaveLength(3); // never "0 roads closed"
    expect(screen.queryByText("No problems reported right now")).not.toBeInTheDocument();
    expect(screen.getByText(/Ring Road/)).toBeInTheDocument(); // closures from the database still show
    loading = false;
    expect(await screen.findByText("2", {}, { timeout: 3000 })).toBeInTheDocument();
    expect(screen.queryByText(/Road status is loading/)).not.toBeInTheDocument();
  } finally { overviewTimeout.loadingPollMs = 3_000; }
});

it("switches to Nepali", async () => {
  serve(() => new Response(JSON.stringify(overview()), { status: 200 }));
  const user = userEvent.setup();
  view();
  await screen.findByRole("region", { name: "Kathmandu now" });
  await user.click(screen.getAllByRole("button", { name: "नेपाली" })[0]);
  expect(await screen.findByRole("region", { name: "काठमाडौं अहिले" })).toBeInTheDocument();
  expect(screen.getByText("नागरिक र आधिकारिक रिपोर्टमा आधारित", { exact: false })).toBeInTheDocument();
});
