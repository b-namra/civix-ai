import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api/http";
import type { LiveRoute, Vehicle } from "@/types/routing";
import { RouteChoice } from "./route-choice";

const seg = (id: string, name: string) => ({ id, physical_segment_id: id, name, highway_class: "primary", length_m: 500, access: "yes", partial: false });
const base = { mode: "FASTEST", vehicle: "MOTORCYCLE", geometry: { type: "LineString", coordinates: [[85.28, 27.69], [85.32, 27.69]] }, risk_score: null, warnings: [], origin_snap_distance_m: 5, destination_snap_distance_m: 5, calculation_ms: 20, provenance: {}, data_freshness: { state: "NO_HAZARD_DATA" }, depart_at: "2026-12-18T10:00:00Z" };
const route = (id: string, duration: number, distance: number, segs: ReturnType<typeof seg>[], extra: Partial<LiveRoute> = {}) => ({ ...base, id, duration_seconds: duration, distance_m: distance, road_segments: segs, arrive_at: new Date(Date.parse("2026-12-18T10:00:00Z") + duration * 1000).toISOString(), ...extra }) as LiveRoute;

const bike = route("bike", 558, 5377, [seg("a", "Kalanki Road"), seg("b", "Tripureshwor Marg")]);
const car = route("car", 720, 5400, [seg("a", "Kalanki Road"), seg("b", "Tripureshwor Marg")]);
const walk = route("walk", 4100, 5100, [seg("a", "Kalanki Road")]);
const plans = (data: Partial<Record<Vehicle, LiveRoute>>, error?: Error) => ({
  MOTORCYCLE: { data: data.MOTORCYCLE, error: error ?? null }, CAR: { data: data.CAR, error: null }, FOOT: { data: data.FOOT, error: null },
});

function setup(safer: LiveRoute | undefined, kind: "fastest" | "safer" = "fastest", error?: Error) {
  const handlers = { onVehicle: vi.fn(), onKind: vi.fn(), onDepart: vi.fn(), onContinue: vi.fn(), onBack: vi.fn(), onEditStops: vi.fn() };
  render(<RouteChoice dark={false} from={{ name: "Kalanki", lat: 27.69, lon: 85.28, source: "search" }} to={{ name: "Thapathali", lat: 27.69, lon: 85.32, source: "search" }}
    vehicle="MOTORCYCLE" fastest={plans({ MOTORCYCLE: error ? undefined : bike, CAR: car, FOOT: walk }, error)} safer={{ data: safer, error: null }} kind={kind} departInput="" {...handlers} />);
  return handlers;
}

it("shows motorbike, car and walk with time and distance, and switches", async () => {
  const user = userEvent.setup();
  const h = setup(bike);
  const options = screen.getAllByRole("radio");
  expect(options[0]).toHaveTextContent(/Motorbike.*5\.4 km.*9 min/);
  expect(options[1]).toHaveTextContent(/Car.*12 min/);
  expect(options[2]).toHaveTextContent(/Walk.*1 h 8 min/);
  expect(options[0]).toHaveAttribute("aria-checked", "true");
  await user.click(screen.getByRole("radio", { name: /Car/ }));
  expect(h.onVehicle).toHaveBeenCalledWith("CAR");
});

it("says honestly when the fastest route is also the safest known", () => {
  setup(route("safe-same", 558, 5377, bike.road_segments, { mode: "SAFEST" }));
  expect(screen.queryByRole("radiogroup", { name: "Which route?" })).not.toBeInTheDocument();
  expect(screen.getByText(/The fastest route is also the safest we know of/)).toBeInTheDocument();
});

it("offers the safer route when it differs and says why", async () => {
  const user = userEvent.setup();
  const safer = route("safe", 640, 5900, [seg("a", "Kalanki Road"), seg("c", "Ring Road")], { mode: "SAFEST", explanation: [{ type: "OPTIMIZATION_MODE", message: "Lowest cost after verified road-condition reports." }] });
  const h = setup(safer);
  expect(screen.getByText(/Why the safer route is safer:/).parentElement).toHaveTextContent("Avoids Tripureshwor Marg, where there are verified condition reports or flood risk. It takes 1 min longer.");
  await user.click(screen.getByRole("radio", { name: /Safer/ }));
  expect(h.onKind).toHaveBeenCalledWith("safer");
  await user.click(screen.getByRole("button", { name: "Choose motorbike route" }));
  expect(h.onContinue).toHaveBeenCalled();
});

it("offers a later time when no way through is open now", async () => {
  const user = userEvent.setup();
  const h = setup(undefined, "fastest", new ApiError("No open route right now.", 409, "NO_ROUTE", { retry_after: "2026-12-18T08:15:00Z" }));
  expect(screen.getByRole("alert")).toHaveTextContent("No open route right now.");
  await user.click(screen.getByRole("button", { name: "Plan for 14:00 instead" }));
  expect(h.onDepart).toHaveBeenCalledWith("2026-12-18T14:00");
});
