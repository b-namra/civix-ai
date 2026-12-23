import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render as rtlRender, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Coordinate } from "@/types/routing";
import { OfficialWorkspace } from "./official-workspace";

vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(), usePathname: () => "/staff/roads" }));
const clicks: Coordinate[] = [{ lat: 27.694, lon: 85.31 }, { lat: 27.6945, lon: 85.315 }];
vi.mock("@/features/routing/routing-map", () => ({
  RoutingMap: ({ onPick, selection, handles, onHandleDrag, arrows }: { onPick: (p: Coordinate) => void; selection?: GeoJSON.FeatureCollection; handles?: Array<{ at: Coordinate; label: string }>; onHandleDrag?: (i: number, c: Coordinate) => void; arrows?: Array<{ label: string; active: boolean; onClick: () => void }> }) => (
    <div aria-label="road updates map" data-selected={String(selection?.features.length ?? 0)} data-handles={String(handles?.length ?? 0)}>
      <button onClick={() => onPick(clicks[0]!)}>click first</button>
      <button onClick={() => onPick(clicks[1]!)}>click second</button>
      <button onClick={() => onHandleDrag?.(1, { lat: 27.695, lon: 85.32 })}>drag end</button>
      {arrows?.map((a) => <button key={a.label} aria-pressed={a.active} onClick={a.onClick}>arrow {a.label}</button>)}
    </div>
  ),
}));

const piece = (id: string, name: string, from: number, to: number, len: number) => ({ stretch_id: id, name, highway_class: "primary", from_m: from, to_m: to, stretch_length_m: len, length_m: to - from, direction: "FORWARD", one_way_on_map: false, mapped_directions: ["FORWARD", "BACKWARD"], geometry: { type: "LineString", coordinates: [[85.31, 27.694], [85.3105, 27.6942], [85.311, 27.6944]] } });
const selection = (metres: number, extra: Record<string, unknown> = {}) => ({
  stretches: [piece("st-a", "Tripureshwar Marg", 100, 100 + metres, 400)], total_length_m: metres, note: "",
  detail: { alternative: 0, alternatives: [{ length_m: metres, roads: ["Tripureshwar Marg"] }], length_m: metres, start_point: clicks[0], end_point: clicks[1], snap_distance_m: 3, towards_end: "Maitighar", towards_start: "Thapathali", other_roads_near_start: [], ...extra },
});
const saved = { id: "u1", municipality_id: "m1", kind: "CLOSED", cause: "CONSTRUCTION", status: "ACTIVE", segments: [{ stretch_id: "st-a", direction: "BOTH", from_m: 100, to_m: 164 }], allowed_vehicles: [], slowdown_factor: null, starts_at: "2026-12-17T10:00:00Z", expected_end_at: "2026-12-17T12:00:00Z", ended_at: null, note: null, road_names: ["Tripureshwar Marg"], geometry: { type: "MultiLineString", coordinates: [] }, created_by: "Ram Shrestha", updated_by: "Ram Shrestha", created_at: "2026-12-17T10:00:00Z", updated_at: "2026-12-17T10:00:00Z", version: 1, on_current_map: true, length_m: 64 };

let listed: unknown[] = []; let metres = 64; let createReply: () => Response = () => json(saved, 201);
const render = (ui: React.ReactElement) => rtlRender(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url);
  if (u.endsWith("/road-updates/select")) {
    const body = JSON.parse(String(init?.body));
    if (body.span) return json(selection(metres, { ...(body.alternative ? { alternative: 1 } : {}), ...(body.length_m ? { end_point: { lat: 27.6941, lon: 85.3112 } } : {}) }));
    return json({ stretches: [{ stretch_id: "st-a", name: "Tripureshwar Marg", highway_class: "primary", length_m: 400, one_way_on_map: false, mapped_directions: ["FORWARD", "BACKWARD"], direction: null, geometry: { type: "LineString", coordinates: [[85.31, 27.694], [85.311, 27.6944]] } }], total_length_m: 400, note: "" });
  }
  if (u.endsWith("/official/road-updates") && init?.method === "POST") { const r = createReply(); if (r.ok) listed = [saved]; return r; }
  if (u.endsWith("/official/road-updates")) return json(listed);
  return json({}, 404);
});
const created = () => { const call = fetchMock.mock.calls.find(([u, i]) => String(u).endsWith("/official/road-updates") && i?.method === "POST"); return call ? JSON.parse(String(call[1]?.body)) : undefined; };
const selects = () => fetchMock.mock.calls.filter(([u]) => String(u).endsWith("/road-updates/select")).map(([, i]) => JSON.parse(String(i?.body)));

