"use client";

import { useEffect, useRef } from "react";
import maplibregl, { type GeoJSONSource, type Map as MapLibreMap } from "maplibre-gl";
import type { Coordinate, RiskGrid, RouteComparison, RoutingContext } from "@/types/routing";
import { createCivixMap } from "@/features/map/engine";

type Props = {
  context?: RoutingContext; grid?: RiskGrid; routes?: RouteComparison; showGrid: boolean; showRoads: boolean; navigationPoint?: number[]; onPick: (point: Coordinate) => void;
  /** Live mode: one planned route line and the clicked start and destination. */
  liveRoute?: number[][]; origin?: Coordinate; destination?: Coordinate;
  /** The current route can't be driven any more: draw it red and dashed, never as usable. */
  liveBlocked?: boolean;
  /** A suggested new route, shown next to the current one until the traveller decides. */
  proposedRoute?: number[][];
  /** Official road updates as lines with `kind` and `status` properties. */
  closures?: GeoJSON.FeatureCollection;
  /** Stretches an official has selected but not saved yet. */
  selection?: GeoJSON.FeatureCollection;
  /** Points an official clicked while selecting. */
  pins?: Coordinate[];
  /** Start and end of a part-selection as markers staff can drag. Replaces the plain pins. */
  handles?: Array<{ at: Coordinate; label: string; name: string }>;
  onHandleDrag?: (index: number, at: Coordinate) => void;
  /** Arrows on the road staff can click to choose a direction (one-way). */
  arrows?: Array<{ at: Coordinate; bearing: number; label: string; active: boolean; onClick: () => void }>;
  /** Raster tiles of satellite imagery (a URL template), and whether to show them. */
  satelliteUrl?: string; showSatellite?: boolean;
  /** Move the map here. A new `nonce` moves it again. */
  flyTo?: { at: Coordinate; zoom: number; nonce: number };
  ariaLabel?: string;
  /** Draw on the self-hosted Kathmandu vector tiles (light style) instead of the old raster tiles. */
  vectorTiles?: boolean;
};
const empty = (): GeoJSON.FeatureCollection => ({ type: "FeatureCollection", features: [] });

