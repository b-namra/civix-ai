"use client";

import { memo, useEffect, useRef, useState } from "react";
import maplibregl, { type GeoJSONSource, type Map as MapLibreMap } from "maplibre-gl";
import { Crosshair, Layers3, LocateFixed, Minus, Plus } from "lucide-react";
import { useWorkspace, type MapLayer } from "@/app/providers";
import type { Facility, Incident } from "@/types";

const layerLabels: Array<[MapLayer, string]> = [["incidents", "Incidents"], ["infrastructure", "Critical infrastructure"], ["roads", "Road network"], ["weather", "Weather"], ["flood", "Flood risk"], ["traffic", "Traffic"], ["boundaries", "Administrative boundaries"]];

function incidentGeoJSON(incidents: Incident[]): GeoJSON.FeatureCollection {
  return { type: "FeatureCollection", features: incidents.map((incident) => ({ type: "Feature", id: incident.id, properties: { id: incident.id, title: incident.title, severity: incident.severity, severityRank: { critical: 5, high: 4, moderate: 3, low: 2, informational: 1 }[incident.severity] }, geometry: { type: "Point", coordinates: [incident.location.longitude, incident.location.latitude] } })) };
}

function facilityGeoJSON(facilities: Facility[]): GeoJSON.FeatureCollection {
  return { type: "FeatureCollection", features: facilities.map((facility) => ({ type: "Feature", id: facility.id, properties: { id: facility.id, name: facility.name, type: facility.type }, geometry: { type: "Point", coordinates: [facility.location.longitude, facility.location.latitude] } })) };
}

