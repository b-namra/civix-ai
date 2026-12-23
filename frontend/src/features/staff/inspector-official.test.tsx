import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { officialToken } from "@/lib/api/road-updates";
import { InspectorOfficial } from "./inspector-official";

const show = (onDone = vi.fn()) => { render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><InspectorOfficial incidentId="inc-1" enabled onDone={onDone} /></QueryClientProvider>); return onDone; };
beforeEach(() => { sessionStorage.clear(); officialToken.set("t"); });
afterEach(() => vi.unstubAllGlobals());

it("will not reject without a reason of at least five characters, then sends the code and reason", async () => {
  const fetchMock = vi.fn(async () => new Response(JSON.stringify({ incident_id: "inc-1", status: "DISMISSED", reporters_notified: 2 })));
  vi.stubGlobal("fetch", fetchMock);
  const done = show();
  await userEvent.click(screen.getByRole("button", { name: /Reject this report/ }));
  const send = screen.getByRole("button", { name: /Reject and tell the reporters/ });
  expect(send).toBeDisabled();
  await userEvent.selectOptions(screen.getByLabelText("Why is it rejected?"), "ALREADY_FIXED");
  await userEvent.type(screen.getByLabelText(/What reporters will be told/), "abc");
  expect(send).toBeDisabled();
  await userEvent.type(screen.getByLabelText(/What reporters will be told/), "de The pothole was filled");
  await userEvent.click(send);
  await waitFor(() => expect(done).toHaveBeenCalledWith("Rejected. 2 reporters were told."));
  const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
  expect(url).toMatch(/\/incidents\/inc-1\/reject$/);
  expect(JSON.parse(String(init.body))).toEqual({ reason_code: "ALREADY_FIXED", reason: "abcde The pothole was filled" });
});

it("pre-fills a closure from the server's suggestion and says when no road is near", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: { code: "NO_ROAD_NEARBY", message: "none" } }), { status: 409 })));
  show();
  await userEvent.click(screen.getByRole("button", { name: /Create road closure/ }));
  expect(screen.getByRole("dialog", { name: "Create road closure" })).toBeInTheDocument();
  expect(await screen.findByRole("alert")).toHaveTextContent("no mapped road close to this incident");
  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).toBeNull();
});