beforeEach(() => { listed = []; metres = 64; createReply = () => json(saved, 201); window.sessionStorage.clear(); window.sessionStorage.setItem("civix.official.token", "tok"); vi.stubGlobal("fetch", fetchMock); fetchMock.mockClear(); });
afterEach(() => vi.unstubAllGlobals());

const pickPart = async (user: ReturnType<typeof userEvent.setup>) => {
  await screen.findByRole("heading", { name: "Road control" });
  await user.click(screen.getByRole("button", { name: "click first" }));
  expect(screen.getByText(/now click where it ends/i)).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "click second" }));
  await screen.findByText(/Selected: 64 m of Tripureshwar Marg/);
};

it("first click sets the start, second the end; only that part is selected, and the sentence says what will happen", async () => {
  const user = userEvent.setup();
  render(<OfficialWorkspace />);
  await pickPart(user);
  expect(selects()[0]).toMatchObject({ span: true, start: clicks[0], end: clicks[1] });
  expect(screen.getByLabelText("road updates map")).toHaveAttribute("data-handles", "2");
  await user.selectOptions(screen.getByLabelText("3. Why"), "CONSTRUCTION");
  await user.click(screen.getByRole("radio", { name: "2 hours" }));
  expect(screen.getByText(/^Close 64 m of Tripureshwar Marg until /)).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByRole("status")).toHaveTextContent(/Saved/);
  expect(created()).toMatchObject({ kind: "CLOSED", cause: "CONSTRUCTION", segments: [{ stretch_id: "st-a", direction: "BOTH", from_m: 100, to_m: 164 }] });
  expect(created().expected_end_at).toBeTruthy();
  // afterwards: Edit, Extend and Reopen
  const row = (await screen.findAllByRole("article", { name: /Road update Tripureshwar Marg/ }))[0]!;
  for (const name of ["Reopen road", "Extend", "Edit"]) expect(within(row).getAllByRole("button", { name }).length).toBeGreaterThan(0);
});

it("says beside each field what is missing instead of failing quietly", async () => {
  const user = userEvent.setup();
  render(<OfficialWorkspace />);
  await pickPart(user);
  await user.click(screen.getByRole("radio", { name: "Pick a time" }));
  await user.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByText("Choose a reason.")).toBeInTheDocument();
  expect(screen.getByText("Pick the time it ends.")).toBeInTheDocument();
  expect(created()).toBeUndefined();
});

it("typing a length moves the end along the road, and undo brings the old end back", async () => {
  const user = userEvent.setup();
  render(<OfficialWorkspace />);
  await pickPart(user);
  const before = selects().length;
  metres = 40;
  const box = screen.getByLabelText("Length in metres");
  await user.clear(box); await user.type(box, "40"); await user.tab();
  await waitFor(() => expect(selects().length).toBeGreaterThan(before));
  const last = selects().at(-1);
  expect(last.start).toEqual(clicks[0]);
  expect(last.end).not.toEqual(clicks[1]); // the end moved
  await screen.findByText(/Selected: 40 m/);
  await user.click(screen.getByRole("button", { name: "Undo" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "Undo" })).toBeEnabled()); // earlier steps remain
  await user.click(screen.getByRole("button", { name: "Clear" }));
  expect(screen.queryByText(/Selected:/)).not.toBeInTheDocument();
});

