import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { Providers } from "@/app/providers";
import { CityMap } from "./city-map";
import { demoDataset } from "@/data/demo";

const mapMethods = { addControl: vi.fn(), addSource: vi.fn(), addLayer: vi.fn(), on: vi.fn(), remove: vi.fn(), loaded: vi.fn(() => true), getSource: vi.fn(), getLayer: vi.fn(), setLayoutProperty: vi.fn(), setPaintProperty: vi.fn(), flyTo: vi.fn(), zoomIn: vi.fn(), zoomOut: vi.fn(), getZoom: vi.fn(() => 11), getCanvas: vi.fn(() => ({ style: {} })) };
vi.mock("maplibre-gl", () => ({ default: { Map: vi.fn(() => mapMethods), AttributionControl: vi.fn() } }));

beforeEach(() => { vi.clearAllMocks(); mapMethods.on.mockImplementation((event: string, callbackOrLayer: unknown, callback?: () => void) => { if (event === "load" && typeof callbackOrLayer === "function") callbackOrLayer(); if (event === "click" && callback) return undefined; }); });

it("initializes the real MapLibre surface and exposes deliberate layer controls", async () => {
  const user = userEvent.setup();
  render(<Providers><CityMap incidents={demoDataset.incidents} facilities={demoDataset.facilities} heatCells={demoDataset.heatCells} /></Providers>);
  expect(screen.getByTestId("municipality-map")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: /Layers/ }));
  expect(screen.getByLabelText("Map layers")).toBeInTheDocument();
  expect(screen.getByLabelText(/Ward boundaries/)).toBeDisabled();
  await user.click(screen.getByLabelText("Priority"));
  expect(screen.getByLabelText("Priority")).toBeChecked();
});