export function RoutingMap({ context, grid, routes, showGrid, showRoads, navigationPoint, onPick, liveRoute, origin, destination, liveBlocked = false, proposedRoute, closures, selection, pins, handles, onHandleDrag, arrows, satelliteUrl, showSatellite = false, flyTo, ariaLabel = "Kathmandu routing map", vectorTiles = false }: Props) {
  const host = useRef<HTMLDivElement>(null); const mapRef = useRef<MapLibreMap | null>(null); const pickRef = useRef(onPick);
  useEffect(() => { pickRef.current = onPick; }, [onPick]);
  useEffect(() => {
    if (!host.current || mapRef.current) return;
    const map = vectorTiles
      ? createCivixMap(host.current, { theme: "light", center: [85.305, 27.691], zoom: 13 })
      : new maplibregl.Map({ container: host.current, center: [85.305, 27.691], zoom: 13, attributionControl: false, style: { version: 8, sources: { osm: { type: "raster", tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"], tileSize: 256, attribution: "© OpenStreetMap contributors" } }, layers: [{ id: "osm", type: "raster", source: "osm", paint: { "raster-saturation": -0.75, "raster-brightness-max": .45, "raster-contrast": .25 } }] } });
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");
    if (!vectorTiles) map.addControl(new maplibregl.AttributionControl({ compact: true }), "bottom-left");
    map.on("click", (event) => pickRef.current({ lat: event.lngLat.lat, lon: event.lngLat.lng }));
    map.on("load", () => {
      if (satelliteUrl) {
        map.addSource("satellite", { type: "raster", tiles: [satelliteUrl], tileSize: 256, maxzoom: 19, attribution: "Imagery by the map provider" });
        map.addLayer({ id: "satellite-raster", type: "raster", source: "satellite", layout: { visibility: "none" } });
      }
      map.addSource("risk", { type: "geojson", data: empty() }); map.addLayer({ id: "risk-fill", type: "fill", source: "risk", paint: { "fill-color": ["interpolate", ["linear"], ["get", "risk_score"], 0, "#35c79a", .5, "#e6aa48", 1, "#ef5350"], "fill-opacity": .38, "fill-outline-color": "#d8e3ea" } });
      map.addSource("roads", { type: "geojson", data: empty() }); map.addLayer({ id: "roads-line", type: "line", source: "roads", paint: { "line-color": ["interpolate", ["linear"], ["get", "risk"], 0, "#4fd1c5", .5, "#f7b955", 1, "#ff5c68"], "line-width": 4, "line-opacity": .85 } });
      map.addSource("fastest", { type: "geojson", data: empty() }); map.addLayer({ id: "fastest-line", type: "line", source: "fastest", paint: { "line-color": "#e8edf1", "line-width": 7, "line-opacity": .7, "line-dasharray": [1.5, 1.5] } });
      map.addSource("safest", { type: "geojson", data: empty() }); map.addLayer({ id: "safest-line", type: "line", source: "safest", paint: { "line-color": "#39c8d7", "line-width": 6, "line-opacity": .95 } });
      map.addSource("closures", { type: "geojson", data: empty() }); map.addLayer({ id: "closures-line", type: "line", source: "closures", layout: { "line-cap": "round" }, paint: { "line-color": ["match", ["get", "kind"], "CLOSED", "#ff3b4e", "SLOW", "#f7b955", "#ff8a3d"], "line-width": 7, "line-opacity": ["match", ["get", "status"], "ACTIVE", 0.95, 0.45] } });
      map.addSource("selection", { type: "geojson", data: empty() }); map.addLayer({ id: "selection-line", type: "line", source: "selection", layout: { "line-cap": "round" }, paint: { "line-color": "#e879f9", "line-width": 9, "line-opacity": 0.9 } });
      map.addSource("proposed", { type: "geojson", data: empty() }); map.addLayer({ id: "proposed-line", type: "line", source: "proposed", layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": "#35c79a", "line-width": 6, "line-opacity": 0.95 } });
      map.addSource("live", { type: "geojson", data: empty() }); map.addLayer({ id: "live-line", type: "line", source: "live", layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": "#39c8d7", "line-width": 6, "line-opacity": .95 } });
      map.addSource("ends", { type: "geojson", data: empty() }); map.addLayer({ id: "ends-point", type: "circle", source: "ends", paint: { "circle-radius": 7, "circle-color": ["match", ["get", "role"], "origin", "#35c79a", "#ff5c68"], "circle-stroke-color": "#ffffff", "circle-stroke-width": 2 } });
      map.addSource("pins", { type: "geojson", data: empty() }); map.addLayer({ id: "pins-point", type: "circle", source: "pins", paint: { "circle-radius": 6, "circle-color": "#e879f9", "circle-stroke-color": "#ffffff", "circle-stroke-width": 2 } });
      map.addSource("nav", { type: "geojson", data: empty() }); map.addLayer({ id: "nav-point", type: "circle", source: "nav", paint: { "circle-radius": 7, "circle-color": "#ffffff", "circle-stroke-color": "#39c8d7", "circle-stroke-width": 4 } });
    });
    mapRef.current = map;
    // Lets the browser checks find roads on screen. Not in production builds.
    if (process.env.NODE_ENV !== "production") (window as unknown as { __civixMap?: typeof map }).__civixMap = map;
    return () => { map.remove(); mapRef.current = null; };
    // The map is made once; switching tile sources later would mean making a new map.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    const map = mapRef.current; if (!map) return;
    const update = () => {
      if (!map.getSource("risk")) return;
      (map.getSource("risk") as GeoJSONSource).setData(grid ?? empty()); (map.getSource("roads") as GeoJSONSource).setData(context?.roads ?? empty());
      const feature = (coordinates?: number[][]): GeoJSON.FeatureCollection => ({ type: "FeatureCollection", features: coordinates ? [{ type: "Feature", properties: {}, geometry: { type: "LineString", coordinates } }] : [] });
      (map.getSource("fastest") as GeoJSONSource).setData(feature(routes?.fastest.geometry.coordinates)); (map.getSource("safest") as GeoJSONSource).setData(feature(routes?.safest.geometry.coordinates));
      (map.getSource("live") as GeoJSONSource).setData(feature(liveRoute));
      map.setPaintProperty("live-line", "line-color", liveBlocked ? "#ff3b4e" : "#39c8d7");
      map.setPaintProperty("live-line", "line-dasharray", liveBlocked ? [1, 1.5] : [1, 0]);
      (map.getSource("proposed") as GeoJSONSource).setData(feature(proposedRoute));
      (map.getSource("closures") as GeoJSONSource).setData(closures ?? empty());
      (map.getSource("selection") as GeoJSONSource).setData(selection ?? empty());
      (map.getSource("pins") as GeoJSONSource).setData({ type: "FeatureCollection", features: (handles ? [] : pins ?? []).map((p) => ({ type: "Feature", properties: {}, geometry: { type: "Point", coordinates: [p.lon, p.lat] } })) });
      const point = (role: string, at?: Coordinate): GeoJSON.Feature[] => at ? [{ type: "Feature", properties: { role }, geometry: { type: "Point", coordinates: [at.lon, at.lat] } }] : [];
      (map.getSource("ends") as GeoJSONSource).setData({ type: "FeatureCollection", features: [...point("origin", origin), ...point("destination", destination)] });
      (map.getSource("nav") as GeoJSONSource).setData({ type: "FeatureCollection", features: navigationPoint ? [{ type: "Feature", properties: {}, geometry: { type: "Point", coordinates: navigationPoint } }] : [] });
      map.setLayoutProperty("risk-fill", "visibility", showGrid ? "visible" : "none"); map.setLayoutProperty("roads-line", "visibility", showRoads ? "visible" : "none");
    };
    if (map.isStyleLoaded()) update(); else map.once("load", update);
    return () => { map.off("load", update); };
  }, [context, grid, routes, showGrid, showRoads, navigationPoint, liveRoute, origin, destination, liveBlocked, proposedRoute, closures, selection, pins, handles]);
  useEffect(() => {
    const map = mapRef.current; if (!map) return;
    const apply = () => { if (map.getLayer("satellite-raster")) map.setLayoutProperty("satellite-raster", "visibility", showSatellite ? "visible" : "none"); };
    if (map.isStyleLoaded()) apply(); else map.once("load", apply);
  }, [showSatellite]);
  useEffect(() => { const map = mapRef.current; if (map && flyTo) map.easeTo({ center: [flyTo.at.lon, flyTo.at.lat], zoom: flyTo.zoom, duration: 400 }); }, [flyTo]);
  // Draggable ends of a part-selection.
  const dragRef = useRef(onHandleDrag);
  useEffect(() => { dragRef.current = onHandleDrag; }, [onHandleDrag]);
  useEffect(() => {
    const map = mapRef.current; if (!map || !handles) return;
    const markers = handles.map((handle, index) => {
      const el = document.createElement("button");
      el.type = "button"; el.textContent = handle.label; el.setAttribute("aria-label", handle.name); el.dataset.handle = String(index);
      el.style.cssText = "width:28px;height:28px;border-radius:14px;border:2px solid #fff;background:#111;color:#fff;font:600 13px sans-serif;cursor:grab;box-shadow:0 1px 4px rgba(0,0,0,.5)";
      el.addEventListener("click", (event) => event.stopPropagation());
      const marker = new maplibregl.Marker({ element: el, draggable: true }).setLngLat([handle.at.lon, handle.at.lat]).addTo(map);
      marker.on("dragend", () => { const at = marker.getLngLat(); dragRef.current?.(index, { lat: at.lat, lon: at.lng }); });
      return marker;
    });
    return () => markers.forEach((marker) => marker.remove());
  }, [handles]);
  // Direction arrows for a one-way choice.
  useEffect(() => {
    const map = mapRef.current; if (!map || !arrows) return;
    const markers = arrows.map((arrow) => {
      const el = document.createElement("button");
      el.type = "button"; el.setAttribute("aria-label", arrow.label); el.setAttribute("aria-pressed", String(arrow.active)); el.dataset.arrow = arrow.label;
      el.style.cssText = `width:34px;height:34px;border-radius:17px;border:2px solid #fff;background:${arrow.active ? "#111" : "#6b6b6b"};color:#fff;font:700 18px sans-serif;line-height:1;cursor:pointer;transform:rotate(${arrow.bearing - 90}deg);box-shadow:0 1px 4px rgba(0,0,0,.5)`;
      el.textContent = "➤";
      el.addEventListener("click", (event) => { event.stopPropagation(); arrow.onClick(); });
      return new maplibregl.Marker({ element: el, rotationAlignment: "map" }).setLngLat([arrow.at.lon, arrow.at.lat]).addTo(map);
    });
    return () => markers.forEach((marker) => marker.remove());
  }, [arrows]);
  return <div ref={host} aria-label={ariaLabel} className="absolute inset-0" style={{ position: "absolute", inset: 0 }} />;
}
