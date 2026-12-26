import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { officialToken } from "@/lib/api/road-updates";
import { IncidentCard } from "./incident-card";

const detail = {
  id: "i1", report_category: "road_damage", place_name: "Kalanki", latitude: 27.695, longitude: 85.28, first_reported_at: "2026-12-22T03:55:00Z", report_count: 3, status: "ASSIGNED", severity_band: "high",
  timeline: [{ step: "reported", at: "2026-12-22T03:55:00Z" }, { step: "assigned", at: "2026-12-22T08:00:00Z" }],
  responsible_office: { name: "Ward 10 office", confirmed: true }, due_at: "2026-12-30T00:00:00Z", public_notes: [], photos: [{ url: "https://x/p.jpg" }], after_photo: null,
  summary: { kind: "auto-summary", text: "Road damage near Kalanki was first reported on 22 Dec 2026 and has 3 reports." },
};
const show = () => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><IncidentCard id="i1" onClose={vi.fn()} /></QueryClientProvider>);
const api = (me: () => Response) => vi.stubGlobal("fetch", vi.fn(async (url: string) => String(url).includes("/me-too") ? me() : String(url).includes("/public/incidents/i1") ? new Response(JSON.stringify(detail)) : new Response("{}", { status: 404 })));
beforeEach(() => sessionStorage.clear());
afterEach(() => vi.unstubAllGlobals());

it("shows category, place, report count, timeline, office, due date, photo and a labelled automatic summary", async () => {
  api(() => new Response("{}", { status: 201 }));
  show();
  expect(await screen.findByRole("heading", { name: "Road damage" })).toBeInTheDocument();
  expect(screen.getByText("Kalanki")).toBeInTheDocument();
  expect(screen.getByText("Reports: 3")).toBeInTheDocument();
  expect(screen.getByText("Assigned to a team")).toBeInTheDocument();
  expect(screen.getByText("Ward 10 office")).toBeInTheDocument();
  expect(screen.getByText("30 Dec 2026")).toBeInTheDocument();
  expect(screen.getByRole("img", { name: "Photos 1" })).toBeInTheDocument();
  expect(screen.getByRole("region", { name: "Automatic summary" })).toHaveTextContent("Road damage near Kalanki");
  expect(screen.getByRole("link", { name: /Plan a route avoiding this/ })).toHaveAttribute("href", "/route?avoid=27.69500,85.28000");
});

it("asks a guest to sign in for 'me too' without sending anything", async () => {
  api(() => new Response("{}", { status: 201 }));
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Me too" }));
  expect(await screen.findByText(/Sign in to say/)).toBeInTheDocument();
  expect(vi.mocked(fetch).mock.calls.some(([url]) => String(url).includes("/me-too"))).toBe(false);
});

it("counts 'me too' for a signed-in person and says when it was already counted", async () => {
  officialToken.set("tok");
  api(() => new Response(JSON.stringify({ duplicate: true }), { status: 200 }));
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Me too" }));
  expect(await screen.findByText("You already reported this problem.")).toBeInTheDocument();
});

it("explains a closed problem", async () => {
  officialToken.set("tok");
  api(() => new Response(JSON.stringify({ detail: { code: "INCIDENT_CLOSED", message: "closed" } }), { status: 409 }));
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Me too" }));
  expect(await screen.findByText("This problem is already closed.")).toBeInTheDocument();
});
