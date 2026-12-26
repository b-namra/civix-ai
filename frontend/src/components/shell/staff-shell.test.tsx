import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

const replace = vi.fn();
let path = "/staff";
vi.mock("next/navigation", () => ({ usePathname: () => path, useRouter: () => ({ replace, push: vi.fn() }), useSearchParams: () => new URLSearchParams() }));
vi.mock("@/lib/api/client", async (original) => ({ ...(await original<typeof import("@/lib/api/client")>()), isDemoData: false }));
vi.mock("@/components/shell/command-palette", () => ({ CommandPalette: () => null }));
vi.mock("@/hooks/use-civix", () => ({ useCivixDataset: () => ({ data: undefined, dataUpdatedAt: Date.now(), isFetching: false, isError: false }) }));
vi.mock("@/app/providers", () => ({ useWorkspace: () => ({ setCommandOpen: vi.fn(), role: "OPERATOR", setRole: vi.fn() }) }));
const { StaffShell } = await import("./staff-shell");

const view = () => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><StaffShell><p>secret staff page</p></StaffShell></QueryClientProvider>);
const serveMe = (role: string, status = 200) => vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(status === 200 ? { username: "asha", display_name: "Asha", role, municipality_name: "Kathmandu" } : { detail: { code: "UNAUTHENTICATED" } }), { status })));
beforeEach(() => { sessionStorage.clear(); replace.mockClear(); path = "/staff"; window.history.pushState({}, "", "/staff"); });
afterEach(() => vi.unstubAllGlobals());

it("sends a visitor without a staff session to the staff sign-in page, showing nothing of the page", async () => {
  view();
  await waitFor(() => expect(replace).toHaveBeenCalledWith("/staff/sign-in?next=%2Fstaff"));
  expect(screen.queryByText("secret staff page")).not.toBeInTheDocument();
  expect(screen.queryByText(/Operational data unavailable/)).not.toBeInTheDocument();
});

it("refuses a citizen account and drops its session", async () => {
  sessionStorage.setItem("civix.staff.token", "tok");
  serveMe("CITIZEN");
  view();
  await waitFor(() => expect(replace).toHaveBeenCalledWith("/staff/sign-in?reason=citizen"));
  expect(sessionStorage.getItem("civix.staff.token")).toBeNull();
  expect(screen.queryByText("secret staff page")).not.toBeInTheDocument();
});

it("asks again when the session has ended", async () => {
  sessionStorage.setItem("civix.staff.token", "old");
  serveMe("x", 401);
  view();
  await waitFor(() => expect(replace).toHaveBeenCalledWith("/staff/sign-in?reason=expired"));
});

it("shows the page, the seven sections and one link to the public site for staff", async () => {
  sessionStorage.setItem("civix.staff.token", "tok");
  serveMe("MUNICIPAL_SUPERVISOR");
  view();
  expect(await screen.findByText("secret staff page")).toBeInTheDocument();
  const nav = screen.getByRole("navigation", { name: "Staff navigation" });
  expect([...nav.querySelectorAll("a")].map((a) => a.textContent)).toEqual(["Command centre", "Incidents", "Live map", "Road control", "Alerts & warnings", "Analytics", "Admin"]);
  const site = screen.getByRole("link", { name: /View public site/ });
  expect(site).toHaveAttribute("href", "/");
  expect(site).toHaveAttribute("target", "_blank");
  expect(replace).not.toHaveBeenCalled();
});

it("keeps the citizen and staff sessions apart", async () => {
  sessionStorage.setItem("civix.official.token", "citizen-token");
  view();
  await waitFor(() => expect(replace).toHaveBeenCalledWith("/staff/sign-in?next=%2Fstaff"));
});