export const CityMap = memo(function CityMap({ incidents, facilities, className = "" }: { incidents: Incident[]; facilities: Facility[]; className?: string }) {
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<MapLibreMap | null>(null);
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  const [layersOpen, setLayersOpen] = useState(false);
  const { selectedIncidentId, setSelectedIncidentId, layers, toggleLayer } = useWorkspace();

  useEffect(() => {
    if (!container.current || map.current) return;
    try {
      const instance = new maplibregl.Map({
        container: container.current,
        style: "https://tiles.openfreemap.org/styles/dark",
        center: [85.325, 27.7], zoom: 11.25, minZoom: 9,
        attributionControl: false,
      });
      map.current = instance;
      instance.addControl(new maplibregl.AttributionControl({ compact: true }), "bottom-left");
      instance.on("load", () => {
        instance.addSource("civix-incidents", { type: "geojson", data: incidentGeoJSON(incidents), cluster: true, clusterMaxZoom: 13, clusterRadius: 44 });
        instance.addLayer({ id: "incident-clusters", type: "circle", source: "civix-incidents", filter: ["has", "point_count"], paint: { "circle-color": "#132831", "circle-stroke-color": "#51d2df", "circle-stroke-width": 1.5, "circle-radius": ["step", ["get", "point_count"], 18, 10, 24, 30, 31] } });
        instance.addLayer({ id: "cluster-count", type: "symbol", source: "civix-incidents", filter: ["has", "point_count"], layout: { "text-field": ["get", "point_count_abbreviated"], "text-font": ["Noto Sans Regular"], "text-size": 11 }, paint: { "text-color": "#dffbff" } });
        instance.addLayer({ id: "incident-halo", type: "circle", source: "civix-incidents", filter: ["!", ["has", "point_count"]], paint: { "circle-radius": ["interpolate", ["linear"], ["get", "severityRank"], 1, 9, 5, 16], "circle-color": "transparent", "circle-stroke-width": 1, "circle-stroke-color": ["match", ["get", "severity"], "critical", "#ef6262", "high", "#f38a50", "moderate", "#e5aa48", "#39c8d7"], "circle-opacity": 0.55 } });
        instance.addLayer({ id: "incident-points", type: "circle", source: "civix-incidents", filter: ["!", ["has", "point_count"]], paint: { "circle-radius": ["interpolate", ["linear"], ["get", "severityRank"], 1, 4, 5, 8], "circle-color": ["match", ["get", "severity"], "critical", "#ef6262", "high", "#f38a50", "moderate", "#e5aa48", "low", "#39c8d7", "#82909c"], "circle-stroke-width": 2, "circle-stroke-color": "#071016" } });
        instance.addLayer({ id: "incident-symbols", type: "symbol", source: "civix-incidents", filter: ["!", ["has", "point_count"]], layout: { "text-field": ["match", ["get", "severity"], "critical", "!", "high", "H", "moderate", "M", "low", "L", "i"], "text-size": 8, "text-font": ["Noto Sans Bold"] }, paint: { "text-color": "#071016" } });
        instance.addSource("civix-facilities", { type: "geojson", data: facilityGeoJSON(facilities) });
        instance.addLayer({ id: "facility-points", type: "circle", source: "civix-facilities", paint: { "circle-radius": 4, "circle-color": "#d8eef1", "circle-stroke-width": 2, "circle-stroke-color": "#18727b" } });
        instance.addLayer({ id: "facility-labels", type: "symbol", source: "civix-facilities", minzoom: 12, layout: { "text-field": ["get", "name"], "text-size": 10, "text-offset": [0, 1.2], "text-anchor": "top" }, paint: { "text-color": "#b9c8ce", "text-halo-color": "#071016", "text-halo-width": 1 } });
        instance.on("click", "incident-points", (event) => { const id = event.features?.[0]?.properties?.id as string | undefined; if (id) setSelectedIncidentId(id); });
        instance.on("click", "incident-clusters", async (event) => { const feature = event.features?.[0]; const clusterId = feature?.properties?.cluster_id as number | undefined; const source = instance.getSource("civix-incidents") as GeoJSONSource; if (clusterId != null && feature?.geometry.type === "Point") { const zoom = await source.getClusterExpansionZoom(clusterId); instance.easeTo({ center: feature.geometry.coordinates as [number, number], zoom }); } });
        instance.on("mouseenter", "incident-points", () => { instance.getCanvas().style.cursor = "pointer"; });
        instance.on("mouseleave", "incident-points", () => { instance.getCanvas().style.cursor = ""; });
        setReady(true);
      });
      instance.on("error", (event) => { if (!instance.loaded() && String(event.error).includes("style")) setFailed(true); });
      return () => { instance.remove(); map.current = null; };
    } catch { queueMicrotask(() => setFailed(true)); }
  }, [facilities, incidents, setSelectedIncidentId]);

  useEffect(() => { if (!ready || !map.current) return; (map.current.getSource("civix-incidents") as GeoJSONSource)?.setData(incidentGeoJSON(incidents)); }, [incidents, ready]);
  useEffect(() => {
    if (!ready || !map.current || !selectedIncidentId) return;
    const selected = incidents.find((item) => item.id === selectedIncidentId);
    if (selected) map.current.flyTo({ center: [selected.location.longitude, selected.location.latitude], zoom: Math.max(map.current.getZoom(), 14), speed: 1.2, essential: true });
  }, [incidents, ready, selectedIncidentId]);
  useEffect(() => {
    if (!ready || !map.current) return;
    for (const id of ["incident-clusters", "cluster-count", "incident-halo", "incident-points", "incident-symbols"]) if (map.current.getLayer(id)) map.current.setLayoutProperty(id, "visibility", layers.incidents ? "visible" : "none");
    for (const id of ["facility-points", "facility-labels"]) if (map.current.getLayer(id)) map.current.setLayoutProperty(id, "visibility", layers.infrastructure ? "visible" : "none");
  }, [layers, ready]);

  return <div className={`relative overflow-hidden bg-[#071016] ${className}`}>
    <div ref={container} className="absolute inset-0" aria-label="Interactive Kathmandu Valley intelligence map" />
    {!ready && !failed && <div className="absolute inset-0 z-10 grid place-items-center bg-[#071016]"><div className="text-center"><Crosshair className="mx-auto mb-3 animate-pulse text-cyan-400" /><div className="eyebrow">Initializing geospatial surface</div></div></div>}
    {failed && <div className="absolute inset-0 z-10 grid place-items-center bg-[#071016] p-8 text-center"><div><MapFallback /><p className="mt-4 text-xs text-slate-400">Basemap unavailable. Operational panels remain active.</p><button onClick={() => window.location.reload()} className="mt-3 border border-slate-700 px-3 py-1.5 text-[10px] uppercase text-slate-300">Retry map</button></div></div>}
    <div className="absolute left-3 top-3 z-20 flex items-center gap-2 border border-slate-700 bg-[#0a1117]/90 px-2.5 py-1.5 backdrop-blur"><LocateFixed size={12} className="text-cyan-300" /><span className="text-[9px] font-bold uppercase tracking-[.12em] text-slate-300">Kathmandu Valley</span><span className="text-[9px] text-slate-600">27.70° N · 85.33° E</span></div>
    <div className="absolute right-3 top-3 z-20">
      <button onClick={() => setLayersOpen(!layersOpen)} className="flex h-8 items-center gap-2 border border-slate-700 bg-[#0a1117]/95 px-2.5 text-[10px] font-bold uppercase tracking-wider text-slate-300 shadow-lg"><Layers3 size={13} className="text-cyan-300" />Layers</button>
      {layersOpen && <div className="mt-1 w-56 border border-slate-700 bg-[#0a1117]/95 p-2 shadow-2xl backdrop-blur">{layerLabels.map(([id, label]) => <label key={id} className="flex cursor-pointer items-center gap-2 px-2 py-2 text-[11px] text-slate-400 hover:bg-white/[.03] hover:text-slate-200"><input type="checkbox" checked={layers[id]} onChange={() => toggleLayer(id)} className="accent-cyan-400" /><span className="flex-1">{label}</span>{!(["incidents", "infrastructure"].includes(id)) && <span className="text-[8px] uppercase text-slate-700">context</span>}</label>)}</div>}
    </div>
    <div className="absolute bottom-7 right-3 z-20 flex flex-col border border-slate-700 bg-[#0a1117]/95"><button onClick={() => map.current?.zoomIn()} className="grid size-8 place-items-center border-b border-slate-700 text-slate-400" aria-label="Zoom in"><Plus size={14} /></button><button onClick={() => map.current?.zoomOut()} className="grid size-8 place-items-center text-slate-400" aria-label="Zoom out"><Minus size={14} /></button></div>
    <div className="absolute bottom-2 left-1/2 z-20 flex -translate-x-1/2 gap-3 border border-slate-800 bg-[#070b0e]/80 px-2 py-1 text-[8px] font-bold uppercase tracking-wider text-slate-500"><span className="text-red-300">▲ Critical</span><span className="text-orange-300">◆ High</span><span className="text-amber-200">● Moderate</span><span className="text-cyan-200">● Low</span></div>
  </div>;
});

function MapFallback() { return <svg className="mx-auto h-44 w-72 opacity-40" viewBox="0 0 300 180" fill="none"><path d="M18 126 56 88l34 20 40-68 44 51 34-20 72 54" stroke="#39c8d7" strokeWidth="1"/><path d="M32 35c43 20 48 83 99 101s85-33 142-20M17 82c47-27 88-13 111 8s67 24 150-27" stroke="#647684" strokeWidth=".7"/><circle cx="138" cy="93" r="5" fill="#ef6262"/><circle cx="201" cy="83" r="4" fill="#e5aa48"/><circle cx="89" cy="109" r="3" fill="#39c8d7"/></svg>; }
