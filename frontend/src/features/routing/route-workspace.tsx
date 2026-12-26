"use client";

import { useEffect, useMemo, useState } from "react";
import { AlertTriangle, ArrowDownUp, CheckCircle2, CloudRain, Crosshair, Flag, Gauge, Layers3, LocateFixed, Navigation, Play, RotateCcw, Send, ShieldCheck, Timer, X } from "lucide-react";
import { useEvidenceSubmission, useRiskGrid, useRouteComparison, useRoutingContext } from "@/hooks/use-routing";
import { activateClosure, reopenRoad } from "@/lib/api/routing";
import type { Coordinate, NowcastFrame, RouteResult } from "@/types/routing";
import { RoutingMap } from "./routing-map";
import { useLang } from "@/lib/i18n";

/** Shown when saving road evidence fails; what the person typed stays in the form. */
export const EVIDENCE_SEND_FAILED = { en: "Couldn't send this. Please try again.", ne: "यो पठाउन सकिएन। कृपया फेरि प्रयास गर्नुहोस्।" } as const;

const frames: NowcastFrame[] = ["-3H", "-1H", "NOW", "+1H", "+3H", "+6H"];
const formatKm = (m: number) => `${(m / 1000).toFixed(1)} km`;
const formatMin = (s: number) => `${Math.round(s / 60)} min`;

