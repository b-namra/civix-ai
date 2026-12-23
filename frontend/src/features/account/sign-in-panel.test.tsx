import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { SignInPanel } from "./sign-in-panel";

const areas = [
  { code: "LMC", name: "Lalitpur Metropolitan City", boundary_loaded: false, wards: 0 },
  { code: "BMC", name: "Bhaktapur Municipality", boundary_loaded: false, wards: 0 },
  { code: "KMC", name: "Kathmandu Metropolitan City", boundary_loaded: false, wards: 0 },
];
let calls: Array<{ url: string; body?: string }>;
function serve(over: (url: string) => Response | undefined = () => undefined) {
  calls = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url: String(url), body: init?.body as string | undefined });
    return over(String(url)) ?? (String(url).includes("/auth/register")
      ? new Response(JSON.stringify({ token: "t", expires_at: "x" }), { status: 201 })
      : new Response(JSON.stringify(areas), { status: 200 }));
  }));
}
const view = () => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><SignInPanel onDone={() => {}} /></QueryClientProvider>);
beforeEach(() => sessionStorage.clear());
afterEach(() => vi.unstubAllGlobals());

it("lists municipalities by name and sends none when the person does not choose", async () => {
  serve(); view();
  await userEvent.click(screen.getByRole("button", { name: "Create a new account" }));
  expect(screen.queryByText(/Municipality code/)).not.toBeInTheDocument();
  const select = await screen.findByRole("combobox", { name: /Municipality/ });
  await waitFor(() => expect(screen.getAllByRole("option")).toHaveLength(4));
  expect(screen.getAllByRole("option").map((o) => o.textContent)).toEqual(["Not sure (use the default)", "Bhaktapur", "Kathmandu", "Lalitpur"]);
  await userEvent.type(screen.getByLabelText("Username"), "asha_k");
  await userEvent.type(screen.getByLabelText("Password"), "a-long-password");
  expect(select).toHaveValue("");
  await userEvent.click(screen.getByRole("button", { name: "Create account" }));
  const sent = JSON.parse(calls.find((c) => c.url.includes("/auth/register"))!.body!);
  expect(sent).toEqual({ username: "asha_k", password: "a-long-password" });
});

it("sends the chosen municipality code", async () => {
  serve(); view();
  await userEvent.click(screen.getByRole("button", { name: "Create a new account" }));
  await waitFor(() => expect(screen.getAllByRole("option")).toHaveLength(4));
  await userEvent.selectOptions(screen.getByRole("combobox", { name: /Municipality/ }), "Lalitpur");
  await userEvent.type(screen.getByLabelText("Username"), "ram.s");
  await userEvent.type(screen.getByLabelText("Password"), "a-long-password");
  await userEvent.click(screen.getByRole("button", { name: "Create account" }));
  expect(JSON.parse(calls.find((c) => c.url.includes("/auth/register"))!.body!).municipality_code).toBe("LMC");
});

it("explains a username with spaces and blocks sending", async () => {
  serve(); view();
  await userEvent.click(screen.getByRole("button", { name: "Create a new account" }));
  await userEvent.type(screen.getByLabelText("Username"), "asha kc");
  await userEvent.type(screen.getByLabelText("Password"), "a-long-password");
  expect(await screen.findByRole("alert")).toHaveTextContent(/cannot have spaces/);
  expect(screen.getByRole("button", { name: "Create account" })).toBeDisabled();
});

it("still lets people sign up when the list cannot load", async () => {
  serve((url) => (url.includes("/municipalities") ? new Response("{}", { status: 503 }) : undefined)); view();
  await userEvent.click(screen.getByRole("button", { name: "Create a new account" }));
  expect(await screen.findByText(/Could not load the list/, {}, { timeout: 8000 })).toBeInTheDocument();
  await userEvent.type(screen.getByLabelText("Username"), "asha_k");
  await userEvent.type(screen.getByLabelText("Password"), "a-long-password");
  expect(screen.getByRole("button", { name: "Create account" })).toBeEnabled();
});
