"use client";

import { memo, useEffect, useRef, useState } from "react";
import type { GeoJSONSource, Map as MapLibreMap } from "maplibre-gl";
import { useT } from "@/lib/i18n";
import { useResolvedTheme } from "@/lib/theme";
import { createCivixMap } from "@/features/map/engine";
import type { MapTheme } from "@/features/map/style";
import { Crosshair, Layers3, LocateFixed, Minus, Plus } from "lucide-react";
import { useWorkspace, type MapLayer } from "@/app/providers";
import type { CivicHeatCell, Facility, Incident } from "@/types";

type HeatMode = "pressure" | "priority" | "rainfall" | "water";
const layerGroups: Array<{ name: string; items: Array<{ id: MapLayer; label: string; unavailable?: string }> }> = [
  { name: "Civic", items: [{ id: "incidents", label: "Active incidents" }, { id: "pressure", label: "Overall civic pressure" }, { id: "priority", label: "Priority" }, { id: "density", label: "Incident density" }, { id: "roads", label: "Road condition" }] },
  { name: "Environment", items: [{ id: "rainfall", label: "Rainfall · observed" }, { id: "water", label: "Water incidents" }, { id: "hazards", label: "Landslide / hazards", unavailable: "No current polygon feed" }] },
  { name: "Infrastructure", items: [{ id: "infrastructure", label: "Hospitals and response facilities" }, { id: "boundaries", label: "Ward boundaries", unavailable: "Municipal boundary feed not configured" }] },
  { name: "Operations", items: [{ id: "unverified", label: "Unverified observations" }, { id: "verified", label: "Verified incidents" }, { id: "assigned", label: "Assigned incidents" }, { id: "alerts", label: "Active alerts" }, { id: "restrictions", label: "Road restrictions" }, { id: "routing", label: "Proposed routing", unavailable: "Open an incident proposal" }] },
];

function incidentGeoJSON(incidents: Incident[], publicPreview: boolean): GeoJSON.FeatureCollection {
  const visible = publicPreview ? incidents.filter((item) => ["COMMUNITY_REPORTED", "AI_PROVISIONAL", "VERIFIED_PUBLIC", "PUBLIC_ALERT", "RESOLVED"].includes(item.publicState ?? "PRIVATE_REVIEW")) : incidents;
  return { type: "FeatureCollection", features: visible.map((incident) => ({ type: "Feature", id: incident.id, properties: { id: incident.id, severity: incident.severity, severityRank: { critical: 5, high: 4, moderate: 3, low: 2, informational: 1 }[incident.severity], verification: incident.verificationState ?? "AI_PROVISIONAL", categoryMark: incident.category.includes("FLOOD") || incident.category.includes("WATER") ? "≈" : incident.category.includes("ROAD") ? "◆" : incident.category.includes("LANDSLIDE") ? "▲" : "●" }, geometry: { type: "Point", coordinates: [incident.location.longitude, incident.location.latitude] } })) };
}

function heatGeoJSON(cells: CivicHeatCell[]): GeoJSON.FeatureCollection {
  return { type: "FeatureCollection", features: cells.map((cell) => ({ type: "Feature", id: cell.id, properties: { ...cell, incidentIds: cell.incidentIds.join(",") }, geometry: { type: "Point", coordinates: [cell.center.longitude, cell.center.latitude] } })) };
}

function facilityGeoJSON(facilities: Facility[]): GeoJSON.FeatureCollection {
  return { type: "FeatureCollection", features: facilities.map((facility) => ({ type: "Feature", id: facility.id, properties: { id: facility.id, name: facility.name, type: facility.type }, geometry: { type: "Point", coordinates: [facility.location.longitude, facility.location.latitude] } })) };
}

type CityMapProps = { incidents: Incident[]; facilities: Facility[]; heatCells?: CivicHeatCell[]; className?: string; onHeatSelect?: (cell: CivicHeatCell) => void; /** Always show the facility dots (the infrastructure page); otherwise the Facilities toggle decides. */ showFacilities?: boolean };