export function RouteWorkspace() {
  const context = useRoutingContext();
  const compare = useRouteComparison();
  const evidence = useEvidenceSubmission();
  const [tab, setTab] = useState<"route" | "nowcast">("route");
  const [frame, setFrame] = useState<NowcastFrame>("NOW");
  const grid = useRiskGrid(frame);
  const [origin, setOrigin] = useState<Coordinate>({ lat: 27.6931, lon: 85.2811 });
  const [destination, setDestination] = useState<Coordinate>({ lat: 27.6907, lon: 85.319 });
  const [originName, setOriginName] = useState("Kalanki");
  const [destinationName, setDestinationName] = useState("Thapathali");
  const [pick, setPick] = useState<"origin" | "destination">("destination");
  const [roads, setRoads] = useState(true);
  const [risk, setRisk] = useState(true);
  const [closed, setClosed] = useState(false);
  const [navigationIndex, setNavigationIndex] = useState<number>();
  const [reportOpen, setReportOpen] = useState(false);
  const [condition, setCondition] = useState("IMPASSABLE");
  const [notes, setNotes] = useState("");
  const result = compare.data;
  const activeRoute: RouteResult | undefined = result?.safest;

  useEffect(() => {
    if (navigationIndex === undefined || !activeRoute || navigationIndex >= activeRoute.geometry.coordinates.length - 1) return;
    const timer = window.setTimeout(() => setNavigationIndex((value) => (value ?? 0) + 1), 1200);
    return () => window.clearTimeout(timer);
  }, [navigationIndex, activeRoute]);
  const navPoint = navigationIndex === undefined ? undefined : activeRoute?.geometry.coordinates[navigationIndex];
  const place = (name: string, target: "origin" | "destination") => {
    const item = context.data?.presets.find((p) => p.name === name); if (!item) return;
    (target === "origin" ? setOrigin : setDestination)({ lat: item.lat, lon: item.lon });
    (target === "origin" ? setOriginName : setDestinationName)(name);
  };
  const find = () => compare.mutate({ origin, destination, frame });
  const toggleClosure = async () => {
    if (closed) await reopenRoad(); else await activateClosure();
    setClosed(!closed); compare.mutate({ origin, destination, frame });
  };
  const selectedRoad = useMemo(() => result?.fastest.road_segments.find((road) => road.physical_segment_id === "balkhu-bridge") ?? result?.fastest.road_segments[0], [result]);

  return <div className="legacy relative h-full min-h-[640px] overflow-hidden bg-[#071016]">
    <RoutingMap context={context.data} grid={grid.data} routes={result} showGrid={risk} showRoads={roads} navigationPoint={navPoint} onPick={(point) => { if (pick === "origin") { setOrigin(point); setOriginName("Map point"); } else { setDestination(point); setDestinationName("Map point"); } }} />
    <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_center,transparent_45%,#07101688_100%)]" />
    <section className="absolute left-3 top-3 z-10 w-[350px] max-w-[calc(100%-24px)] border border-slate-700/80 bg-[#0a1016]/95 shadow-2xl backdrop-blur">
      <div className="grid grid-cols-2 border-b border-slate-800">
        <button onClick={() => setTab("route")} className={`h-11 text-xs font-bold uppercase tracking-[.13em] ${tab === "route" ? "border-b-2 border-cyan-400 text-cyan-300" : "text-slate-500"}`}><Navigation className="mr-2 inline" size={14}/>Route</button>
        <button onClick={() => setTab("nowcast")} className={`h-11 text-xs font-bold uppercase tracking-[.13em] ${tab === "nowcast" ? "border-b-2 border-cyan-400 text-cyan-300" : "text-slate-500"}`}><CloudRain className="mr-2 inline" size={14}/>Nowcast</button>
      </div>
      {tab === "route" ? <div className="p-3">
        <div className="mb-3 flex items-center justify-between"><span className="eyebrow">Flood-aware journey</span><span className="border border-violet-400/40 bg-violet-400/10 px-2 py-1 text-xs font-bold text-violet-300">SIMULATED</span></div>
        {(["origin", "destination"] as const).map((target) => <div key={target} className="mb-2 flex gap-2"><button aria-label={`Pick ${target} on map`} onClick={() => setPick(target)} className={`flex size-10 shrink-0 items-center justify-center border ${pick === target ? "border-cyan-400 text-cyan-300" : "border-slate-700 text-slate-500"}`}>{target === "origin" ? <LocateFixed size={15}/> : <Flag size={15}/>}</button><select aria-label={target} value={target === "origin" ? originName : destinationName} onChange={(event) => place(event.target.value, target)} className="h-10 min-w-0 flex-1 border border-slate-700 bg-slate-950 px-2 text-xs text-slate-200"><option>Map point</option>{context.data?.presets.map((preset) => <option key={preset.name}>{preset.name}</option>)}</select></div>)}
        <button aria-label="Swap origin and destination" onClick={() => { setOrigin(destination); setDestination(origin); setOriginName(destinationName); setDestinationName(originName); }} className="absolute right-5 top-[109px] flex size-7 items-center justify-center border border-slate-700 bg-slate-900 text-slate-400 hover:text-cyan-300"><ArrowDownUp size={13}/></button>
        <div className="mt-3 flex gap-2"><button onClick={find} disabled={compare.isPending} className="h-10 flex-1 bg-cyan-400 text-xs font-black uppercase tracking-wider text-slate-950 hover:bg-cyan-300 disabled:opacity-50"><Crosshair className="mr-2 inline" size={14}/>{compare.isPending ? "Calculating…" : "Compare routes"}</button><button aria-label="Toggle demo closure" onClick={toggleClosure} className={`size-10 border ${closed ? "border-red-400 bg-red-400/10 text-red-300" : "border-slate-700 text-slate-400"}`}>{closed ? <RotateCcw className="m-auto" size={15}/> : <AlertTriangle className="m-auto" size={15}/>}</button></div>
        {compare.error && <p className="mt-3 border border-red-500/40 bg-red-500/10 p-2 text-xs text-red-300">{compare.error.message}</p>}
      </div> : <div className="p-3"><p className="mb-3 text-xs leading-5 text-slate-400">Explore modelled susceptibility across observed windows and forecast horizons.</p><div className="grid grid-cols-6 gap-1">{frames.map((value) => <button key={value} onClick={() => setFrame(value)} className={`h-9 border text-xs font-bold ${frame === value ? "border-cyan-400 bg-cyan-400/10 text-cyan-300" : "border-slate-800 text-slate-500"}`}>{value}</button>)}</div><div className="mt-3 border border-amber-400/30 bg-amber-400/[.06] p-3 text-xs leading-4 text-amber-100"><b>{frame.startsWith("+") ? "PREDICTED" : frame.startsWith("-") ? "OBSERVED WINDOW" : "MODELLED CURRENT"}</b><br/>{grid.data?.metadata.disclaimer}</div></div>}
    </section>
    <div className="absolute right-3 top-3 z-10 flex flex-col gap-2"><button onClick={() => setRoads(!roads)} className={`flex h-9 items-center gap-2 border bg-[#0a1016]/95 px-3 text-xs font-bold uppercase ${roads ? "border-cyan-500/50 text-cyan-300" : "border-slate-700 text-slate-500"}`}><Layers3 size={13}/>Road risk</button><button onClick={() => setRisk(!risk)} className={`flex h-9 items-center gap-2 border bg-[#0a1016]/95 px-3 text-xs font-bold uppercase ${risk ? "border-amber-500/50 text-amber-300" : "border-slate-700 text-slate-500"}`}><CloudRain size={13}/>Risk grid</button></div>
    {result && <RouteCards result={result} frame={frame} navigationIndex={navigationIndex} setNavigationIndex={setNavigationIndex} onReport={() => setReportOpen(true)} />}
    {navigationIndex !== undefined && activeRoute && <div className="absolute left-1/2 top-3 z-20 w-[310px] -translate-x-1/2 border border-cyan-400/50 bg-[#071016]/95 p-3 text-center shadow-2xl"><div className="text-xs font-black uppercase tracking-[.15em] text-violet-300">Simulated navigation</div><div className="mt-1 font-bold">Continue on {activeRoute.road_segments[Math.min(navigationIndex, activeRoute.road_segments.length - 1)]?.name}</div><div className="mt-1 text-xs text-slate-500">Progress follows calculated route geometry</div></div>}
    {reportOpen && <EvidenceDialog roadId={selectedRoad?.physical_segment_id ?? "balkhu-bridge"} roadName={selectedRoad?.name ?? "Selected road"} condition={condition} setCondition={setCondition} notes={notes} setNotes={setNotes} close={() => setReportOpen(false)} evidence={evidence} />}
    <div className="absolute bottom-1 left-2 z-10 text-xs text-slate-400">{context.data?.attribution} · {context.data?.topology_source}</div>
  </div>;
}

