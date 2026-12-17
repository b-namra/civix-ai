"use client";

import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Bike, Car, Clock, Construction, Footprints, Info, Radio, RotateCcw } from "lucide-react";
import { useLiveRoute, useNetworkStatus } from "@/hooks/use-routing";
import { ApiError } from "@/lib/api/http";
import { getPublicRoadUpdates } from "@/lib/api/road-updates";
import { CAUSE_LABELS, KIND_LABELS, type Proposal, type RoadUpdateCause, type RoadUpdateKind } from "@/types/road-updates";
import type { Coordinate, LiveRoute, Vehicle } from "@/types/routing";
import { formatClock, formatWhen, isoToLocalInput, localInputToIso, updatesToFeatures } from "@/features/road-updates/geo";
import { RoutingMap } from "./routing-map";
import { useLiveTrip } from "./use-live-trip";

const vehicles: Array<{ value: Vehicle; label: string; icon: typeof Car }> = [
  { value: "CAR", label: "Car", icon: Car },
  { value: "MOTORCYCLE", label: "Motorbike", icon: Bike },
  { value: "FOOT", label: "Walking", icon: Footprints },
];
const formatKm = (m: number) => `${(m / 1000).toFixed(1)} km`;
const formatMin = (s: number) => (s >= 3600 ? `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min` : `${Math.max(1, Math.round(s / 60))} min`);
const OSM_CREDIT = "© OpenStreetMap contributors (ODbL)";
const PROPOSAL_TITLES: Record<Proposal["kind"], string> = {
  BLOCKED_AHEAD: "A road ahead is closed",
  FASTER_ROUTE: "A faster route is available",
  NO_ROUTE: "No way through right now",
};
const causeLabel = (cause: string | null | undefined) => (cause && cause in CAUSE_LABELS ? CAUSE_LABELS[cause as RoadUpdateCause] : null);

/**
 * The /route page on the real imported OpenStreetMap network, with official road updates.
 * Once a route is planned the page follows the trip: the server pushes a warning when a
 * road update affects the part of the trip still ahead.
 */