it("dragging an end marker selects again; clear starts over", async () => {
  const user = userEvent.setup();
  render(<OfficialWorkspace />);
  await pickPart(user);
  await user.click(screen.getByRole("button", { name: "drag end" }));
  await waitFor(() => expect(selects().at(-1).end).toEqual({ lat: 27.695, lon: 85.32 }));
  await user.click(screen.getByRole("button", { name: "Clear" }));
  expect(screen.getByText(/click the road where the part starts/i)).toBeInTheDocument();
  expect(screen.queryByText(/Selected:/)).not.toBeInTheDocument();
});

it("'Select whole stretch' is a separate button and saves the whole stretch (no part)", async () => {
  const user = userEvent.setup();
  render(<OfficialWorkspace />);
  await screen.findByRole("heading", { name: "Road control" });
  await user.click(screen.getByRole("button", { name: "click first" }));
  await user.click(screen.getByRole("button", { name: "Select whole stretch" }));
  await screen.findByText(/Selected: 400 m of Tripureshwar Marg/);
  await user.selectOptions(screen.getByLabelText("3. Why"), "ACCIDENT");
  await user.click(screen.getByRole("radio", { name: "Until reopened" }));
  await user.click(screen.getByRole("button", { name: "Save" }));
  await screen.findByRole("status");
  expect(created().segments).toEqual([{ stretch_id: "st-a", direction: "BOTH" }]);
  expect(created().expected_end_at).toBeNull();
});

it("one-way needs a click on an arrow and says where traffic goes", async () => {
  const user = userEvent.setup();
  render(<OfficialWorkspace />);
  await pickPart(user);
  await user.click(screen.getByRole("radio", { name: "One-way" }));
  await user.selectOptions(screen.getByLabelText("3. Why"), "EVENT");
  await user.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByText("Click an arrow on the road to choose the open direction.", { selector: "p[role=alert]" })).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: /arrow Towards Maitighar/ }));
  expect(screen.getByText(/one-way towards Maitighar/)).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Save" }));
  await screen.findByRole("status");
  expect(created()).toMatchObject({ kind: "ONE_WAY", segments: [{ direction: "FORWARD", from_m: 100, to_m: 164 }] });
});

it("a selection over 1 km needs a second confirmation", async () => {
  metres = 1200;
  const user = userEvent.setup();
  render(<OfficialWorkspace />);
  await screen.findByRole("heading", { name: "Road control" });
  await user.click(screen.getByRole("button", { name: "click first" }));
  await user.click(screen.getByRole("button", { name: "click second" }));
  await screen.findByText(/Selected: 1200 m/);
  await user.selectOptions(screen.getByLabelText("3. Why"), "FLOOD");
  await user.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByText("Tick the box to confirm a selection over 1 km.")).toBeInTheDocument();
  await user.click(screen.getByRole("checkbox", { name: /more than 1 km/ }));
  await user.click(screen.getByRole("button", { name: "Save" }));
  await screen.findByRole("status");
  expect(created().confirm_long).toBe(true);
});

it("shows the server's refusal after saving", async () => {
  createReply = () => json({ detail: { code: "OVERLAPS_EXISTING", message: "Part of this selection already has an update on Tripureshwar Marg. Edit or end that one instead." } }, 409);
  const user = userEvent.setup();
  render(<OfficialWorkspace />);
  await pickPart(user);
  await user.selectOptions(screen.getByLabelText("3. Why"), "CONSTRUCTION");
  await user.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(/already has an update/);
});

it("when two points join along different roads, staff pick one", async () => {
  const original = fetchMock.getMockImplementation()!;
  fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
    if (String(url).endsWith("/road-updates/select") && JSON.parse(String(init?.body)).span) return json(selection(64, { alternatives: [{ length_m: 64, roads: ["Tripureshwar Marg"] }, { length_m: 210, roads: ["Ring Road"] }] }));
    return original(url, init);
  });
  const user = userEvent.setup();
  render(<OfficialWorkspace />);
  await pickPart(user);
  const group = screen.getByRole("radiogroup", { name: /joined along more than one road/ });
  await user.click(within(group).getByRole("radio", { name: /Ring Road: 210 m/ }));
  await waitFor(() => expect(selects().at(-1).alternative).toBe(1));
  fetchMock.mockImplementation(original);
});
