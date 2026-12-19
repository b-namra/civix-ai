import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { SearchPanel } from "./search-panel";

const bir = { id: "osm-r1", name: "Bir Hospital", secondary_name: "वीर अस्पताल", kind: "hospital", label: "Hospital", lat: 27.7051, lon: 85.3131, distance_m: 1240 };
afterEach(() => vi.unstubAllGlobals());

function setup(gps = { fix: null, status: "idle" as const, start: vi.fn() }, recent = [] as never[]) {
  const fetchMock = vi.fn(async (url: string) => new Response(JSON.stringify(String(url).includes("q=bir") || String(url).includes("q=%E0") ? [bir] : []), { headers: { "Content-Type": "application/json" } }));
  vi.stubGlobal("fetch", fetchMock);
  const onChoose = vi.fn();
  const onPickOnMap = vi.fn();
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}><SearchPanel dark={false} field="to" near={{ lat: 27.69, lon: 85.31 }} gps={gps} recent={recent} onField={vi.fn()} onChoose={onChoose} onPickOnMap={onPickOnMap} onBack={vi.fn()} /></QueryClientProvider>);
  return { fetchMock, onChoose, onPickOnMap };
}

it("shows instant results as you type, ranked near you, and picks one", async () => {
  const user = userEvent.setup();
  const { fetchMock, onChoose } = setup();
  await user.type(screen.getByPlaceholderText("Where to?"), "bir hosp");
  const result = await screen.findByRole("button", { name: /Bir Hospital/ });
  expect(result).toHaveTextContent("वीर अस्पताल");
  expect(result).toHaveTextContent("1.2 km");
  const url = String(fetchMock.mock.calls.at(-1)?.[0]);
  expect(url).toContain("/places/search?q=bir+hosp");
  expect(url).toContain("lat=27.69000");
  await user.click(result);
  expect(onChoose).toHaveBeenCalledWith("to", expect.objectContaining({ name: "Bir Hospital", lat: 27.7051, source: "search" }));
});

it("says plainly when nothing matches", async () => {
  const user = userEvent.setup();
  setup();
  await user.type(screen.getByPlaceholderText("Where to?"), "zzqx");
  expect(await screen.findByText(/Nothing called “zzqx” in the map data/)).toBeInTheDocument();
});

it("explains a blocked location and offers the map instead", async () => {
  const user = userEvent.setup();
  const { onPickOnMap } = setup({ fix: null, status: "denied" as never, start: vi.fn() });
  expect(screen.getByRole("alert")).toHaveTextContent(/Location is blocked for this site/);
  await user.click(screen.getByRole("button", { name: /Choose on map/ }));
  expect(onPickOnMap).toHaveBeenCalledWith("to");
});

it("lists recent places kept on this device", async () => {
  const user = userEvent.setup();
  const { onChoose } = setup(undefined, [{ name: "Thapathali", lat: 27.69, lon: 85.32, source: "recent" }] as never[]);
  await user.click(screen.getByRole("button", { name: /Thapathali/ }));
  await waitFor(() => expect(onChoose).toHaveBeenCalledWith("to", expect.objectContaining({ name: "Thapathali" })));
});