export function LiveRouteWorkspace() {
  const status = useNetworkStatus();
  const plan = useLiveRoute();
  const updates = useQuery({ queryKey: ["public-road-updates"], queryFn: getPublicRoadUpdates, refetchInterval: 60_000, retry: false });
  const [origin, setOrigin] = useState<Coordinate>();
  const [destination, setDestination] = useState<Coordinate>();
  const [vehicle, setVehicle] = useState<Vehicle>("CAR");
  const [departInput, setDepartInput] = useState("");
  const [route, setRoute] = useState<LiveRoute>();
  // The trip keeps the id of the first planned route, even after a reroute is accepted.
  const [tripId, setTripId] = useState<string>();
  const [answerError, setAnswerError] = useState<string>();
  const { mutate, reset: resetPlan } = plan;
  const departAt = localInputToIso(departInput) ?? undefined;
  const trip = useLiveTrip(tripId);

  useEffect(() => {
    if (origin && destination) mutate({ origin, destination, vehicle, departAt }, { onSuccess: (planned) => { setRoute(planned); setTripId(planned.id); } });
  }, [origin, destination, vehicle, departAt, mutate]);

  const clearTrip = () => { setRoute(undefined); setTripId(undefined); setAnswerError(undefined); resetPlan(); };
  const pickPoint = (point: Coordinate) => {
    if (!origin || destination) { setOrigin(point); setDestination(undefined); clearTrip(); }
    else setDestination(point);
  };
  const clear = () => { setOrigin(undefined); setDestination(undefined); clearTrip(); };

  const live = trip.status;
  const proposal = live?.proposal ?? null;
  const blocked = !!live && live.state !== "OK";
  const closures = useMemo(() => updatesToFeatures(updates.data ?? []), [updates.data]);
  const planError = plan.error instanceof ApiError ? plan.error : undefined;
  const retryAfter = typeof planError?.details.retry_after === "string" ? planError.details.retry_after : undefined;
  const hint = !origin ? "Click the map to set your start." : !destination ? "Now click your destination." : "Click the map again to start a new trip.";

  const answer = async (kind: "accept" | "keep", id: string) => {
    setAnswerError(undefined);
    try {
      if (kind === "accept") { const next = await trip.accept(id); if (next?.route) setRoute(next.route); }
      else await trip.keep(id);
    } catch (exc) { setAnswerError(exc instanceof Error ? exc.message : "That didn't work. Try again."); }
  };

  return <section className="relative h-full min-h-[640px] overflow-hidden bg-[#071016]">
    <RoutingMap showGrid={false} showRoads={false} onPick={pickPoint} liveRoute={route?.geometry.coordinates} liveBlocked={blocked} proposedRoute={proposal?.route?.geometry.coordinates} closures={closures} origin={origin} destination={destination} />
    <aside className="absolute left-3 top-3 z-10 max-h-[calc(100%-1.5rem)] w-[min(380px,calc(100%-1.5rem))] space-y-3 overflow-y-auto border border-slate-700 bg-[#0a1016]/95 p-4 text-slate-100 backdrop-blur">
      <div className="flex items-center justify-between">
        <h1 className="text-sm font-black uppercase tracking-wide">Kathmandu routing</h1>
        <span className="border border-amber-500/50 px-2 py-0.5 text-[10px] font-bold uppercase text-amber-300">Official road updates only</span>
      </div>
      <div role="radiogroup" aria-label="Vehicle" className="grid grid-cols-3 gap-1">
        {vehicles.map(({ value, label, icon: Icon }) => <button key={value} type="button" role="radio" aria-checked={vehicle === value} onClick={() => setVehicle(value)} className={`flex h-9 items-center justify-center gap-1 border text-[11px] font-bold ${vehicle === value ? "border-cyan-400 text-cyan-300" : "border-slate-700 text-slate-400"}`}><Icon size={13} />{label}</button>)}
      </div>
      <label className="flex items-center gap-2 text-[11px] text-slate-300"><Clock size={12} />Leave at
        <input type="datetime-local" aria-label="Departure time (Kathmandu time)" value={departInput} onChange={(e) => setDepartInput(e.target.value)} className="border border-slate-700 bg-transparent px-1 py-0.5 text-[11px] text-slate-100" />
        {departInput ? <button type="button" onClick={() => setDepartInput("")} className="text-[10px] font-bold uppercase text-slate-400">Now</button> : <span className="text-slate-500">now</span>}
      </label>
      <p className="text-xs text-slate-300">{hint}</p>
      {(origin || destination) && <button type="button" onClick={clear} className="flex items-center gap-1 text-[11px] font-bold uppercase text-slate-400"><RotateCcw size={12} />Clear trip</button>}
      {plan.isPending && <p className="text-xs text-slate-400">Finding a route…</p>}
      {plan.isError && <div role="alert" className="space-y-2 border border-red-500/50 p-2 text-xs text-red-200">
        <p className="flex gap-2"><AlertTriangle size={14} className="shrink-0" />{plan.error.message}</p>
        {retryAfter && <button type="button" onClick={() => setDepartInput(isoToLocalInput(retryAfter))} className="border border-red-400/60 px-2 py-1 text-[11px] font-bold">Plan for {formatClock(retryAfter)} instead</button>}
      </div>}

      {route && !plan.isError && <article aria-label="Route" className={`space-y-2 border p-3 ${blocked ? "border-red-500/60" : "border-cyan-500/40"}`}>
        <div className="flex gap-5 text-lg font-black"><span>{formatKm(route.distance_m)}</span><span>{formatMin(route.duration_seconds)}</span></div>
        {route.arrive_at && <p className="text-[11px] text-slate-300">Arrive about {formatClock(live?.eta ?? route.arrive_at)}{route.depart_at ? `, leaving ${formatWhen(route.depart_at)}` : ""}.</p>}
        <p className="text-[11px] text-slate-400">Time is an estimate from typical road speeds, not live traffic. Route found in {Math.round(route.calculation_ms)} ms.</p>
        {route.warnings.map((warning) => <p key={warning} className="flex gap-2 text-[11px] text-amber-200"><Info size={12} className="mt-0.5 shrink-0" />{warning}</p>)}
        {blocked && !proposal && live?.blockage && <p role="alert" className="flex gap-2 text-[11px] font-bold text-red-200"><AlertTriangle size={12} className="mt-0.5 shrink-0" />This route can&apos;t be used: {live.blockage.message}</p>}
        {live && <p className="flex items-center gap-1 text-[10px] text-slate-500"><Radio size={10} />{trip.channel === "stream" ? "Watching the roads ahead live." : "Checking the roads ahead every 15 seconds."}{live.checked_at ? ` Last checked ${formatClock(live.checked_at)}.` : ""}</p>}
        {trip.error && <p className="text-[10px] text-red-300">{trip.error}</p>}
      </article>}

      {proposal && <article role="alert" aria-label="Route warning" className="space-y-2 border border-amber-400/70 bg-amber-500/10 p-3 text-xs">
        <h2 className="flex items-center gap-2 text-sm font-black text-amber-200"><AlertTriangle size={14} />{PROPOSAL_TITLES[proposal.kind]}</h2>
        <p className="text-slate-100">{proposal.message}</p>
        {proposal.blockage && <p className="text-slate-300">Road: <b>{proposal.blockage.road}</b>{causeLabel(proposal.blockage.cause) ? `, ${causeLabel(proposal.blockage.cause)?.toLowerCase()}` : ""}{proposal.blockage.expected_end_at ? `, expected to reopen ${formatWhen(proposal.blockage.expected_end_at)}` : ""}.</p>}
        {proposal.new_eta && <p className="text-slate-300">Arrival: <s className="text-slate-500">{formatClock(proposal.old_eta)}</s> → <b>{formatClock(proposal.new_eta)}</b>{proposal.saving_s !== null && proposal.saving_s > 0 ? ` (${formatMin(proposal.saving_s)} sooner)` : ""}{proposal.saving_s !== null && proposal.saving_s < 0 ? ` (${formatMin(-proposal.saving_s)} later, but your road is closed)` : ""}</p>}
        {proposal.retry_after && <p className="text-slate-300">A way through should open around {formatClock(proposal.retry_after)}. Waiting may help.</p>}
        <div className="flex gap-2">
          {proposal.route && <button type="button" onClick={() => answer("accept", proposal.id)} className="border border-emerald-400 px-2 py-1 font-bold text-emerald-200">Take new route</button>}
          <button type="button" onClick={() => answer("keep", proposal.id)} className="border border-slate-500 px-2 py-1 font-bold text-slate-300">{proposal.kind === "FASTER_ROUTE" ? "Keep my route" : "Keep my route anyway"}</button>
        </div>
        {answerError && <p className="text-red-300">{answerError}</p>}
      </article>}

      <section aria-label="Road updates" className="space-y-1">
        <h2 className="flex items-center gap-1 text-[11px] font-black uppercase text-slate-400"><Construction size={12} />Official road updates</h2>
        {updates.isError && <p className="text-[11px] text-slate-500">Road updates can&apos;t be loaded right now.</p>}
        {updates.data?.length === 0 && <p className="text-[11px] text-slate-500">No closures or restrictions reported by the municipality.</p>}
        {updates.data?.map((u) => <p key={u.id} className="border-l-2 border-red-500/70 pl-2 text-[11px] text-slate-300">
          <b>{u.road_names.join(", ") || "Unnamed road"}</b>: {KIND_LABELS[u.kind as RoadUpdateKind].toLowerCase()}, {CAUSE_LABELS[u.cause].toLowerCase()}.
          {u.status === "PLANNED" ? ` Starts ${formatWhen(u.starts_at)}.` : ""} Expected to end {formatWhen(u.expected_end_at)}. <span className="text-slate-500">Updated {formatWhen(u.updated_at)}.</span>
        </p>)}
      </section>
      {status.isError && <p role="alert" className="text-[11px] text-red-200">{status.error.message}</p>}
      {status.data && <p className="text-[10px] text-slate-500">Map version {status.data.import_version ?? "unknown"}{status.data.osm_base ? `, OpenStreetMap data from ${status.data.osm_base.slice(0, 10)}` : ""}.</p>}
    </aside>
    <p className="absolute bottom-1 right-12 z-10 bg-[#0a1016]/90 px-2 py-0.5 text-[10px] text-slate-300">Roads and map: {OSM_CREDIT}</p>
  </section>;
}