/** The staff map. Made again when the site switches between light and dark, so it uses the matching base map. */
export const CityMap = memo(function CityMap(props: CityMapProps) {
  const theme = useResolvedTheme();
  return <CityMapInner key={theme} theme={theme} {...props} />;
});

const CityMapInner = memo(function CityMapInner({ incidents, facilities, heatCells = [], className = "", onHeatSelect, showFacilities, theme }: CityMapProps & { theme: MapTheme }) {
  const { t } = useT();
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<MapLibreMap | null>(null);
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  const [layersOpen, setLayersOpen] = useState(false);
  const { selectedIncidentId, setSelectedIncidentId, layers, toggleLayer, publicPreview } = useWorkspace();
  const facilitiesOn = showFacilities ?? layers.infrastructure;
  const heatMode: HeatMode = layers.priority ? "priority" : layers.rainfall ? "rainfall" : layers.water ? "water" : "pressure";

  useEffect(() => {
    if (!container.current || map.current) return;
    try {
      const instance = createCivixMap(container.current, { theme, center: [85.325, 27.7], zoom: 11.25 });
      map.current = instance;
      instance.on("load", () => {
        instance.addSource("civix-heat", { type: "geojson", data: heatGeoJSON(heatCells) });
        instance.addLayer({ id: "civic-pressure", type: "heatmap", source: "civix-heat", maxzoom: 15, paint: { "heatmap-weight": ["get", "pressure"], "heatmap-intensity": ["interpolate", ["linear"], ["zoom"], 9, 0.8, 14, 1.8], "heatmap-radius": ["interpolate", ["linear"], ["zoom"], 9, 28, 14, 72], "heatmap-opacity": 0.72, "heatmap-color": ["interpolate", ["linear"], ["heatmap-density"], 0, "rgba(255,255,255,0)", 0.2, "#dfdfdf", 0.42, "#ffe08a", 0.68, "#f79b5b", 1, "#c63d4f"] } });
        instance.addLayer({ id: "heat-hit-area", type: "circle", source: "civix-heat", paint: { "circle-radius": 30, "circle-opacity": 0, "circle-stroke-opacity": 0 } });
        instance.addSource("civix-incidents", { type: "geojson", data: incidentGeoJSON(incidents, publicPreview), cluster: true, clusterMaxZoom: 13, clusterRadius: 42 });
        instance.addLayer({ id: "incident-clusters", type: "circle", source: "civix-incidents", filter: ["has", "point_count"], paint: { "circle-color": "#383838", "circle-stroke-color": "#fff", "circle-stroke-width": 2, "circle-radius": ["step", ["get", "point_count"], 18, 10, 24, 30, 31] } });
        instance.addLayer({ id: "cluster-count", type: "symbol", source: "civix-incidents", filter: ["has", "point_count"], layout: { "text-font": ["Noto Sans Regular"], "text-field": ["get", "point_count_abbreviated"], "text-size": 12 }, paint: { "text-color": "#fff" } });
        instance.addLayer({ id: "incident-points", type: "circle", source: "civix-incidents", filter: ["!", ["has", "point_count"]], paint: { "circle-radius": ["interpolate", ["linear"], ["get", "severityRank"], 1, 9, 5, 14], "circle-color": ["match", ["get", "severity"], "critical", "#bd2e3a", "high", "#e15d32", "moderate", "#d79b21", "low", "#6b6b6b", "#657786"], "circle-stroke-width": ["match", ["get", "verification"], "VERIFIED", 3, 1.5], "circle-stroke-color": ["match", ["get", "verification"], "VERIFIED", "#ffffff", "COMMUNITY_REPORTED", "#1e293b", "#fff4cf"] } });
        instance.addLayer({ id: "incident-symbols", type: "symbol", source: "civix-incidents", filter: ["!", ["has", "point_count"]], layout: { "text-font": ["Noto Sans Regular"], "text-field": ["get", "categoryMark"], "text-size": 12 }, paint: { "text-color": "#fff" } });
        instance.addSource("civix-facilities", { type: "geojson", data: facilityGeoJSON(facilities) });
        instance.addLayer({ id: "facility-points", type: "circle", source: "civix-facilities", paint: { "circle-radius": 5, "circle-color": "#fff", "circle-stroke-width": 2, "circle-stroke-color": "#535353" } });
        instance.addLayer({ id: "facility-labels", type: "symbol", source: "civix-facilities", minzoom: 12, layout: { "text-font": ["Noto Sans Regular"], "text-field": ["get", "name"], "text-size": 11, "text-offset": [0, 1.2], "text-anchor": "top" }, paint: { "text-color": "#173247", "text-halo-color": "#fff", "text-halo-width": 2 } });
        instance.on("click", "incident-points", (event) => { const id = event.features?.[0]?.properties?.id as string | undefined; if (id) setSelectedIncidentId(id); });
        instance.on("click", "heat-hit-area", (event) => { const id = event.features?.[0]?.properties?.id as string | undefined; const cell = heatCells.find((item) => item.id === id); if (cell) onHeatSelect?.(cell); });
        instance.on("click", "incident-clusters", async (event) => { const feature = event.features?.[0]; const clusterId = feature?.properties?.cluster_id as number | undefined; const source = instance.getSource("civix-incidents") as GeoJSONSource; if (clusterId != null && feature?.geometry.type === "Point") { const zoom = await source.getClusterExpansionZoom(clusterId); instance.easeTo({ center: feature.geometry.coordinates as [number, number], zoom }); } });
        for (const layer of ["incident-points", "heat-hit-area"]) { instance.on("mouseenter", layer, () => { instance.getCanvas().style.cursor = "pointer"; }); instance.on("mouseleave", layer, () => { instance.getCanvas().style.cursor = ""; }); }
        setReady(true);
      });
      instance.on("error", (event) => { if (!instance.loaded() && String(event.error).includes("style")) setFailed(true); });
      return () => { instance.remove(); map.current = null; };
    } catch { queueMicrotask(() => setFailed(true)); }
  }, [facilities, heatCells, incidents, onHeatSelect, publicPreview, setSelectedIncidentId, theme]);

  useEffect(() => { if (!ready || !map.current) return; (map.current.getSource("civix-incidents") as GeoJSONSource)?.setData(incidentGeoJSON(incidents, publicPreview)); }, [incidents, publicPreview, ready]);
  useEffect(() => { if (!ready || !map.current) return; const m = map.current; const apply = () => { if (m.getLayer("civic-pressure")) m.setPaintProperty("civic-pressure", "heatmap-weight", ["get", heatMode]); }; try { apply(); } catch { m.once("idle", apply); } }, [heatMode, ready]);
  useEffect(() => { if (!ready || !map.current || !selectedIncidentId) return; const selected = incidents.find((item) => item.id === selectedIncidentId); if (selected) map.current.flyTo({ center: [selected.location.longitude, selected.location.latitude], zoom: Math.max(map.current.getZoom(), 14), essential: true }); }, [incidents, ready, selectedIncidentId]);
  useEffect(() => {
    if (!ready || !map.current) return;
    const heatVisible = layers.pressure || layers.priority || layers.rainfall || layers.water;
    for (const id of ["civic-pressure", "heat-hit-area"]) if (map.current.getLayer(id)) map.current.setLayoutProperty(id, "visibility", heatVisible ? "visible" : "none");
    for (const id of ["incident-clusters", "cluster-count", "incident-points", "incident-symbols"]) if (map.current.getLayer(id)) map.current.setLayoutProperty(id, "visibility", layers.incidents ? "visible" : "none");
    for (const id of ["facility-points", "facility-labels"]) if (map.current.getLayer(id)) map.current.setLayoutProperty(id, "visibility", facilitiesOn ? "visible" : "none");
  }, [layers, ready, facilitiesOn]);

  return <div className={`municipal-map relative overflow-hidden bg-[#d9e3e8] ${className}`}>
    <div ref={container} className="absolute inset-0" style={{ position: "absolute", inset: 0 }} aria-label="Live municipality map" data-testid="municipality-map" />
    {!ready && !failed && <div className="absolute inset-0 z-10 grid place-items-center bg-slate-100"><div className="text-center text-slate-600"><Crosshair className="mx-auto mb-3 animate-pulse text-teal-700" /><div className="text-sm font-semibold">Loading live geographic map…</div></div></div>}
    {failed && <div className="absolute inset-0 z-10 grid place-items-center bg-slate-100 p-8 text-center text-slate-700"><div><Crosshair className="mx-auto mb-3" /><p className="font-semibold">Basemap temporarily unavailable</p><p className="mt-1 text-sm">Operational data is retained. Retry when connectivity returns.</p><button onClick={() => window.location.reload()} className="mt-4 rounded-lg bg-slate-900 px-4 py-2 text-sm text-white">Retry map</button></div></div>}
    <div className="map-chip absolute left-4 top-4 z-20 flex items-center gap-2"><LocateFixed size={15} className="text-teal-700" /><strong>Kathmandu Metropolitan City</strong><span className="text-slate-500">{t("liveMapTitle")}</span></div>
    <div className="absolute right-4 top-4 z-20">
      <button onClick={() => setLayersOpen(!layersOpen)} className="map-control" aria-expanded={layersOpen}><Layers3 size={17} /> {t("layersWord")}</button>
      {layersOpen && <div className="layer-drawer" aria-label="Map layers">{layerGroups.map((group) => <section key={group.name}><h3>{group.name}</h3>{group.items.map((item) => <label key={item.id} className={item.unavailable ? "unavailable" : ""}><input type="checkbox" disabled={Boolean(item.unavailable)} checked={layers[item.id]} onChange={() => toggleLayer(item.id)} /><span><strong>{item.label}</strong>{item.unavailable && <small>{item.unavailable}</small>}</span></label>)}</section>)}</div>}
    </div>
    <div className="absolute bottom-24 right-4 z-20 flex flex-col overflow-hidden rounded-xl bg-white shadow-lg"><button onClick={() => map.current?.zoomIn()} className="map-icon-button border-b" aria-label="Zoom in"><Plus /></button><button onClick={() => map.current?.zoomOut()} className="map-icon-button" aria-label="Zoom out"><Minus /></button></div>
    <div className="map-legend absolute bottom-4 left-1/2 z-20 -translate-x-1/2"><span><i className="bg-[#bd2e3a]" />{t("sevCritical")}</span><span><i className="bg-[#e15d32]" />{t("sevHigh")}</span><span><i className="bg-[#d79b21]" />{t("sevModerate")}</span><span className="border-l pl-3"><b className="verification verified">✓</b> {t("legendVerified")}</span><span><b className="verification provisional">?</b> {t("legendProvisional")}</span>{facilitiesOn && <span className="border-l pl-3" data-testid="legend-facilities"><i className="facility-dot" />{t("legendFacilities")}</span>}<span className="border-l pl-3 font-semibold text-slate-700">{heatMode === "rainfall" ? "Observed rainfall" : heatMode === "water" ? "Water-related incidents" : heatMode === "priority" ? "Intervention priority" : t("legendPressure")}</span></div>
    {publicPreview && <div className="absolute left-1/2 top-4 z-20 -translate-x-1/2 rounded-full bg-indigo-700 px-4 py-2 text-sm font-semibold text-white shadow-lg">Public view · exactly what citizens can see</div>}
  </div>;
});
