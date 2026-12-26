import { DARK, LIGHT, layers, type Flavor } from "@protomaps/basemaps";
import type { ExpressionSpecification, LayerSpecification, StyleSpecification } from "maplibre-gl";

export type MapTheme = "light" | "dark";

/** Where the self-hosted map files are served from (all under frontend/public/map). */
export const MAP_ASSETS = "/map";

/** Follow the phone or computer's light or dark setting. */
export function preferredTheme(): MapTheme {
  if (typeof window === "undefined" || !window.matchMedia) return "light";
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}
export const PMTILES_PATH = process.env.NEXT_PUBLIC_MAP_PMTILES_URL ?? `${MAP_ASSETS}/kathmandu.pmtiles`;
/** Nepali-only names are drawn with Protomaps' pre-shaped Devanagari glyphs. Set to "off" to hide them. */
export const NEPALI_LABELS = (process.env.NEXT_PUBLIC_MAP_NEPALI_LABELS ?? "on") !== "off";
/** Kathmandu Valley: the box the vector tiles were cut to. [west, south, east, north] */
export const VALLEY_BOUNDS: [number, number, number, number] = [85.18, 27.57, 85.56, 27.83];
export const VALLEY_CENTER: [number, number] = [85.324, 27.7];
export const MAP_ATTRIBUTION = '<a href="https://protomaps.com" target="_blank" rel="noopener">Protomaps</a> © <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors';

const SOURCE = "protomaps";
const DEVANAGARI_FONT = "Noto Sans Devanagari Regular v1";

/** Muted background, clean white roads, clear labels: a calm base for route lines on top. */
const CIVIX_LIGHT: Flavor = {
  ...LIGHT,
  background: "#eef0ec",
  earth: "#f3f3ef",
  park_a: "#dcebd6", park_b: "#d4e7cc",
  wood_a: "#d8e6cf", wood_b: "#cfe0c4",
  scrub_a: "#e1eadb", scrub_b: "#dbe6d3",
  hospital: "#f6e3e3", school: "#ece8f2", industrial: "#ebe9e4", pedestrian: "#efede8",
  water: "#b8d5e8",
  buildings: "#dedbd3",
  other: "#ffffff", minor_service: "#ffffff", minor_a: "#ffffff", minor_b: "#ffffff",
  link: "#ffffff", major: "#ffffff", highway: "#fde9a8",
  minor_casing: "#dcdcd4", minor_service_casing: "#e2e2da", link_casing: "#d3d1c8",
  major_casing_early: "#d3d1c8", major_casing_late: "#cfcdc3",
  highway_casing_early: "#e3c77d", highway_casing_late: "#e3c77d",
  bridges_major: "#ffffff", bridges_minor: "#ffffff", bridges_highway: "#fde9a8",
  roads_label_minor: "#6b7175", roads_label_minor_halo: "#ffffff",
  roads_label_major: "#4a5155", roads_label_major_halo: "#ffffff",
  subplace_label: "#7b7f83", city_label: "#3b4044",
};

const CIVIX_DARK: Flavor = {
  ...DARK,
  background: "#12171c",
  earth: "#161c21",
  park_a: "#1a2620", park_b: "#1b2a22",
  wood_a: "#1a2620", wood_b: "#1b2a22",
  water: "#0f2a3a",
  buildings: "#232b31",
  other: "#2a333a", minor_service: "#2a333a", minor_a: "#2c353c", minor_b: "#323c44",
  link: "#3a454e", major: "#404c56", highway: "#5a5236",
  minor_casing: "#161c21", major_casing_early: "#161c21", major_casing_late: "#161c21",
  roads_label_minor: "#8b969e", roads_label_minor_halo: "#12171c",
  roads_label_major: "#b3bdc4", roads_label_major_halo: "#12171c",
  subplace_label: "#7f8a92", city_label: "#d0d7dc",
  // Place labels (the airport, hospitals, parks) light enough to read on the dark map.
  pois: { ...DARK.pois, blue: "#8cc8e6", green: "#7ddca4", lapis: "#9db8ff", pink: "#f0a3c8", red: "#ff9a9a", slategray: "#b8c2cc", tangerine: "#ffb870", turquoise: "#7fe0e0" },
};

