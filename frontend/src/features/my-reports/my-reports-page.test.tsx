import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { setLang } from "@/lib/i18n";
import { stageOf } from "@/lib/api/my-reports";

vi.mock("@/lib/api/client", async (original) => ({ ...(await original<typeof import("@/lib/api/client")>()), isDemoData: false }));
vi.mock("next/navigation", () => ({ usePathname: () => "/my-reports" }));
const { MyReportsPage } = await import("./my-reports-page");

const report = (status: string | null, extra: object = {}) => ({ observation_id: "o1", category: "ROAD_DAMAGE", description: "Deep pothole", latitude: 27.7, longitude: 85.3, observed_at: "2026-12-23T05:00:00Z", received_at: "2026-12-23T05:00:01Z", incident: status ? { id: "i1", status, resolved_at: null, resolution: null } : null, road_status: null, ...extra });
const serve = (rows: unknown[]) => vi.stubGlobal("fetch", vi.fn(async (url: string) => new Response(JSON.stringify(String(url).includes("/auth/me") ? { username: "asha", display_name: "Asha", role: "CITIZEN", municipality_name: "Kathmandu" } : rows), { status: 200 })));
const view = () => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><MyReportsPage /></QueryClientProvider>);
beforeEach(() => { sessionStorage.clear(); localStorage.clear(); setLang("en"); });
afterEach(() => vi.unstubAllGlobals());

it("maps incident statuses to plain stages", () => {
  expect(stageOf(undefined)).toBe("received");
  expect(stageOf("UNVERIFIED")).toBe("received");
  expect(stageOf("ASSIGNED")).toBe("assigned");
  expect(stageOf("IN_PROGRESS")).toBe("fixing");
  expect(stageOf("RESOLVED")).toBe("fixed");
  expect(stageOf("DISMISSED")).toBe("closed");
});

it("asks a signed-out visitor to sign in", async () => {
  serve([]);
  view();
  expect(await screen.findByRole("heading", { name: "Sign in to see your reports" })).toBeInTheDocument();
});

it("lists the reports with where each one stands, and the after photo when fixed", async () => {
  sessionStorage.setItem("civix.official.token", "tok");
  serve([report("RESOLVED", { incident: { id: "i1", status: "RESOLVED", resolved_at: "x", resolution: { resolution_type: "CLEARED", note: "Filled.", after_photo_recorded: true, after_photo_url: "https://photos/after.jpg" } } }), report(null, { observation_id: "o2" })]);
  view();
  const list = await screen.findByRole("list", { name: "My reports" });
  expect(list.querySelectorAll("li")).toHaveLength(2);
  expect(list.querySelector('[data-stage="fixed"]')).toHaveTextContent("Fixed");
  expect(list.querySelector('[data-stage="received"]')).toHaveTextContent("Received");
  expect(screen.getByRole("link", { name: "See the after photo" })).toHaveAttribute("href", "https://photos/after.jpg");
});
