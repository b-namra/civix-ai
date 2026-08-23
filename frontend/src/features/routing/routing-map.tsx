"use client";

import { useEffect, useRef } from "react";
import maplibregl, { type GeoJSONSource, type Map as MapLibreMap } from "maplibre-gl";
import type { Coordinate, RiskGrid, RouteComparison, RoutingContext } from "@/types/routing";

type Props = { context?: RoutingContext; grid?: RiskGrid; routes?: RouteComparison; showGrid: boolean; showRoads: boolean; navigationPoint?: number[]; onPick: (point: Coordinate) => void };
const empty = (): GeoJSON.FeatureCollection => ({ type: "FeatureCollection", features: [] });

export function RoutingMap({ context, grid, routes, showGrid, showRoads, navigationPoint, onPick }: Props) {
  const host = useRef<HTMLDivElement>(null); const mapRef = useRef<MapLibreMap | null>(null); const pickRef = useRef(onPick);
  useEffect(() => { pickRef.current = onPick; }, [onPick]);
  useEffect(() => {
    if (!host.current || mapRef.current) return;
    const map = new maplibregl.Map({ container: host.current, center: [85.305, 27.691], zoom: 13, attributionControl: false, style: { version: 8, sources: { osm: { type: "raster", tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"], tileSize: 256, attribution: "© OpenStreetMap contributors" } }, layers: [{ id: "osm", type: "raster", source: "osm", paint: { "raster-saturation": -0.75, "raster-brightness-max": .45, "raster-contrast": .25 } }] } });
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right"); map.addControl(new maplibregl.AttributionControl({ compact: true }), "bottom-left");
    map.on("click", (event) => pickRef.current({ lat: event.lngLat.lat, lon: event.lngLat.lng }));
    map.on("load", () => {
      map.addSource("risk", { type: "geojson", data: empty() }); map.addLayer({ id: "risk-fill", type: "fill", source: "risk", paint: { "fill-color": ["interpolate", ["linear"], ["get", "risk_score"], 0, "#35c79a", .5, "#e6aa48", 1, "#ef5350"], "fill-opacity": .38, "fill-outline-color": "#d8e3ea" } });
      map.addSource("roads", { type: "geojson", data: empty() }); map.addLayer({ id: "roads-line", type: "line", source: "roads", paint: { "line-color": ["interpolate", ["linear"], ["get", "risk"], 0, "#4fd1c5", .5, "#f7b955", 1, "#ff5c68"], "line-width": 4, "line-opacity": .85 } });
      map.addSource("fastest", { type: "geojson", data: empty() }); map.addLayer({ id: "fastest-line", type: "line", source: "fastest", paint: { "line-color": "#e8edf1", "line-width": 7, "line-opacity": .7, "line-dasharray": [1.5, 1.5] } });
      map.addSource("safest", { type: "geojson", data: empty() }); map.addLayer({ id: "safest-line", type: "line", source: "safest", paint: { "line-color": "#39c8d7", "line-width": 6, "line-opacity": .95 } });
      map.addSource("nav", { type: "geojson", data: empty() }); map.addLayer({ id: "nav-point", type: "circle", source: "nav", paint: { "circle-radius": 7, "circle-color": "#ffffff", "circle-stroke-color": "#39c8d7", "circle-stroke-width": 4 } });
    });
    mapRef.current = map; return () => { map.remove(); mapRef.current = null; };
  }, []);
  useEffect(() => {
    const map = mapRef.current; if (!map) return;
    const update = () => {
      if (!map.getSource("risk")) return;
      (map.getSource("risk") as GeoJSONSource).setData(grid ?? empty()); (map.getSource("roads") as GeoJSONSource).setData(context?.roads ?? empty());
      const feature = (coordinates?: number[][]): GeoJSON.FeatureCollection => ({ type: "FeatureCollection", features: coordinates ? [{ type: "Feature", properties: {}, geometry: { type: "LineString", coordinates } }] : [] });
      (map.getSource("fastest") as GeoJSONSource).setData(feature(routes?.fastest.geometry.coordinates)); (map.getSource("safest") as GeoJSONSource).setData(feature(routes?.safest.geometry.coordinates));
      (map.getSource("nav") as GeoJSONSource).setData({ type: "FeatureCollection", features: navigationPoint ? [{ type: "Feature", properties: {}, geometry: { type: "Point", coordinates: navigationPoint } }] : [] });
      map.setLayoutProperty("risk-fill", "visibility", showGrid ? "visible" : "none"); map.setLayoutProperty("roads-line", "visibility", showRoads ? "visible" : "none");
    };
    if (map.isStyleLoaded()) update(); else map.once("load", update);
    return () => { map.off("load", update); };
  }, [context, grid, routes, showGrid, showRoads, navigationPoint]);
  return <div ref={host} aria-label="Kathmandu flood-aware routing map" className="absolute inset-0" />;
}
