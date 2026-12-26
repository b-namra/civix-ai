"use client";

import { useEffect, useRef, useState } from "react";
import maplibregl, { type GeoJSONSource, type Map as MapLibreMap, type Marker } from "maplibre-gl";
import { buildMapStyle, VALLEY_CENTER, type MapTheme } from "@/features/map/style";
import { basemapMessage, checkTiles, createCivixMap, type TilesState } from "@/features/map/engine";
import type { Coordinate } from "@/types/routing";

export interface MapRoute { id: string; coordinates: number[][]; selected: boolean; label?: string; blocked?: boolean }
export interface MapClosure { id: string; at: [number, number]; label: string; planned: boolean; tone?: "CLOSED" | "CAUTION" | "FLOOD" }
export interface UserDot { lat: number; lon: number; heading: number | null; accuracy?: number; estimated?: boolean }
export type CameraMode = "free" | "overview" | "follow";

export interface RideMapProps {
  theme: MapTheme;
  routes: MapRoute[];
  proposed?: number[][];
  closureLines?: GeoJSON.FeatureCollection;
  /** Every road that is not OK, from GET /overview, coloured by status. */
  statusLines?: GeoJSON.FeatureCollection;
  closures: MapClosure[];
  origin?: Coordinate;
  destination?: Coordinate;
  user?: UserDot;
  camera: CameraMode;
  /** Space covered by the sheet or side panel, so the camera keeps the route in view. */
  inset: { bottom: number; left: number };
  /** Bumped by the recenter button. */
  recenter: number;
  pick: boolean;
  onPickMove?: (center: Coordinate) => void;
  onSelectRoute?: (id: string) => void;
  /** Show the coloured official road updates. On by default. */
  showRoadStatus?: boolean;
  /** The person tapped a coloured road update. */
  onTapUpdate?: (id: string) => void;
  /** The person tapped a road from the network-wide status layer. */
  onTapStatusRoad?: (road: { id: string; name: string | null }) => void;
  /** The person tapped the chosen route, at this point. */
  onTapRoute?: (at: [number, number]) => void;
  /** The person tapped empty map. */
  onTapEmpty?: () => void;
}

const EMPTY: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: [] };
const line = (coordinates: number[][], properties: Record<string, unknown>): GeoJSON.Feature => ({ type: "Feature", properties, geometry: { type: "LineString", coordinates } });

