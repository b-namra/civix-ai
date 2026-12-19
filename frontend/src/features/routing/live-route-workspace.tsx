"use client";

import { useEffect, useState } from "react";
import { AlertTriangle, Bike, Car, Footprints, Info, RotateCcw } from "lucide-react";
import { useLiveRoute, useNetworkStatus } from "@/hooks/use-routing";
import type { Coordinate, Vehicle } from "@/types/routing";
import { RoutingMap } from "./routing-map";

const vehicles: Array<{ value: Vehicle; label: string; icon: typeof Car }> = [
  { value: "CAR", label: "Car", icon: Car },
  { value: "MOTORCYCLE", label: "Motorbike", icon: Bike },
  { value: "FOOT", label: "Walking", icon: Footprints },
];
const formatKm = (m: number) => `${(m / 1000).toFixed(1)} km`;
const formatMin = (s: number) => (s >= 3600 ? `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min` : `${Math.max(1, Math.round(s / 60))} min`);
const OSM_CREDIT = "© OpenStreetMap contributors (ODbL)";

/**
 * The /route page on the real imported OpenStreetMap network.
 * Only the planned route comes from the API; the road network itself never reaches the browser.
 */
export function LiveRouteWorkspace() {
  const status = useNetworkStatus();
  const plan = useLiveRoute();
  const [origin, setOrigin] = useState<Coordinate>();
  const [destination, setDestination] = useState<Coordinate>();
  const [vehicle, setVehicle] = useState<Vehicle>("CAR");
  const { mutate, reset: resetPlan } = plan;

  useEffect(() => {
    if (origin && destination) mutate({ origin, destination, vehicle });
  }, [origin, destination, vehicle, mutate]);

  const pickPoint = (point: Coordinate) => {
    if (!origin || destination) { setOrigin(point); setDestination(undefined); resetPlan(); }
    else setDestination(point);
  };
  const clear = () => { setOrigin(undefined); setDestination(undefined); resetPlan(); };
  const route = plan.data;
  const hint = !origin ? "Click the map to set your start." : !destination ? "Now click your destination." : "Click the map again to start a new trip.";

  return <section className="relative h-full min-h-[640px] overflow-hidden bg-[#071016]">
    <RoutingMap showGrid={false} showRoads={false} onPick={pickPoint} liveRoute={route?.geometry.coordinates} origin={origin} destination={destination} />
    <aside className="absolute left-3 top-3 z-10 w-[min(360px,calc(100%-1.5rem))] space-y-3 border border-slate-700 bg-[#0a1016]/95 p-4 text-slate-100 backdrop-blur">
      <div className="flex items-center justify-between">
        <h1 className="text-sm font-black uppercase tracking-wide">Kathmandu routing</h1>
        <span className="border border-amber-500/50 px-2 py-0.5 text-[10px] font-bold uppercase text-amber-300">No hazard data yet</span>
      </div>
      <div role="radiogroup" aria-label="Vehicle" className="grid grid-cols-3 gap-1">
        {vehicles.map(({ value, label, icon: Icon }) => <button key={value} type="button" role="radio" aria-checked={vehicle === value} onClick={() => setVehicle(value)} className={`flex h-9 items-center justify-center gap-1 border text-[11px] font-bold ${vehicle === value ? "border-cyan-400 text-cyan-300" : "border-slate-700 text-slate-400"}`}><Icon size={13} />{label}</button>)}
      </div>
      <p className="text-xs text-slate-300">{hint}</p>
      {(origin || destination) && <button type="button" onClick={clear} className="flex items-center gap-1 text-[11px] font-bold uppercase text-slate-400"><RotateCcw size={12} />Clear trip</button>}
      {plan.isPending && <p className="text-xs text-slate-400">Finding a route…</p>}
      {plan.isError && <p role="alert" className="flex gap-2 border border-red-500/50 p-2 text-xs text-red-200"><AlertTriangle size={14} className="shrink-0" />{plan.error.message}</p>}
      {route && <article aria-label="Route" className="space-y-2 border border-cyan-500/40 p-3">
        <div className="flex gap-5 text-lg font-black"><span>{formatKm(route.distance_m)}</span><span>{formatMin(route.duration_seconds)}</span></div>
        <p className="text-[11px] text-slate-400">Time is an estimate from typical road speeds, not live traffic. Route found in {Math.round(route.calculation_ms)} ms.</p>
        {route.warnings.map((warning) => <p key={warning} className="flex gap-2 text-[11px] text-amber-200"><Info size={12} className="mt-0.5 shrink-0" />{warning}</p>)}
      </article>}
      {status.isError && <p role="alert" className="text-[11px] text-red-200">{status.error.message}</p>}
      {status.data && <p className="text-[10px] text-slate-500">Map version {status.data.import_version ?? "unknown"}{status.data.osm_base ? `, OpenStreetMap data from ${status.data.osm_base.slice(0, 10)}` : ""}.</p>}
    </aside>
    <p className="absolute bottom-1 right-12 z-10 bg-[#0a1016]/90 px-2 py-0.5 text-[10px] text-slate-300">Roads and map: {OSM_CREDIT}</p>
  </section>;
}
