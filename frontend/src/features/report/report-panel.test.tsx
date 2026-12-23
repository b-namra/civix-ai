import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { officialToken } from "@/lib/api/road-updates";
import { ReportPanel } from "./report-panel";

const setup = (at?: { lat: number; lon: number }) => {
  const props = { dark: false, at, onUseMyLocation: vi.fn(), onPickOnMap: vi.fn(), onClose: vi.fn() };
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><ReportPanel {...props} /></QueryClientProvider>);
  return props;
};
const api = (routes: Record<string, () => Response>) => vi.stubGlobal("fetch", vi.fn(async (url: string) => {
  const hit = Object.entries(routes).find(([path]) => String(url).includes(path));
  return hit ? hit[1]() : new Response("{}", { status: 404 });
}));
beforeEach(() => sessionStorage.clear());
afterEach(() => vi.unstubAllGlobals());

it("asks for a sign-in before showing the form", () => {
  setup({ lat: 27.7, lon: 85.3 });
  expect(screen.getByRole("heading", { name: "Sign in to send a report" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Send report" })).not.toBeInTheDocument();
});

it("offers the six categories and keeps Send off until a category and a place are chosen", async () => {
  officialToken.set("tok");
  api({ "/auth/me": () => new Response(JSON.stringify({ username: "asha", display_name: null, role: "CITIZEN", municipality_name: "Kathmandu" }), { status: 200 }), "/places/nearest": () => new Response("null", { status: 200 }) });
  const user = userEvent.setup();
  setup({ lat: 27.7, lon: 85.3 });
  for (const name of ["Road damage", "Garbage", "Illegal dumping", "Waterlogging", "Road blocked", "Something else"]) expect(await screen.findByRole("button", { name })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Send report" })).toBeDisabled();
  await user.click(screen.getByRole("button", { name: "Waterlogging" }));
  expect(screen.getByRole("button", { name: "Send report" })).toBeEnabled();
});

it("does not allow sending without a place", async () => {
  officialToken.set("tok");
  api({ "/auth/me": () => new Response(JSON.stringify({ username: "asha", display_name: null, role: "CITIZEN", municipality_name: null }), { status: 200 }) });
  const user = userEvent.setup();
  setup(undefined);
  await user.click(await screen.findByRole("button", { name: "Garbage" }));
  expect(screen.getByRole("button", { name: "Send report" })).toBeDisabled();
  expect(screen.getByText(/Set the location/)).toBeInTheDocument();
});

it("sends the report and thanks the person", async () => {
  officialToken.set("tok");
  api({
    "/auth/me": () => new Response(JSON.stringify({ username: "asha", display_name: null, role: "CITIZEN", municipality_name: null }), { status: 200 }),
    "/places/nearest": () => new Response("null", { status: 200 }),
    "/observations": () => new Response(JSON.stringify({ observation_id: "o1", duplicate: false, road_status: "caution", road_link: { message: "Linked to the road 4 m from the report." } }), { status: 202 }),
  });
  const user = userEvent.setup();
  setup({ lat: 27.7, lon: 85.3 });
  await user.click(await screen.findByRole("button", { name: "Road damage" }));
  await user.click(screen.getByRole("button", { name: "Send report" }));
  expect(await screen.findByText("Report sent. Thank you.")).toBeInTheDocument();
  expect(screen.getByText("Linked to the road 4 m from the report.")).toBeInTheDocument();
});

it("a refused photo type is explained and not attached", async () => {
  officialToken.set("tok");
  api({ "/auth/me": () => new Response(JSON.stringify({ username: "a", display_name: null, role: "CITIZEN", municipality_name: null }), { status: 200 }), "/places/nearest": () => new Response("null", { status: 200 }) });
  const user = userEvent.setup({ applyAccept: false });
  setup({ lat: 27.7, lon: 85.3 });
  await screen.findByRole("button", { name: "Garbage" });
  await user.upload(document.querySelector("input[type=file]") as HTMLInputElement, new File(["x"], "doc.gif", { type: "image/gif" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Choose a JPEG or PNG photo.");
});

const me = () => new Response(JSON.stringify({ username: "a", display_name: null, role: "CITIZEN", municipality_name: null }), { status: 200 });

it("says what is missing instead of leaving Send disabled with no reason", async () => {
  officialToken.set("tok");
  api({ "/auth/me": me });
  const user = userEvent.setup();
  setup(undefined);
  await screen.findByRole("button", { name: "Garbage" });
  expect(await screen.findByText("Choose what happened.")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Garbage" }));
  expect(screen.getByText(/Set the location/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Send report" })).toBeDisabled();
});

it("explains a blocked location", async () => {
  officialToken.set("tok");
  api({ "/auth/me": me });
  render(<QueryClientProvider client={new QueryClient()}><ReportPanel dark={false} gpsStatus="denied" onUseMyLocation={vi.fn()} onPickOnMap={vi.fn()} onClose={vi.fn()} /></QueryClientProvider>);
  expect(await screen.findByText(/Location is blocked for this site/)).toBeInTheDocument();
});

it("shows a clear message when the photo upload fails, and keeps Send off until it is retried or removed", async () => {
  vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: vi.fn(() => "blob:x"), revokeObjectURL: vi.fn() }));
  officialToken.set("tok");
  api({ "/auth/me": me, "/places/nearest": () => new Response("null", { status: 200 }), "/media/uploads": () => new Response(JSON.stringify({ detail: "Storage is unavailable" }), { status: 503 }) });
  const user = userEvent.setup({ applyAccept: false });
  setup({ lat: 27.7, lon: 85.3 });
  await user.click(await screen.findByRole("button", { name: "Road damage" }));
  await user.upload(document.querySelector("input[type=file]") as HTMLInputElement, new File(["x"], "p.png", { type: "image/png" }));
  expect(await screen.findByText(/The photo could not be uploaded/)).toBeInTheDocument();
  expect(screen.getByText("The photo did not upload. Try again or remove it.")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Send report" })).toBeDisabled();
  await user.click(screen.getByRole("button", { name: "Remove photo" }));
  expect(screen.getByRole("button", { name: "Send report" })).toBeEnabled();
});