/** Route and closure layers that go on top of whichever base style is showing. */
function addOverlays(map: MapLibreMap, theme: MapTheme) {
  const dark = theme === "dark";
  map.addSource("closure-lines", { type: "geojson", data: EMPTY });
  map.addSource("status-lines", { type: "geojson", data: EMPTY });
  map.addSource("routes", { type: "geojson", data: EMPTY });
  map.addSource("proposed", { type: "geojson", data: EMPTY });
  map.addLayer({ id: "status-lines", type: "line", source: "status-lines", layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": ["match", ["get", "status"], "CLOSED", "#d92d3a", "LIKELY_BLOCKED", "#e8590c", "FLOOD_PRONE", "#1c7ed6", "#d19a00"], "line-width": ["interpolate", ["linear"], ["zoom"], 11, 3, 16, 8], "line-opacity": 0.9 } });
  map.addLayer({ id: "closure-lines", type: "line", source: "closure-lines", layout: { "line-cap": "round" }, paint: { "line-color": ["match", ["get", "tone"], "CLOSED", "#d92d3a", "FLOOD", "#1c7ed6", "LIKELY_BLOCKED", "#e8590c", "#d19a00"], "line-width": ["interpolate", ["linear"], ["zoom"], 11, 3, 16, 8], "line-opacity": ["case", ["==", ["get", "status"], "PLANNED"], 0.6, 0.95] } });
  // Unselected routes sit underneath in grey; the chosen one is thick and blue with an outline.
  map.addLayer({ id: "route-alt", type: "line", source: "routes", filter: ["!", ["get", "selected"]], layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": dark ? "#6b6b6b" : "#a3a3a3", "line-width": ["interpolate", ["linear"], ["zoom"], 11, 4, 16, 9], "line-opacity": 0.9 } });
  map.addLayer({ id: "route-casing", type: "line", source: "routes", filter: ["get", "selected"], layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": dark ? "#000000" : "#ffffff", "line-width": ["interpolate", ["linear"], ["zoom"], 11, 7, 16, 15] } });
  map.addLayer({ id: "route-line", type: "line", source: "routes", filter: ["get", "selected"], layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": ["case", ["get", "blocked"], "#d92d3a", dark ? "#f2f2f2" : "#111111"], "line-width": ["interpolate", ["linear"], ["zoom"], 11, 4, 16, 9] } });
  map.addLayer({ id: "proposed-casing", type: "line", source: "proposed", layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": dark ? "#0b1a2a" : "#ffffff", "line-width": ["interpolate", ["linear"], ["zoom"], 11, 7, 16, 14] } });
  map.addLayer({ id: "proposed-line", type: "line", source: "proposed", layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": dark ? "#bdbdbd" : "#404040", "line-width": ["interpolate", ["linear"], ["zoom"], 11, 4, 16, 8], "line-dasharray": [2, 1] } });
}

function markerEl(className: string, label: string, html = ""): HTMLElement {
  const el = document.createElement("div");
  el.className = className;
  el.setAttribute("role", "img");
  el.setAttribute("aria-label", label);
  el.innerHTML = html;
  return el;
}

const CLOSURE_ICON = '<svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true"><rect x="5" y="10" width="14" height="4" rx="1.5" fill="#fff"/></svg>';

/**
 * The full-screen map. Lines are map layers, so they follow the 3D camera; the
 * location dot, start, end and closure icons are HTML markers, so they survive a
 * light or dark style change without being added again.
 */
export function RideMap(props: RideMapProps) {
  const container = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const latest = useRef(props);
  const markers = useRef<{ user?: Marker; origin?: Marker; destination?: Marker; closures: Marker[] }>({ closures: [] });
  const [tiles, setTiles] = useState<TilesState>("checking");
  const [failed, setFailed] = useState<string>();
  const [ready, setReady] = useState(0);
  const themeRef = useRef(props.theme);
  useEffect(() => { latest.current = props; });

  // Create the map once.
  useEffect(() => {
    if (!container.current) return;
    let map: MapLibreMap;
    try {
      map = createCivixMap(container.current, { theme: themeRef.current, center: VALLEY_CENTER, zoom: 12.5 });
    } catch (exc) {
      // Usually no WebGL. Routing still works; only the picture is missing.
      queueMicrotask(() => setFailed(exc instanceof Error ? exc.message : "The map can't start in this browser."));
      return;
    }
    mapRef.current = map;
    // Lets the browser tests and screenshots find roads on screen. Not in production builds.
    if (process.env.NODE_ENV !== "production") (window as unknown as { __civixMap?: MapLibreMap }).__civixMap = map;
    const install = () => {
      if (!map.getSource("routes")) addOverlays(map, themeRef.current);
      setReady((n) => n + 1);
    };
    map.on("style.load", install);
    // One click handler for everything tappable. A finger is wider than a line, so look in a small box.
    map.on("click", (event) => {
      const { x, y } = event.point;
      const layers = ["closure-lines", "status-lines", "route-alt", "route-line"].filter((id) => map.getLayer(id));
      const hits = layers.length ? map.queryRenderedFeatures([[x - 14, y - 14], [x + 14, y + 14]], { layers }) : [];
      const on = (id: string) => hits.find((f) => f.layer.id === id);
      const alt = on("route-alt");
      const here = on("route-line");
      const update = on("closure-lines");
      const status = on("status-lines");
      if (alt && typeof alt.properties?.id === "string") latest.current.onSelectRoute?.(alt.properties.id);
      else if (update && typeof update.properties?.id === "string") latest.current.onTapUpdate?.(update.properties.id);
      else if (status && typeof status.properties?.road_stretch_id === "string") latest.current.onTapStatusRoad?.({ id: status.properties.road_stretch_id, name: (status.properties.name as string) || null });
      else if (here) latest.current.onTapRoute?.([event.lngLat.lng, event.lngLat.lat]);
      else latest.current.onTapEmpty?.();
    });
    map.on("mousemove", (event) => {
      const { x, y } = event.point;
      const layers = ["closure-lines", "status-lines", "route-alt", "route-line"].filter((id) => map.getLayer(id));
      const over = layers.length > 0 && map.queryRenderedFeatures([[x - 8, y - 8], [x + 8, y + 8]], { layers }).length > 0;
      map.getCanvas().style.cursor = over ? "pointer" : "";
    });
    map.on("moveend", () => {
      if (!latest.current.pick) return;
      const c = map.getCenter();
      latest.current.onPickMove?.({ lat: c.lat, lon: c.lng });
    });
    void checkTiles().then(setTiles);
    const current = markers.current;
    return () => {
      current.user?.remove(); current.origin?.remove(); current.destination?.remove(); current.closures.forEach((m) => m.remove());
      markers.current = { closures: [] };
      map.remove();
      mapRef.current = null;
    };
  }, []);

  // Light or dark: swap the base style, then put our layers back on top.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || themeRef.current === props.theme) return;
    themeRef.current = props.theme;
    map.setStyle(buildMapStyle({ theme: props.theme, origin: window.location.origin }), { diff: false });
  }, [props.theme]);

  // Route and closure lines.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready || !map.getSource("routes")) return;
    const ordered = [...props.routes].sort((a, b) => Number(a.selected) - Number(b.selected));
    (map.getSource("routes") as GeoJSONSource).setData({ type: "FeatureCollection", features: ordered.map((r) => line(r.coordinates, { id: r.id, selected: r.selected, blocked: !!r.blocked })) });
    (map.getSource("proposed") as GeoJSONSource).setData(props.proposed ? { type: "FeatureCollection", features: [line(props.proposed, {})] } : EMPTY);
    (map.getSource("closure-lines") as GeoJSONSource).setData(props.closureLines ?? EMPTY);
    (map.getSource("status-lines") as GeoJSONSource).setData(props.statusLines ?? EMPTY);
  }, [ready, props.routes, props.proposed, props.closureLines, props.statusLines]);

  // The road-status layer can be switched off.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready || !map.getLayer("closure-lines")) return;
    for (const id of ["closure-lines", "status-lines"]) map.setLayoutProperty(id, "visibility", props.showRoadStatus === false ? "none" : "visible");
  }, [ready, props.showRoadStatus]);

  // Start, end and closure icons.
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    const m = markers.current;
    const place = (key: "origin" | "destination", at: Coordinate | undefined, className: string, label: string) => {
      if (!at) { m[key]?.remove(); m[key] = undefined; return; }
      if (!m[key]) m[key] = new maplibregl.Marker({ element: markerEl(className, label), anchor: key === "destination" ? "bottom" : "center" }).setLngLat([at.lon, at.lat]).addTo(map);
      else m[key]!.setLngLat([at.lon, at.lat]);
    };
    place("origin", props.origin, "ride-marker ride-marker-start", "Start");
    place("destination", props.destination, "ride-marker ride-marker-end", "Destination");
  }, [props.origin, props.destination]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    markers.current.closures.forEach((marker) => marker.remove());
    markers.current.closures = props.closures.map((c) => new maplibregl.Marker({ element: markerEl(`ride-closure ride-closure-${c.tone ?? "CLOSED"}${c.planned ? " ride-closure-planned" : ""}`, c.label, CLOSURE_ICON) }).setLngLat(c.at).addTo(map));
  }, [props.closures]);

  // The location dot, with a cone for the direction of travel.
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    const m = markers.current;
    if (!props.user) { m.user?.remove(); m.user = undefined; return; }
    if (!m.user) {
      const el = markerEl("ride-user", "Your location", '<span class="ride-user-cone"></span><span class="ride-user-dot"></span>');
      m.user = new maplibregl.Marker({ element: el, rotationAlignment: "map", pitchAlignment: "map" }).setLngLat([props.user.lon, props.user.lat]).addTo(map);
    }
    m.user.setLngLat([props.user.lon, props.user.lat]);
    m.user.setRotation(props.user.heading ?? 0);
    m.user.getElement().classList.toggle("has-heading", props.user.heading !== null);
    m.user.getElement().classList.toggle("is-estimated", !!props.user.estimated);
  }, [props.user]);

  // Camera.
  const { camera, inset, user, routes, origin, destination, recenter } = props;
  const userKey = user ? `${user.lat.toFixed(5)},${user.lon.toFixed(5)},${Math.round(user.heading ?? 0)}` : "";
  const routeKey = routes.map((r) => `${r.id}:${r.selected}`).join("|");
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    const padding = { top: 90, bottom: inset.bottom + 30, left: inset.left + 30, right: 30 };
    if (camera === "follow" && user) {
      map.easeTo({ center: [user.lon, user.lat], bearing: user.heading ?? map.getBearing(), pitch: 55, zoom: Math.max(map.getZoom(), 16.5), padding: { ...padding, top: 200 }, duration: 900 });
      return;
    }
    if (camera === "overview") {
      const points = [...routes.flatMap((r) => r.coordinates), ...(origin ? [[origin.lon, origin.lat]] : []), ...(destination ? [[destination.lon, destination.lat]] : [])];
      if (points.length === 0) return;
      const bounds = points.reduce((b, p) => b.extend([p[0], p[1]]), new maplibregl.LngLatBounds([points[0][0], points[0][1]], [points[0][0], points[0][1]]));
      map.fitBounds(bounds, { padding, maxZoom: 16, pitch: 0, bearing: 0, duration: 800 });
    }
    // userKey and routeKey stand in for the arrays, so the camera moves only when they really change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [camera, userKey, routeKey, inset.bottom, inset.left]);

  // Entering pick mode: report where the pin already is.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !props.pick) return;
    const c = map.getCenter();
    latest.current.onPickMove?.({ lat: c.lat, lon: c.lng });
  }, [props.pick]);

  // The first time we learn where the traveller is, show them.
  const centred = useRef(false);
  useEffect(() => {
    const map = mapRef.current;
    if (!map || centred.current || !user || camera !== "free") return;
    centred.current = true;
    map.easeTo({ center: [user.lon, user.lat], zoom: Math.max(map.getZoom(), 15), duration: 800 });
  }, [user, camera]);

  // Recenter on the traveller.
  useEffect(() => {
    const map = mapRef.current;
    const at = latest.current.user;
    if (!map || !recenter || !at) return;
    map.easeTo({ center: [at.lon, at.lat], zoom: Math.max(map.getZoom(), 15.5), padding: { top: 90, bottom: latest.current.inset.bottom + 30, left: latest.current.inset.left + 30, right: 30 }, duration: 800 });
  }, [recenter]);

  return <div className="absolute inset-0">
    <div ref={container} className="absolute inset-0" style={{ position: "absolute", inset: 0 }} data-testid="ride-map" />
    {props.pick && <div className="pointer-events-none absolute left-1/2 top-1/2 z-10 -translate-x-1/2 -translate-y-full" aria-hidden="true">
      <div className="ride-pick-pin" />
    </div>}
    {(basemapMessage(tiles) || failed) && <p role="status" className="absolute bottom-24 left-3 right-3 z-10 rounded-xl bg-amber-50 px-3 py-2 text-center text-xs text-amber-900 shadow md:bottom-4 md:left-auto md:right-20 md:w-96">
      {failed ? `The map picture can't load here (${failed}). Search and routes still work.` : basemapMessage(tiles)}
    </p>}
  </div>;
}
