import { useEffect, useRef } from "react";
import { StyleSheet, View } from "react-native";
import maplibregl, { type GeoJSONSource, type Map as MapLibreMap } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { heatCellsToFeatures } from "../overview/model";
import type { GeoMapProps } from "./GeoMap";

const STYLE = process.env.EXPO_PUBLIC_CIVIX_MAP_STYLE_URL ?? "https://tiles.openfreemap.org/styles/liberty";
const EMPTY: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: [] };

function linesData(lines: NonNullable<GeoMapProps["lines"]>): GeoJSON.FeatureCollection {
  return {
    type: "FeatureCollection",
    features: lines.map((l) => ({
      type: "Feature",
      properties: { id: l.id, color: l.color, width: l.width ?? 5, dashed: l.dashed ? 1 : 0 },
      geometry: { type: "LineString", coordinates: l.coordinates },
    })),
  };
}
function pinsData(pins: NonNullable<GeoMapProps["pins"]>, user: GeoMapProps["user"]): GeoJSON.FeatureCollection {
  const features: GeoJSON.Feature[] = pins.map((p) => ({
    type: "Feature",
    properties: { id: p.id, color: p.color, label: p.label ?? "" },
    geometry: { type: "Point", coordinates: [p.lon, p.lat] },
  }));
  if (user)
    features.push({
      type: "Feature",
      properties: { id: "me", color: "#1c7ed6", label: "" },
      geometry: { type: "Point", coordinates: [user.lon, user.lat] },
    });
  return { type: "FeatureCollection", features };
}

/** The same map on the web build (MapLibre). The phone build uses react-native-maps. */
export function GeoMap(props: GeoMapProps) {
  const container = useRef<View>(null);
  const map = useRef<MapLibreMap | null>(null);
  const ready = useRef(false);
  const latest = useRef(props);
  useEffect(() => {
    latest.current = props;
  });

  const push = () => {
    const m = map.current;
    if (!m || !ready.current) return;
    const p = latest.current;
    (m.getSource("heat") as GeoJSONSource | undefined)?.setData(heatCellsToFeatures(p.heat ?? []));
    (m.getSource("lines") as GeoJSONSource | undefined)?.setData(linesData(p.lines ?? []));
    (m.getSource("pins") as GeoJSONSource | undefined)?.setData(pinsData(p.pins ?? [], p.user));
  };

  const fit = () => {
    const m = map.current;
    const area = latest.current.fit;
    if (!m || !ready.current || !area) return;
    m.fitBounds(
      [
        [area[0], area[1]],
        [area[2], area[3]],
      ],
      { padding: { top: 70, left: 40, right: 40, bottom: 40 + (latest.current.bottomPad ?? 0) }, maxZoom: 16, duration: 400 },
    );
  };

  useEffect(() => {
    if (!container.current || map.current) return;
    const instance = new maplibregl.Map({
      container: container.current as unknown as HTMLElement,
      style: STYLE,
      center: [85.325, 27.705],
      zoom: 11.6,
      attributionControl: false,
    });
    map.current = instance;
    if (__DEV__) (globalThis as { __civixMap?: MapLibreMap }).__civixMap = instance;
    instance.addControl(new maplibregl.AttributionControl({ compact: true }), "bottom-left");
    instance.on("load", () => {
      instance.addSource("heat", { type: "geojson", data: EMPTY });
      instance.addSource("lines", { type: "geojson", data: EMPTY });
      instance.addSource("pins", { type: "geojson", data: EMPTY });
      instance.addLayer({
        id: "heat-fill",
        type: "fill",
        source: "heat",
        paint: {
          "fill-color": ["interpolate", ["linear"], ["get", "intensity"], 0, "#f4c542", 0.5, "#ef823f", 1, "#c92a2a"],
          "fill-opacity": ["interpolate", ["linear"], ["get", "intensity"], 0, 0.22, 1, 0.62],
        },
      });
      instance.addLayer({
        id: "lines-casing",
        type: "line",
        source: "lines",
        layout: { "line-cap": "round", "line-join": "round" },
        paint: { "line-color": "#ffffff", "line-width": ["+", ["get", "width"], 3] },
      });
      instance.addLayer({
        id: "lines",
        type: "line",
        source: "lines",
        layout: { "line-cap": "round", "line-join": "round" },
        paint: { "line-color": ["get", "color"], "line-width": ["get", "width"] },
      });
      instance.addLayer({
        id: "pins",
        type: "circle",
        source: "pins",
        paint: {
          "circle-radius": 8,
          "circle-color": ["get", "color"],
          "circle-stroke-width": 3,
          "circle-stroke-color": "#ffffff",
        },
      });
      ready.current = true;
      push();
      fit();
    });
    const reportView = () => {
      const b = instance.getBounds();
      latest.current.onView?.([b.getWest(), b.getSouth(), b.getEast(), b.getNorth()]);
    };
    instance.on("moveend", reportView);
    instance.on("load", reportView);
    instance.on("click", (event) => {
      const at = { lat: event.lngLat.lat, lon: event.lngLat.lng };
      const pinBox: [maplibregl.PointLike, maplibregl.PointLike] = [
        [event.point.x - 14, event.point.y - 14],
        [event.point.x + 14, event.point.y + 14],
      ];
      const pin = latest.current.onPinPress ? instance.queryRenderedFeatures(pinBox, { layers: ["pins"] })[0] : undefined;
      if (pin) {
        latest.current.onPinPress?.(String(pin.properties?.id));
        return;
      }
      const box: [maplibregl.PointLike, maplibregl.PointLike] = [
        [event.point.x - 12, event.point.y - 12],
        [event.point.x + 12, event.point.y + 12],
      ];
      const hit = instance.queryRenderedFeatures(box, { layers: ["lines"] })[0];
      if (hit && latest.current.onLinePress) {
        latest.current.onLinePress(String(hit.properties?.id), at);
        return;
      }
      const cell = latest.current.onHeatPress ? instance.queryRenderedFeatures(event.point, { layers: ["heat-fill"] })[0] : undefined;
      if (cell) latest.current.onHeatPress?.(String(cell.properties?.id));
      else latest.current.onPress?.(at);
    });
    instance.on("mousemove", "lines", () => (instance.getCanvas().style.cursor = "pointer"));
    instance.on("mouseleave", "lines", () => (instance.getCanvas().style.cursor = ""));
    return () => {
      instance.remove();
      map.current = null;
      ready.current = false;
    };
  }, []);

  useEffect(push, [props.heat, props.lines, props.pins, props.user]);
  useEffect(fit, [props.fitKey]);

  return <View ref={container} style={styles.map} accessibilityLabel={props.label ?? "Map"} />;
}
const styles = StyleSheet.create({ map: { flex: 1, minHeight: 240 } });
