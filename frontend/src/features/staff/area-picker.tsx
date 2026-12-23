"use client";

import { useEffect, useRef, useState } from "react";
import type { GeoJSONSource, Map as MapLibreMap } from "maplibre-gl";
import { Button } from "@/components/ui/kit";
import { useT } from "@/lib/i18n";
import { useResolvedTheme } from "@/lib/theme";

export type LonLat = [number, number];

const EMPTY: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: [] };

/** What the map draws for the corners picked so far: the filled area, its outline and the corners. */
export function drawing(points: LonLat[]): { fill: GeoJSON.FeatureCollection; line: GeoJSON.FeatureCollection; dots: GeoJSON.FeatureCollection } {
  const dots: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: points.map((p, i) => ({ type: "Feature", properties: { n: i + 1 }, geometry: { type: "Point", coordinates: p } })) };
  const line: GeoJSON.FeatureCollection = points.length < 2 ? EMPTY : { type: "FeatureCollection", features: [{ type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: points.length >= 3 ? [...points, points[0]!] : points } }] };
  const fill: GeoJSON.FeatureCollection = points.length < 3 ? EMPTY : { type: "FeatureCollection", features: [{ type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [[...points, points[0]!]] } }] };
  return { fill, line, dots };
}

/**
 * Draw an alert area on the map. "polygon": every click adds a corner. "point": a click sets the centre
 * (a radius area). Staff can undo the last corner or clear it; the corners are the value, so a form
 * can keep them in sync with typed coordinates.
 */
type AreaPickerProps = { mode: "polygon" | "point"; points: LonLat[]; onChange: (points: LonLat[]) => void; radiusM?: number };

/** Made again when the site switches between light and dark, so it uses the matching base map. */
export function AreaPicker(props: AreaPickerProps) {
  const theme = useResolvedTheme();
  return <AreaPickerInner key={theme} theme={theme} {...props} />;
}

function AreaPickerInner({ mode, points, onChange, radiusM, theme }: AreaPickerProps & { theme: "light" | "dark" }) {
  const { t } = useT();
  const host = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const latest = useRef({ mode, points, onChange });
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  useEffect(() => { latest.current = { mode, points, onChange }; }, [mode, points, onChange]);

  useEffect(() => {
    let gone = false;
    let map: MapLibreMap | undefined;
    (async () => {
      try {
        const [{ createCivixMap }, maplibre] = await Promise.all([import("@/features/map/engine"), import("maplibre-gl")]);
        if (gone || !host.current) return;
        const first = latest.current.points[0];
        map = createCivixMap(host.current, { theme, center: first ?? [85.315, 27.7], zoom: first ? 14 : 12 });
        map.addControl(new maplibre.default.NavigationControl({ showCompass: false }), "bottom-right");
        map.getCanvas().style.cursor = "crosshair";
        map.on("click", (event) => {
          const { mode: m, points: current, onChange: change } = latest.current;
          const at: LonLat = [Number(event.lngLat.lng.toFixed(6)), Number(event.lngLat.lat.toFixed(6))];
          change(m === "point" ? [at] : [...current, at]);
        });
        map.on("load", () => {
          if (!map) return;
          map.addSource("area-fill", { type: "geojson", data: EMPTY });
          map.addLayer({ id: "area-fill", type: "fill", source: "area-fill", paint: { "fill-color": "#e0432f", "fill-opacity": 0.18 } });
          map.addSource("area-line", { type: "geojson", data: EMPTY });
          map.addLayer({ id: "area-line", type: "line", source: "area-line", paint: { "line-color": "#e0432f", "line-width": 3 } });
          map.addSource("area-dots", { type: "geojson", data: EMPTY });
          map.addLayer({ id: "area-dots", type: "circle", source: "area-dots", paint: { "circle-radius": 6, "circle-color": "#fff", "circle-stroke-color": "#e0432f", "circle-stroke-width": 3 } });
          mapRef.current = map;
          if (process.env.NODE_ENV !== "production") (window as unknown as { __civixAreaMap?: MapLibreMap }).__civixAreaMap = map;
          setReady(true);
        });
        map.on("error", () => { if (!mapRef.current) setFailed(true); });
      } catch { if (!gone) setFailed(true); }
    })();
    return () => { gone = true; mapRef.current = null; setReady(false); map?.remove(); };
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    const shapes = drawing(points);
    (map.getSource("area-fill") as GeoJSONSource | undefined)?.setData(shapes.fill);
    (map.getSource("area-line") as GeoJSONSource | undefined)?.setData(shapes.line);
    (map.getSource("area-dots") as GeoJSONSource | undefined)?.setData(shapes.dots);
  }, [points, ready]);

  if (failed) return <p role="status" className="rounded-lg bg-amber-50 p-2 text-xs text-amber-900">{t("aaMapUnavailable")}</p>;
  return <div className="flex flex-col gap-2">
    <p className="text-xs text-ink-muted">{mode === "polygon" ? t("aaDrawPolygon") : t("aaDrawPoint")}{radiusM ? ` (${radiusM} m)` : ""}</p>
    <div ref={host} role="application" aria-label={t("aaDrawMap")} className="h-72 w-full overflow-hidden rounded-xl ring-1 ring-line sm:h-96" data-testid="area-picker-map" />
    <div className="flex flex-wrap items-center gap-2 text-xs">
      <span className="font-semibold" role="status">{mode === "polygon" ? t("aaDrawCorners", { n: points.length }) : points[0] ? `${points[0][1].toFixed(5)}, ${points[0][0].toFixed(5)}` : ""}</span>
      <Button variant="secondary" className="!h-9" disabled={points.length === 0} onClick={() => onChange(points.slice(0, -1))}>{t("aaDrawUndo")}</Button>
      <Button variant="secondary" className="!h-9" disabled={points.length === 0} onClick={() => onChange([])}>{t("aaDrawClear")}</Button>
    </div>
  </div>;
}