function RouteCards({ result, frame, navigationIndex, setNavigationIndex, onReport }: { result: NonNullable<ReturnType<typeof useRouteComparison>["data"]>; frame: NowcastFrame; navigationIndex?: number; setNavigationIndex: (value?: number) => void; onReport: () => void }) {
  return <section className="absolute bottom-3 left-3 right-3 z-10 grid gap-2 lg:left-[365px] lg:grid-cols-[1fr_1fr_270px]">
    {[result.fastest, result.safest].map((route) => <article key={route.mode} className={`border bg-[#0a1016]/95 p-3 backdrop-blur ${route.mode === "SAFEST" ? "border-cyan-400/60" : "border-slate-700"}`}><div className="flex items-center justify-between"><span className="eyebrow">{route.mode === "SAFEST" ? "Recommended safest" : "Fastest"}</span><span className={`text-xs font-black ${route.risk_score > .5 ? "text-red-300" : "text-emerald-300"}`}>RISK {Math.round(route.risk_score * 100)}</span></div><div className="mt-2 flex gap-5 text-lg font-black"><span>{formatMin(route.duration_seconds)}</span><span>{formatKm(route.distance_m)}</span></div><p className="mt-2 line-clamp-2 text-xs leading-4 text-slate-400">{route.explanation[0]?.message}</p>{route.mode === "SAFEST" && <button onClick={() => setNavigationIndex(navigationIndex === undefined ? 0 : undefined)} className="mt-2 h-8 w-full border border-cyan-500/40 text-xs font-bold uppercase text-cyan-300"><Play className="mr-1 inline" size={12}/>{navigationIndex === undefined ? "Start navigation" : "Stop navigation"}</button>}</article>)}
    <article className="border border-slate-700 bg-[#0a1016]/95 p-3 backdrop-blur"><span className="eyebrow">Route intelligence</span><div className="mt-2 space-y-2 text-xs text-slate-400"><p><ShieldCheck className="mr-2 inline text-emerald-300" size={13}/>{Math.round(result.comparison.risk_reduction * 100)} risk points reduced</p><p><Timer className="mr-2 inline text-amber-300" size={13}/>{formatMin(Math.abs(result.comparison.duration_delta_seconds))} safety trade-off</p><p><Gauge className="mr-2 inline text-cyan-300" size={13}/>{frame} assessment frame</p></div><button onClick={onReport} className="mt-3 h-8 w-full border border-slate-600 text-xs font-bold uppercase text-slate-300">Report road condition</button></article>
  </section>;
}

function EvidenceDialog({ roadId, roadName, condition, setCondition, notes, setNotes, close, evidence }: { roadId: string; roadName: string; condition: string; setCondition: (value: string) => void; notes: string; setNotes: (value: string) => void; close: () => void; evidence: ReturnType<typeof useEvidenceSubmission> }) {
  const lang = useLang();
  return <div className="absolute inset-0 z-30 flex items-center justify-center bg-black/70 p-4"><form onSubmit={(event) => { event.preventDefault(); evidence.mutate({ road_segment_id: roadId, condition, notes }); }} className="w-full max-w-md border border-slate-700 bg-[#0d141b] p-4 shadow-2xl"><div className="flex items-center justify-between"><div><span className="eyebrow">Citizen road evidence</span><h2 className="mt-1 text-lg font-black">{roadName}</h2></div><button type="button" onClick={close} aria-label="Close"><X size={17}/></button></div><p className="mt-3 border border-amber-400/30 bg-amber-400/[.06] p-2 text-xs text-amber-100">Reports are unverified and enter the moderation queue as PENDING. They never self-verify a closure.</p><label className="mt-3 block text-xs font-bold uppercase text-slate-500">Condition<select value={condition} onChange={(event) => setCondition(event.target.value)} className="mt-1 h-10 w-full border border-slate-700 bg-slate-950 px-2 text-slate-200"><option>PASSABLE</option><option>SHALLOW</option><option>DIFFICULT</option><option>DANGEROUS</option><option>IMPASSABLE</option></select></label><label className="mt-3 block text-xs font-bold uppercase text-slate-500">Notes<textarea value={notes} onChange={(event) => setNotes(event.target.value)} className="mt-1 h-20 w-full border border-slate-700 bg-slate-950 p-2 text-xs normal-case text-slate-200" placeholder="What can you observe?"/></label><button disabled={evidence.isPending} className="mt-3 h-10 w-full bg-cyan-400 text-xs font-black uppercase text-slate-950"><Send className="mr-2 inline" size={13}/>Submit evidence</button>{evidence.data && <p className="mt-3 flex items-center gap-2 text-xs text-emerald-300"><CheckCircle2 size={14}/>Submitted with status {evidence.data.verification_status}</p>}{evidence.isError && <p role="alert" data-testid="evidence-send-failed" className="mt-3 flex items-center gap-2 text-xs text-red-300"><AlertTriangle size={14}/>{EVIDENCE_SEND_FAILED[lang]}</p>}</form></div>;
}
