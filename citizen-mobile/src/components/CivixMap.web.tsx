import { useEffect, useRef } from "react";
import { StyleSheet, View } from "react-native";
import maplibregl, { type Map as MapLibreMap } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import type { CitizenIncident, Coordinate, HeatZone, MapMode } from "../types";

export interface CivixMapProps {
  incidents: CitizenIncident[];
  zones: HeatZone[];
  mode: MapMode;
  userLocation?: Coordinate;
  selectedZoneId?: string;
  saferRoute?: boolean;
  onZonePress: (zone: HeatZone) => void;
  onIncidentPress: (incident: CitizenIncident) => void;
}

export function CivixMap({
  incidents,
  zones,
  mode,
  userLocation,
  selectedZoneId,
  saferRoute,
  onZonePress,
  onIncidentPress,
}: CivixMapProps) {
  const container = useRef<View>(null);
  const map = useRef<MapLibreMap | null>(null);
  const callbacks = useRef({ onZonePress, onIncidentPress });
  useEffect(() => { callbacks.current = { onZonePress, onIncidentPress }; }, [onIncidentPress, onZonePress]);
  useEffect(() => {
    if (!container.current || map.current) return;
    const instance = new maplibregl.Map({
      container: container.current as unknown as HTMLElement,
      style: "https://tiles.openfreemap.org/styles/liberty",
      center: [85.325, 27.7],
      zoom: 11.4,
      attributionControl: false,
    });
    map.current = instance;
    instance.addControl(
      new maplibregl.AttributionControl({ compact: true }),
      "bottom-left",
    );
    instance.on("load", () => {
      instance.addSource("zones", {
        type: "geojson",
        data: {
          type: "FeatureCollection",
          features: zones.map((zone) => ({
            type: "Feature",
            properties: {
              id: zone.id,
              pressure: zone.score,
              rainfall: zone.rainfall,
            },
            geometry: {
              type: "Point",
              coordinates: [
                zone.coordinate.longitude,
                zone.coordinate.latitude,
              ],
            },
          })),
        },
      });
      instance.addLayer({
        id: "public-heat",
        type: "heatmap",
        source: "zones",
        paint: {
          "heatmap-weight": ["get", mode === "rain" ? "rainfall" : "pressure"],
          "heatmap-radius": [
            "interpolate",
            ["linear"],
            ["zoom"],
            9,
            28,
            14,
            68,
          ],
          "heatmap-opacity": 0.72,
          "heatmap-color": [
            "interpolate",
            ["linear"],
            ["heatmap-density"],
            0,
            "rgba(255,255,255,0)",
            0.2,
            "#7aba8f",
            0.45,
            "#f0cf63",
            0.7,
            "#ed7a3d",
            1,
            "#b93442",
          ],
        },
      });
      instance.addLayer({
        id: "zone-hit",
        type: "circle",
        source: "zones",
        paint: { "circle-radius": 34, "circle-opacity": 0 },
      });
      instance.addSource("incidents", {
        type: "geojson",
        data: {
          type: "FeatureCollection",
          features: incidents.map((incident) => ({
            type: "Feature",
            properties: {
              id: incident.id,
              severity: incident.severity,
              verified: incident.verification === "VERIFIED",
            },
            geometry: {
              type: "Point",
              coordinates: [
                incident.coordinate.longitude,
                incident.coordinate.latitude,
              ],
            },
          })),
        },
      });
      instance.addLayer({
        id: "public-incidents",
        type: "circle",
        source: "incidents",
        paint: {
          "circle-radius": 10,
          "circle-color": [
            "match",
            ["get", "severity"],
            "severe",
            "#b93442",
            "significant",
            "#e06b36",
            "elevated",
            "#d49a31",
            "#3a8d6a",
          ],
          "circle-stroke-width": ["case", ["get", "verified"], 3, 1.5],
          "circle-stroke-color": [
            "case",
            ["get", "verified"],
            "#fff",
            "#263f47",
          ],
        },
      });
      instance.on("click", "zone-hit", (event) => {
        const id = event.features?.[0]?.properties?.id as string;
        const zone = zones.find((item) => item.id === id);
        if (zone) callbacks.current.onZonePress(zone);
      });
      instance.on("click", "public-incidents", (event) => {
        const id = event.features?.[0]?.properties?.id as string;
        const incident = incidents.find((item) => item.id === id);
        if (incident) callbacks.current.onIncidentPress(incident);
      });
    });
    return () => {
      instance.remove();
      map.current = null;
    };
  }, [incidents, mode, zones]);
  useEffect(() => {
    if (map.current && userLocation)
      map.current.easeTo({
        center: [userLocation.longitude, userLocation.latitude],
        zoom: 13,
      });
  }, [userLocation]);
  useEffect(() => {
    const zone = zones.find((item) => item.id === selectedZoneId);
    if (map.current && zone)
      map.current.easeTo({
        center: [zone.coordinate.longitude, zone.coordinate.latitude],
        zoom: 13.5,
      });
  }, [selectedZoneId, zones]);
  useEffect(() => {
    const instance = map.current;
    if (!instance?.loaded()) return;
    if (saferRoute && !instance.getSource("safer-route")) {
      instance.addSource("safer-route", {
        type: "geojson",
        data: {
          type: "Feature",
          properties: {},
          geometry: {
            type: "LineString",
            coordinates: [
              [85.3006, 27.6924],
              [85.308, 27.696],
              [85.316, 27.701],
              [85.322, 27.705],
            ],
          },
        },
      });
      instance.addLayer({
        id: "safer-route-line",
        type: "line",
        source: "safer-route",
        paint: { "line-color": "#247c70", "line-width": 6 },
      });
    }
    if (!saferRoute && instance.getLayer("safer-route-line")) {
      instance.removeLayer("safer-route-line");
      instance.removeSource("safer-route");
    }
  }, [saferRoute]);
  return (
    <View
      ref={container}
      style={styles.map}
      accessibilityLabel="Live public civic map"
    />
  );
}
const styles = StyleSheet.create({ map: { flex: 1, minHeight: 320 } });
