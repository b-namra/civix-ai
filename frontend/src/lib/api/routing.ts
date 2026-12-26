import { demoComparison, demoRiskGrid, demoRoutingContext } from "@/data/demo/routing";
import { apiRequest } from "./http";
import type { Coordinate, LiveRoute, NowcastFrame, RouteMode, RiskGrid, RoadEvidence, RoadNetworkStatus, RouteComparison, RoutingContext, Vehicle } from "@/types/routing";

const API_URL = process.env.NEXT_PUBLIC_CIVIX_API_URL ?? "http://localhost:8000/api/v1";
const demo = (process.env.NEXT_PUBLIC_CIVIX_DATA_MODE ?? "demo") === "demo";
/**
 * The /route page uses the live road network unless demo mode is switched on explicitly
 * with NEXT_PUBLIC_CIVIX_DATA_MODE=demo, so simulated routes are never the default.
 */
export const routePageIsDemo = () => process.env.NEXT_PUBLIC_CIVIX_DATA_MODE === "demo";
let demoClosed = false;

function errorMessage(body: string): string {
  try {
    const parsed = JSON.parse(body) as { detail?: string | { message?: string } };
    if (typeof parsed.detail === "string") return parsed.detail;
    return parsed.detail?.message ?? body;
  } catch { return body; }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, { ...init, headers: { Accept: "application/json", "Content-Type": "application/json", ...init?.headers } });
  if (!response.ok) { const detail = await response.text(); throw new Error(errorMessage(detail) || `Routing API ${response.status}`); }
  return response.json() as Promise<T>;
}

export const getRoutingContext = async (): Promise<RoutingContext> => demo ? demoRoutingContext : request("/routing/context");
export const compareRoutes = async (origin: Coordinate, destination: Coordinate, frame: NowcastFrame): Promise<RouteComparison> => demo ? demoComparison(frame, demoClosed, origin, destination) : request("/routes/compare", { method: "POST", body: JSON.stringify({ origin, destination, mode: "SAFEST", frame }) });
export const getRiskGrid = async (frame: NowcastFrame): Promise<RiskGrid> => demo ? demoRiskGrid(frame) : request(`/risk/grid?frame=${encodeURIComponent(frame)}`);
export const activateClosure = async () => { if (demo) { demoClosed = true; return; } await request("/routes/demo/scenario", { method: "POST", body: JSON.stringify({ scenario: "BALKHU_CLOSURE" }) }); };
export const reopenRoad = async () => { if (demo) { demoClosed = false; return; } await request("/routes/demo/scenario", { method: "POST", body: JSON.stringify({ scenario: "ROAD_REOPENED" }) }); };
export const submitEvidence = async (payload: { road_segment_id: string; condition: string; notes?: string; media_reference?: string }): Promise<RoadEvidence> => demo ? { id: crypto.randomUUID(), ...payload, verification_status: "PENDING", observed_at: new Date().toISOString(), expires_at: new Date(Date.now()+7_200_000).toISOString(), provenance: { source: "SIMULATED_DEMO", trust_boundary: "UNVERIFIED_CITIZEN_INPUT" } } : request("/routing/evidence", { method: "POST", body: JSON.stringify(payload) });

// Live road network: these always call the API, there is no demo stand-in.
export const getNetworkStatus = (): Promise<RoadNetworkStatus> => request("/routing/network");
/** Leave departAt out to leave now. The server judges each road at the time you would reach it. */
export const planLiveRoute = (origin: Coordinate, destination: Coordinate, vehicle: Vehicle, departAt?: string, mode: RouteMode = "FASTEST"): Promise<LiveRoute> =>
  apiRequest("/routes/plan", { method: "POST", body: JSON.stringify({ origin, destination, vehicle, mode, ...(departAt ? { depart_at: departAt } : {}) }) });