/**
 * English name, else a Latin-script local name, else the Nepali name.
 *
 * MapLibre can't shape Devanagari (no HarfBuzz), so a plain `name` in Nepali
 * would draw with broken conjuncts and misplaced vowel signs. Protomaps tiles
 * carry those names pre-shaped in `pgf:name`, drawn with a matching glyph set;
 * that is what we use. With Nepali labels off, a name with no English or Latin
 * form is simply not drawn.
 */
export function labelExpression(nepali: boolean, regular = "Noto Sans Regular"): ExpressionSpecification {
  const nepaliName: ExpressionSpecification = ["format", ["coalesce", ["get", "pgf:name"], ["get", "name"]], { "text-font": ["literal", [DEVANAGARI_FONT]] }];
  return ["case",
    ["has", "name:en"], ["format", ["get", "name:en"], { "text-font": ["literal", [regular]] }],
    ["!", ["has", "script"]], ["format", ["coalesce", ["get", "name"], ""], { "text-font": ["literal", [regular]] }],
    ["all", ["==", ["get", "script"], "Devanagari"], ["literal", nepali]], nepaliName,
    ["format", "", {}],
  ] as ExpressionSpecification;
}

/** Buildings become 3D from zoom 15. OSM height is used when mapped; otherwise a modest 6 m. */
function buildingLayers(flavor: Flavor, theme: MapTheme): LayerSpecification[] {
  const height: ExpressionSpecification = ["coalesce", ["get", "height"], 6];
  return [
    { id: "buildings", type: "fill", source: SOURCE, "source-layer": "buildings", maxzoom: 15.5, filter: ["in", ["get", "kind"], ["literal", ["building", "building_part"]]], paint: { "fill-color": flavor.buildings, "fill-opacity": ["interpolate", ["linear"], ["zoom"], 13, 0, 14, 0.7, 15.5, 0] } },
    { id: "buildings-3d", type: "fill-extrusion", source: SOURCE, "source-layer": "buildings", minzoom: 15, filter: ["in", ["get", "kind"], ["literal", ["building", "building_part"]]], paint: {
      "fill-extrusion-color": theme === "dark" ? "#2a333a" : "#e2ded5",
      "fill-extrusion-height": ["interpolate", ["linear"], ["zoom"], 15, 0, 16, height],
      "fill-extrusion-base": ["coalesce", ["get", "min_height"], 0],
      "fill-extrusion-opacity": 0.85,
    } },
  ];
}

export function buildMapStyle(options: { theme: MapTheme; origin: string; pmtilesUrl?: string; nepaliLabels?: boolean }): StyleSpecification {
  const { theme, origin } = options;
  const flavor = theme === "dark" ? CIVIX_DARK : CIVIX_LIGHT;
  const nepali = options.nepaliLabels ?? NEPALI_LABELS;
  const tiles = new URL(options.pmtilesUrl ?? PMTILES_PATH, origin).toString();
  const label = labelExpression(nepali, flavor.regular);
  const base = layers(SOURCE, flavor, { lang: "en" }).flatMap((layer): LayerSpecification[] => {
    if (layer.id === "buildings") return buildingLayers(flavor, theme);
    if (layer.type !== "symbol" || !layer.layout?.["text-field"]) return [layer];
    // Keep house numbers and road shields as they are; every name gets our English-first rule.
    if (layer.id === "address_label" || layer.id === "roads_shields") return [layer];
    return [{ ...layer, layout: { ...layer.layout, "text-field": label } } as LayerSpecification];
  });
  return {
    version: 8,
    glyphs: `${origin}${MAP_ASSETS}/fonts/{fontstack}/{range}.pbf`,
    sprite: `${origin}${MAP_ASSETS}/sprites/v4/${theme}`,
    sources: { [SOURCE]: { type: "vector", url: `pmtiles://${tiles}` } },
    layers: base,
  };
}

export type TilesState = "checking" | "ok" | "missing" | "unreachable";

/** What to tell the person when the basemap file is not usable, and what to do about it. */
export function basemapMessage(state: TilesState, url = PMTILES_PATH): string | null {
  if (state === "missing")
    return `The map background file was not found (${url}). Search and routes still work. Copy kathmandu.pmtiles to frontend/public/map/, or set NEXT_PUBLIC_MAP_PMTILES_URL to where it is hosted (docs/map-experience.md).`;
  if (state === "unreachable")
    return `The map background could not be loaded from ${url}. If it is hosted on another site, that site must allow this one (CORS, and Range requests). Search and routes still work.`;
  return null;
}
