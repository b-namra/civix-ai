import { expect, it } from "vitest";
import { basemapMessage, buildMapStyle, MAP_ATTRIBUTION } from "./style";

it("uses only our own tiles, fonts and icons, with English-first labels", () => {
  const style = buildMapStyle({ theme: "light", origin: "http://localhost:3000" });
  expect(style.glyphs).toBe("http://localhost:3000/map/fonts/{fontstack}/{range}.pbf");
  expect(style.sprite).toBe("http://localhost:3000/map/sprites/v4/light");
  expect(style.sources.protomaps).toEqual({ type: "vector", url: "pmtiles://http://localhost:3000/map/kathmandu.pmtiles" });
  const labels = style.layers.filter((l) => l.type === "symbol" && String(JSON.stringify(l.layout?.["text-field"])).includes("name:en"));
  expect(labels.length).toBeGreaterThan(5);
  expect(style.layers.some((l) => l.type === "fill-extrusion")).toBe(true);
  expect(MAP_ATTRIBUTION).toMatch(/OpenStreetMap/);
  expect(MAP_ATTRIBUTION).toMatch(/Protomaps/);
});

it("can hide Nepali names if they don't draw well", () => {
  const style = buildMapStyle({ theme: "dark", origin: "http://x", nepaliLabels: false });
  expect(JSON.stringify(style.layers)).not.toContain('"literal",true');
  expect(style.sprite).toBe("http://x/map/sprites/v4/dark");
});

it("tells people what to do when the basemap file is not there", () => {
  expect(basemapMessage("ok", "/map/x.pmtiles")).toBeNull();
  expect(basemapMessage("checking", "/map/x.pmtiles")).toBeNull();
  expect(basemapMessage("missing", "https://maps.example/k.pmtiles")).toMatch(/not found \(https:\/\/maps\.example\/k\.pmtiles\).*NEXT_PUBLIC_MAP_PMTILES_URL/);
  expect(basemapMessage("unreachable", "https://maps.example/k.pmtiles")).toMatch(/CORS/);
});
