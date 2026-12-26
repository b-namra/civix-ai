import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { officialToken } from "@/lib/api/road-updates";
import type { Stop } from "@/types/places";
import { TripAlert } from "./trip-alert";

const from: Stop = { name: "Thamel", lat: 27.7154, lon: 85.3123, source: "search" };
const to: Stop = { name: "Patan Dhoka", lat: 27.6683, lon: 85.3206, source: "search" };
const show = (safer = false) => render(<TripAlert from={from} to={to} vehicle="MOTORCYCLE" safer={safer} />);
beforeEach(() => { sessionStorage.clear(); localStorage.clear(); officialToken.set("t"); });
afterEach(() => vi.unstubAllGlobals());

it("shows nothing until both ends of the trip are chosen", () => {
  const { container } = render(<TripAlert from={from} vehicle="CAR" safer={false} />);
  expect(container).toBeEmptyDOMElement();
});

it("opens the form, lets the days and time change, and saves exactly what is on screen", async () => {
  const fetchMock = vi.fn(async () => new Response(JSON.stringify({ id: "sub-1" }), { status: 201 }));
  vi.stubGlobal("fetch", fetchMock);
  show(true);
  await userEvent.click(screen.getByRole("button", { name: "Alert me about this trip" }));
  const group = screen.getByRole("group", { name: "On these days" });
  const day = (name: string) => Array.from(group.querySelectorAll("button")).find((b) => b.textContent === name)!;
  expect(day("Mon")).toHaveAttribute("aria-pressed", "true");
  expect(day("Sat")).toHaveAttribute("aria-pressed", "false");
  await userEvent.click(day("Mon"));
  await userEvent.click(day("Sat"));
  expect(day("Mon")).toHaveAttribute("aria-pressed", "false");
  expect(day("Sat")).toHaveAttribute("aria-pressed", "true");
  const time = screen.getByLabelText("I usually leave at") as HTMLInputElement;
  await userEvent.clear(time);
  await userEvent.type(time, "07:45");
  await userEvent.click(screen.getByRole("button", { name: "Save this alert" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Saved. You will get an alert");
  const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
  expect(url).toMatch(/\/alerts\/subscriptions$/);
  expect(new Headers(init.headers).get("authorization")).toBe("Bearer t");
  expect(JSON.parse(String(init.body))).toEqual({
    kind: "PLANNED", name: "Thamel → Patan Dhoka",
    plan: { origin: { lat: 27.7154, lon: 85.3123 }, destination: { lat: 27.6683, lon: 85.3206 }, vehicle: "MOTORCYCLE", mode: "SAFEST", departs_at: "07:45", days: [1, 2, 3, 4, 5] },
  });
  expect(screen.getByRole("button", { name: "Save this alert" })).toBeDisabled();
});

it("cannot save with no day chosen", async () => {
  vi.stubGlobal("fetch", vi.fn());
  show();
  await userEvent.click(screen.getByRole("button", { name: "Alert me about this trip" }));
  for (const name of ["Mon", "Tue", "Wed", "Thu", "Fri"]) await userEvent.click(screen.getByRole("button", { name }));
  expect(screen.getByRole("button", { name: "Save this alert" })).toBeDisabled();
});

it("asks a signed-out person to sign in and sends nothing", async () => {
  officialToken.clear();
  const fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
  show();
  await userEvent.click(screen.getByRole("button", { name: "Alert me about this trip" }));
  await userEvent.click(screen.getByRole("button", { name: "Save this alert" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Sign in to get alerts");
  expect(fetchMock).not.toHaveBeenCalled();
});

it("says so when no route was found and when the save fails, and lets the person try again", async () => {
  const fetchMock = vi.fn()
    .mockResolvedValueOnce(new Response(JSON.stringify({ detail: { message: "no route" } }), { status: 422 }))
    .mockResolvedValueOnce(new Response("boom", { status: 500 }));
  vi.stubGlobal("fetch", fetchMock);
  show();
  await userEvent.click(screen.getByRole("button", { name: "Alert me about this trip" }));
  await userEvent.click(screen.getByRole("button", { name: "Save this alert" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("No route was found");
  await userEvent.click(screen.getByRole("button", { name: "Save this alert" }));
  await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("could not be saved"));
});
