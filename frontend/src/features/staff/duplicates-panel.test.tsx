import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { officialToken } from "@/lib/api/road-updates";

vi.mock("@/lib/api/client", async (original) => ({ ...(await original<typeof import("@/lib/api/client")>()), isDemoData: false }));
const { DuplicatesPanel } = await import("./duplicates-panel");

const item = { id: "i1", category: "ILLEGAL_DUMPING", status: "UNVERIFIED", latitude: 27.71, longitude: 85.32, observation_count: 1, first_seen_at: "2026-12-22T06:00:00Z", last_seen_at: "2026-12-22T06:00:00Z",
  candidates: [{ id: "i0", category: "ILLEGAL_DUMPING", status: "UNVERIFIED", latitude: 27.71, longitude: 85.32, observation_count: 2, first_seen_at: null, last_seen_at: null, score: 0.91, reasons: ["too_far_to_merge"], distance_m: 56, signal_count: 2 }] };

function stub(list: unknown[]) {
  const calls: Array<{ url: string; body?: string }> = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url: String(url), body: init?.body as string | undefined });
    if (String(url).endsWith("/duplicates")) return new Response(JSON.stringify(list), { status: 200 });
    if (String(url).includes("/merge")) return new Response(JSON.stringify({ merge_id: "m1", source_incident_id: "i1", target_incident_id: "i0", observations_moved: 1 }), { status: 201 });
    return new Response("{}", { status: 200 });
  }));
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><DuplicatesPanel /></QueryClientProvider>);
  return calls;
}
beforeEach(() => { sessionStorage.clear(); officialToken.set("staff"); });
afterEach(() => vi.unstubAllGlobals());

it("says so when nothing is flagged", async () => {
  stub([]);
  expect(await screen.findByText("No possible duplicates")).toBeInTheDocument();
});

it("shows how alike a candidate is and wants a reason before merging", async () => {
  stub([item]);
  const group = await screen.findByRole("group", { name: "Possible duplicate" });
  expect(within(group).getByText("91% alike")).toBeInTheDocument();
  expect(within(group).getByText(/too far to merge/)).toBeInTheDocument();
  expect(within(group).getByRole("button", { name: /Merge into this/ })).toBeDisabled();
  expect(within(group).getByRole("button", { name: "Keep separate" })).toBeDisabled();
});

it("merges with the reason and offers to undo", async () => {
  const calls = stub([item]);
  const user = userEvent.setup();
  const group = await screen.findByRole("group", { name: "Possible duplicate" });
  await user.type(within(group).getByLabelText(/Reason/), "Same rubbish pile");
  await user.click(within(group).getByRole("button", { name: /Merge into this/ }));
  expect(await screen.findByText(/Merged: 1 report moved/)).toBeInTheDocument();
  const merge = calls.find((c) => c.url.includes("/duplicates/i1/merge"));
  expect(JSON.parse(merge!.body!)).toEqual({ target_incident_id: "i0", reason: "Same rubbish pile" });
  expect(screen.getByRole("button", { name: /Undo merge/ })).toBeDisabled();
});
