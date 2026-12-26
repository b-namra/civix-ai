"use client";

import { useEffect, useRef, useState } from "react";
import { type GeoJSONSource, type Map as MapLibreMap } from "maplibre-gl";
import { VALLEY_CENTER } from "@/features/map/style";
import { basemapMessage, checkTiles, createCivixMap, type TilesState } from "@/features/map/engine";
import { buildMapStyle, type MapTheme } from "@/features/map/style";
import type { Overview } from "@/lib/api/overview";
import { boxIsStreetLevel, pinsToFeatures, type Box, type PublicPin } from "@/lib/api/public-incidents";
import { closuresToFeatures, heatCellsToFeatures, ROAD_COLOURS } from "./overview-model";

export interface MapFocus { bounds?: [number, number, number, number]; center?: [number, number]; zoom?: number; nonce: number }
export interface TappedRoad { name: string | null; status: string }
const EMPTY: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: [] };

function install(map: MapLibreMap) {
  for (const id of ["heat", "roads", "closures", "pins"]) if (!map.getSource(id)) map.addSource(id, { type: "geojson", data: EMPTY });
  map.addLayer({ id: "heat-fill", type: "fill", source: "heat", paint: { "fill-color": ["interpolate", ["linear"], ["get", "intensity"], 0, "#ffd166", 0.5, "#f77f00", 1, "#c1121f"], "fill-opacity": 0.5 } });
  map.addLayer({ id: "heat-line", type: "line", source: "heat", paint: { "line-color": "#c1121f", "line-opacity": 0.35, "line-width": 1 } });
  map.addLayer({ id: "closures-line", type: "line", source: "closures", layout: { "line-cap": "round" }, paint: { "line-color": "#d92d3a", "line-width": ["interpolate", ["linear"], ["zoom"], 10, 3, 16, 8], "line-dasharray": [1.5, 1.2], "line-opacity": 0.9 } });
  map.addLayer({ id: "roads-casing", type: "line", source: "roads", layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": "#ffffff", "line-width": ["interpolate", ["linear"], ["zoom"], 10, 5, 16, 12] } });
  const colour: unknown[] = ["match", ["get", "status"]];
  for (const [status, c] of Object.entries(ROAD_COLOURS)) colour.push(status, c);
  colour.push("#d19a00");
  map.addLayer({ id: "roads-line", type: "line", source: "roads", layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": colour as never, "line-width": ["interpolate", ["linear"], ["zoom"], 10, 3, 16, 8] } });
  map.addLayer({ id: "pins-halo", type: "circle", source: "pins", paint: { "circle-radius": 14, "circle-color": "#ffffff", "circle-opacity": 0.9 } });
  map.addLayer({ id: "pins-dot", type: "circle", source: "pins", paint: { "circle-radius": 9, "circle-color": ["get", "colour"], "circle-stroke-width": 2, "circle-stroke-color": "#1b2a33" } });
}

/** The valley map of the overview: reports heat cells, roads that are not OK, scheduled closures. */
export function OverviewMap({ overview, showHeat, showRoads, focus, onTapRoad, pins = [], onView, onPickPin, theme = "light" }: {
  /** Light or dark base map. */
  theme?: MapTheme;
  overview: Overview | undefined; showHeat: boolean; showRoads: boolean; focus?: MapFocus; onTapRoad: (road: TappedRoad | null) => void;
  /** Single problems, shown once the map is zoomed in to street level. */
  pins?: PublicPin[];
  /** The box in view when it is small enough for single problems, else null. */
  onView?: (box: Box | null) => void;
  onPickPin?: (id: string) => void;
}) {
  const host = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const tap = useRef(onTapRoad);
  const themeRef = useRef(theme);
  // Switching light/dark swaps the base style; our layers are added again on style.load.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || themeRef.current === theme) return;
    themeRef.current = theme;
    map.setStyle(buildMapStyle({ theme, origin: window.location.origin }), { diff: false });
  }, [theme]);
  const handlers = useRef({ onView, onPickPin });
  const [ready, setReady] = useState(0);
  const [tiles, setTiles] = useState<TilesState>("checking");
  const [failed, setFailed] = useState(false);
  useEffect(() => { tap.current = onTapRoad; handlers.current = { onView, onPickPin }; });

  useEffect(() => {
    if (!host.current) return;
    let map: MapLibreMap;
    try { map = createCivixMap(host.current, { theme: themeRef.current, center: VALLEY_CENTER, zoom: 11.6 }); }
    catch { queueMicrotask(() => setFailed(true)); return; }
    mapRef.current = map;
    if (process.env.NODE_ENV !== "production") (window as unknown as { __civixMap?: MapLibreMap }).__civixMap = map;
    map.on("style.load", () => { if (!map.getLayer("heat-fill")) install(map); setReady((n) => n + 1); });
    const reportView = () => {
      const b = map.getBounds();
      const box: Box = [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()];
      handlers.current.onView?.(boxIsStreetLevel(box) ? box : null);
    };
    map.on("moveend", reportView);
    map.on("load", reportView);
    map.on("click", (event) => {
      const { x, y } = event.point;
      const around: [[number, number], [number, number]] = [[x - 14, y - 14], [x + 14, y + 14]];
      // A pin first, then a road, then a heat square (which zooms in to its streets).
      const pin = map.getLayer("pins-dot") ? map.queryRenderedFeatures(around, { layers: ["pins-dot"] })[0] : undefined;
      if (pin) { handlers.current.onPickPin?.(String(pin.properties?.id)); return; }
      const hit = map.getLayer("roads-line") ? map.queryRenderedFeatures([[x - 12, y - 12], [x + 12, y + 12]], { layers: ["roads-line"] })[0] : undefined;
      tap.current(hit ? { name: (hit.properties?.name as string) || null, status: String(hit.properties?.status) } : null);
      if (hit) return;
      const cell = map.getLayer("heat-fill") ? map.queryRenderedFeatures(event.point, { layers: ["heat-fill"] })[0] : undefined;
      if (cell && map.getZoom() < 15.2) {
        const ring = (cell.geometry as GeoJSON.Polygon).coordinates[0];
        const lons = ring.map((p) => p[0]), lats = ring.map((p) => p[1]);
        map.fitBounds([[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]], { padding: 40, maxZoom: 16.5, duration: 900 });
      }
    });
    map.on("mousemove", "heat-fill", () => { map.getCanvas().style.cursor = "pointer"; });
    map.on("mouseleave", "heat-fill", () => { map.getCanvas().style.cursor = ""; });
    void checkTiles().then(setTiles);
    return () => { map.remove(); mapRef.current = null; };
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready || !map.getSource("heat")) return;
    (map.getSource("heat") as GeoJSONSource).setData(overview ? heatCellsToFeatures(overview.heatmap.cells) : EMPTY);
    (map.getSource("roads") as GeoJSONSource).setData(overview?.roads.layer ?? EMPTY);
    (map.getSource("closures") as GeoJSONSource).setData(overview ? closuresToFeatures(overview.warnings.scheduled_closures.items) : EMPTY);
  }, [ready, overview]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready || !map.getSource("pins")) return;
    (map.getSource("pins") as GeoJSONSource).setData(pinsToFeatures(pins));
  }, [ready, pins]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready || !map.getLayer("heat-fill")) return;
    const set = (ids: string[], on: boolean) => ids.forEach((id) => map.setLayoutProperty(id, "visibility", on ? "visible" : "none"));
    set(["heat-fill", "heat-line"], showHeat);
    set(["roads-casing", "roads-line", "closures-line"], showRoads);
  }, [ready, showHeat, showRoads]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !focus) return;
    if (focus.bounds) map.fitBounds([[focus.bounds[0], focus.bounds[1]], [focus.bounds[2], focus.bounds[3]]], { padding: 70, maxZoom: 16, duration: 900 });
    else if (focus.center) map.easeTo({ center: focus.center, zoom: focus.zoom ?? 14, duration: 900 });
  }, [focus]);

  const message = failed ? "The map picture can't load in this browser. The numbers and lists still work." : basemapMessage(tiles);
  return <div className="relative h-full w-full">
    <div ref={host} className="absolute inset-0" style={{ position: "absolute", inset: 0 }} data-testid="overview-map" />
    {message && <p role="status" className="absolute bottom-3 left-3 right-16 z-10 rounded-xl bg-amber-50 px-3 py-2 text-xs text-amber-900 shadow">{message}</p>}
  </div>;
}
