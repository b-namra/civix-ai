import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render as rtlRender, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Coordinate } from "@/types/routing";
import { OfficialWorkspace } from "./official-workspace";

const clicks: Coordinate[] = [{ lat: 27.694, lon: 85.31 }, { lat: 27.6945, lon: 85.315 }];
vi.mock("@/features/routing/routing-map", () => ({
  RoutingMap: ({ onPick, selection, closures }: { onPick: (p: Coordinate) => void; selection?: GeoJSON.FeatureCollection; closures?: GeoJSON.FeatureCollection }) => (
    <div aria-label="road updates map" data-selected={String(selection?.features.length ?? 0)} data-closures={String(closures?.features.length ?? 0)}>
      <button onClick={() => onPick(clicks[0])}>click first</button>
      <button onClick={() => onPick(clicks[1])}>click second</button>
    </div>
  ),
}));

const official = { username: "ram", display_name: "Ram Shrestha", role: "MUNICIPAL_OPERATOR", municipality_id: "m1", municipality_name: "Kathmandu Metropolitan City", session_expires_at: "2026-12-17T18:00:00Z" };
const stretch = (id: string, name: string, direction: string | null) => ({ stretch_id: id, name, highway_class: "primary", length_m: 420, one_way_on_map: false, mapped_directions: ["FORWARD", "BACKWARD"], direction, geometry: { type: "LineString", coordinates: [[85.31, 27.694], [85.315, 27.6945]] } });
const saved = { id: "u1", municipality_id: "m1", kind: "CLOSED", cause: "CONSTRUCTION", status: "ACTIVE", segments: [{ stretch_id: "st-a", direction: "BOTH" }, { stretch_id: "st-b", direction: "BOTH" }], allowed_vehicles: [], slowdown_factor: null, starts_at: "2026-12-17T10:00:00Z", expected_end_at: null, ended_at: null, note: null, road_names: ["Tripureshwor Marg"], geometry: { type: "MultiLineString", coordinates: [] }, created_by: "Ram Shrestha", updated_by: "Ram Shrestha", created_at: "2026-12-17T10:00:00Z", updated_at: "2026-12-17T10:00:00Z", version: 1, on_current_map: true };

let listed: unknown[] = [];
const render = (ui: React.ReactElement) => rtlRender(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url);
  if (u.endsWith("/auth/official/login")) {
    const body = JSON.parse(String(init?.body));
    return body.password === "right password" ? json({ token: "tok", token_type: "bearer", expires_at: official.session_expires_at, official }) : json({ detail: { code: "LOGIN_FAILED", message: "Wrong username or password, or the account is locked. Try again later." } }, 401);
  }
  if (u.endsWith("/auth/official/me")) return json(official);
  if (u.endsWith("/road-updates/select")) {
    const body = JSON.parse(String(init?.body));
    return json({ stretches: body.point ? [stretch("st-a", "Tripureshwor Marg", null)] : [stretch("st-a", "Tripureshwor Marg", "FORWARD"), stretch("st-b", "Tripureshwor Marg", "FORWARD")], total_length_m: 840, note: "" });
  }
  if (u.endsWith("/official/road-updates") && init?.method === "POST") { listed = [saved]; return json(saved, 201); }
  if (u.endsWith("/official/road-updates")) return json(listed);
  return json({}, 404);
});

beforeEach(() => { listed = []; window.sessionStorage.clear(); vi.stubGlobal("fetch", fetchMock); fetchMock.mockClear(); });
afterEach(() => vi.unstubAllGlobals());

it("signs in, selects a stretch between two clicks, previews it and saves a closure", async () => {
  const user = userEvent.setup();
  render(<OfficialWorkspace />);
  const form = await screen.findByRole("form", { name: "Official sign-in" });
  await user.type(within(form).getByLabelText("Username"), "ram");
  await user.type(within(form).getByLabelText("Password"), "wrong");
  await user.click(within(form).getByRole("button", { name: "Sign in" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(/wrong username or password/i);
  await user.type(within(form).getByLabelText("Password"), "right password");
  await user.click(within(form).getByRole("button", { name: "Sign in" }));
  expect(await screen.findByText(/Ram Shrestha · Kathmandu Metropolitan City/)).toBeInTheDocument();
  expect(window.sessionStorage.getItem("civix.official.token")).toBe("tok");

  await user.click(screen.getByRole("radio", { name: /two points/i }));
  await user.click(screen.getByRole("button", { name: "click first" }));
  expect(screen.getByText(/now click where it ends/i)).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "click second" }));
  const preview = await screen.findByRole("article", { name: "New road update" });
  expect(preview).toHaveTextContent("2 stretches, 0.84 km");
  expect(screen.getByLabelText("road updates map")).toHaveAttribute("data-selected", "2");

  await user.click(within(preview).getByRole("button", { name: "Save road update" }));
  expect(await screen.findByRole("status")).toHaveTextContent(/saved: tripureshwor marg/i);
  const create = fetchMock.mock.calls.find(([u, i]) => String(u).endsWith("/official/road-updates") && i?.method === "POST");
  const body = JSON.parse(String(create?.[1]?.body));
  expect(body).toMatchObject({ kind: "CLOSED", cause: "CONSTRUCTION", segments: [{ stretch_id: "st-a", direction: "BOTH" }, { stretch_id: "st-b", direction: "BOTH" }], starts_at: null });
  expect(new Headers(create?.[1]?.headers).get("Authorization")).toBe("Bearer tok");
  await waitFor(() => expect(screen.getByRole("region", { name: "active updates" })).toHaveTextContent("Tripureshwor Marg"));
});

it("one-way updates send the direction that stays open", async () => {
  window.sessionStorage.setItem("civix.official.token", "tok");
  const user = userEvent.setup();
  render(<OfficialWorkspace />);
  await screen.findByText(/Ram Shrestha/);
  await user.click(screen.getByRole("button", { name: "click first" }));
  const preview = await screen.findByRole("article", { name: "New road update" });
  await user.selectOptions(within(preview).getByLabelText("Type"), "ONE_WAY");
  const save = within(preview).getByRole("button", { name: "Save road update" });
  expect(save).toBeDisabled();
  await user.selectOptions(within(preview).getByLabelText("Direction for Tripureshwor Marg"), "BACKWARD");
  await user.click(save);
  await screen.findByRole("status");
  const create = fetchMock.mock.calls.find(([u, i]) => String(u).endsWith("/official/road-updates") && i?.method === "POST");
  expect(JSON.parse(String(create?.[1]?.body)).segments).toEqual([{ stretch_id: "st-a", direction: "BACKWARD" }]);
});
