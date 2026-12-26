import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { officialToken } from "@/lib/api/road-updates";
import { DeleteAccount } from "./delete-account";

const show = (onDeleted = vi.fn()) => { render(<QueryClientProvider client={new QueryClient()}><DeleteAccount onDeleted={onDeleted} /></QueryClientProvider>); return onDeleted; };
beforeEach(() => { sessionStorage.clear(); officialToken.set("t"); });
afterEach(() => vi.unstubAllGlobals());

it("explains what is erased and only enables the button once the password and the exact phrase are typed", async () => {
  show();
  expect(screen.getByText(/cannot be undone/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: /Delete my account/ }));
  const confirm = screen.getByRole("button", { name: "Delete everything" });
  expect(confirm).toBeDisabled();
  await userEvent.type(screen.getByLabelText("Your password"), "secret-password");
  await userEvent.type(screen.getByLabelText(/Type DELETE MY ACCOUNT/), "delete my account");
  expect(confirm).toBeDisabled();
  await userEvent.clear(screen.getByLabelText(/Type DELETE MY ACCOUNT/));
  await userEvent.type(screen.getByLabelText(/Type DELETE MY ACCOUNT/), "DELETE MY ACCOUNT");
  expect(confirm).toBeEnabled();
});

it("sends the password and phrase, then signs the person out", async () => {
  const fetchMock = vi.fn(async () => new Response(JSON.stringify({ erased: true }), { status: 200 }));
  vi.stubGlobal("fetch", fetchMock);
  const done = show();
  await userEvent.click(screen.getByRole("button", { name: /Delete my account/ }));
  await userEvent.type(screen.getByLabelText("Your password"), "secret-password");
  await userEvent.type(screen.getByLabelText(/Type DELETE MY ACCOUNT/), "DELETE MY ACCOUNT");
  await userEvent.click(screen.getByRole("button", { name: "Delete everything" }));
  await waitFor(() => expect(done).toHaveBeenCalled());
  const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
  expect(url).toMatch(/\/me$/);
  expect(init.method).toBe("DELETE");
  expect(JSON.parse(String(init.body))).toEqual({ password: "secret-password", confirm: "DELETE MY ACCOUNT" });
  expect(officialToken.get()).toBeNull();
});

it("keeps the account and says so when the password is wrong", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: { code: "LOGIN_FAILED", message: "no" } }), { status: 403 })));
  const done = show();
  await userEvent.click(screen.getByRole("button", { name: /Delete my account/ }));
  await userEvent.type(screen.getByLabelText("Your password"), "wrong");
  await userEvent.type(screen.getByLabelText(/Type DELETE MY ACCOUNT/), "DELETE MY ACCOUNT");
  await userEvent.click(screen.getByRole("button", { name: "Delete everything" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("That password is not right.");
  expect(done).not.toHaveBeenCalled();
  expect(officialToken.get()).toBe("t");
});
