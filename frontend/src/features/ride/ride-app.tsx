"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { ArrowLeft, Check, Construction, LocateFixed, MapPin, Moon, Radio, Search, ShieldCheck, Sun, X } from "lucide-react";
import { getPublicRoadUpdates, postTripPosition } from "@/lib/api/road-updates";
import { nearestPlace } from "@/lib/api/places";
import { CAUSE_LABELS, KIND_LABELS, type PublicRoadUpdate } from "@/types/road-updates";
import type { Stop } from "@/types/places";
import type { Coordinate, LiveRoute, Vehicle } from "@/types/routing";
import { useTheme } from "@/features/map/theme";
import { formatClock, formatWhen, localInputToIso, updatesToFeatures } from "@/features/road-updates/geo";
import { useLiveTrip } from "@/features/routing/use-live-trip";
import { bearing, cumulative, pointAt, type LonLat } from "./geo";
import { TurnBanner, TurnList } from "./navigation-ui";
import { routeProgress } from "./progress";
import { RerouteBanner } from "./reroute-banner";
import { RideMap, type CameraMode, type MapClosure, type MapRoute, type UserDot } from "./ride-map";
import { RouteChoice, type RouteKind } from "./route-choice";
import { closureIconPoint, closuresOnRoute, formatKm, formatMin, sameRoute } from "./route-options";
import { gpsStop, SearchPanel, type Field } from "./search-panel";
import { Sheet, type SnapName } from "./sheet";
import { bannerText, buildManeuvers } from "./turns";
import { useGeolocation } from "./use-geolocation";
import { useIsDesktop } from "./use-media";
import { useRecentPlaces } from "./use-recent-places";
import { useRouteOptions } from "./use-route-options";

type Screen = "home" | "search" | "pick" | "choose" | "preview" | "navigate";
const POSITION_EVERY_MS = 10_000;
const toCoord = (s?: Stop): Coordinate | undefined => (s ? { lat: s.lat, lon: s.lon } : undefined);
const updateLabel = (u: PublicRoadUpdate) => `${u.road_names.join(", ") || "Unnamed road"}: ${KIND_LABELS[u.kind].toLowerCase()}, ${CAUSE_LABELS[u.cause].toLowerCase()}`;

/**
 * The /route page as a ride-hailing style map: search, choose how to travel,
 * preview, then turn-by-turn navigation with live warnings about the road ahead.
 */
export function RideApp() {
  const desktop = useIsDesktop();
  const [theme, setTheme] = useTheme();
  const dark = theme === "dark";
  const gps = useGeolocation();
  const { recent, remember } = useRecentPlaces();
  const [screen, setScreen] = useState<Screen>("home");
  const [field, setField] = useState<Field>("to");
  const [from, setFrom] = useState<Stop>();
  const [to, setTo] = useState<Stop>();
  const [pickAt, setPickAt] = useState<Coordinate>();
  const [vehicle, setVehicle] = useState<Vehicle>("MOTORCYCLE");
  const [kind, setKind] = useState<RouteKind>("fastest");
  const [departInput, setDepartInput] = useState("");
  const [snap, setSnap] = useState<SnapName>("half");
  const [sheetInset, setSheetInset] = useState({ bottom: 0, left: 0 });
  const [recenter, setRecenter] = useState(0);
  const [trip, setTrip] = useState<{ id: string; route: LiveRoute }>();
  const departAt = localInputToIso(departInput) ?? undefined;

  const updates = useQuery({ queryKey: ["public-road-updates"], queryFn: getPublicRoadUpdates, refetchInterval: 60_000, retry: false });
  const options = useRouteOptions(toCoord(from), toCoord(to), vehicle, departAt, screen === "choose" || screen === "preview");
  const fast = options.fastest[vehicle].data;
  const safe = options.safer.data;
  const distinct = !!fast && !!safe && !sameRoute(fast, safe);
  const chosen = kind === "safer" && distinct ? safe : fast;

  // ------------------------------------------------------------ choosing stops
  const go = (next: Screen, nextSnap: SnapName = "half") => { setScreen(next); setSnap(nextSnap); };
  const openSearch = (f: Field) => { setField(f); go("search", "full"); };
  const choose = useCallback((f: Field, stop: Stop) => {
    if (stop.source !== "gps") remember(stop);
    if (f === "from") {
      setFrom(stop);
      if (to) go("choose"); else setField("to");
      return;
    }
    setTo(stop);
    let start = from;
    if (!start && gps.fix) { start = gpsStop(gps.fix); setFrom(start); }
    if (start) { setKind("fastest"); go("choose"); } else setField("from");
  }, [from, to, gps.fix, remember]);

  const nearest = useQuery({
    queryKey: ["nearest-place", pickAt ? `${pickAt.lat.toFixed(4)},${pickAt.lon.toFixed(4)}` : ""],
    queryFn: ({ signal }) => nearestPlace(pickAt!, signal),
    enabled: screen === "pick" && !!pickAt,
    retry: false,
    staleTime: 60_000,
  });
  const confirmPick = () => {
    if (!pickAt) return;
    const near = nearest.data;
    choose(field, { name: near ? `Near ${near.name}` : "Pinned point", detail: `${pickAt.lat.toFixed(5)}, ${pickAt.lon.toFixed(5)}`, lat: pickAt.lat, lon: pickAt.lon, source: "map" });
  };

  // ------------------------------------------------------------ navigation
  const live = useLiveTrip(trip?.id);
  const route = trip?.route;
  const steps = useMemo(() => (route ? buildManeuvers(route.geometry.coordinates, route.road_segments) : []), [route]);
  const gpsOn = gps.status === "ok" && !!gps.fix;
  const position: { at: LonLat; estimated: boolean } | null = useMemo(() => {
    if (!route) return null;
    if (gpsOn && gps.fix) return { at: [gps.fix.lon, gps.fix.lat], estimated: false };
    // No GPS: place the dot by the server's trip clock, and say so on screen.
    const line = route.geometry.coordinates.map((c) => [c[0], c[1]] as LonLat);
    const cum = cumulative(line);
    const total = cum[cum.length - 1];
    const s = live.status;
    const share = s && s.progress_s + s.remaining_s > 0 ? s.progress_s / (s.progress_s + s.remaining_s) : 0;
    return { at: pointAt(line, cum, total * Math.min(1, Math.max(0, share))), estimated: true };
  }, [route, gpsOn, gps.fix, live.status]);
  const progress = useMemo(() => (route && position ? routeProgress(route.geometry.coordinates, route.duration_seconds, steps, position.at) : null), [route, position, steps]);
  const heading = useMemo(() => {
    if (gps.fix?.heading !== null && gps.fix?.heading !== undefined && gpsOn) return gps.fix.heading;
    if (!route || !progress) return null;
    const line = route.geometry.coordinates.map((c) => [c[0], c[1]] as LonLat);
    const cum = cumulative(line);
    return bearing(progress.snapped, pointAt(line, cum, Math.min(cum[cum.length - 1], progress.along + 25)));
  }, [gps.fix, gpsOn, route, progress]);

  // Tell the server where the traveller is, so it judges the road still ahead from there.
  const fixRef = useRef(gps.fix);
  useEffect(() => { fixRef.current = gps.fix; }, [gps.fix]);
  useEffect(() => {
    if (!trip || screen !== "navigate" || !gpsOn) return;
    const send = () => { const f = fixRef.current; if (f) postTripPosition(trip.id, { lat: f.lat, lon: f.lon }).catch(() => undefined); };
    send();
    const timer = setInterval(send, POSITION_EVERY_MS);
    return () => clearInterval(timer);
  }, [trip, screen, gpsOn]);

  const start = () => {
    if (!chosen) return;
    if (to) remember(to);
    gps.start();
    setTrip({ id: chosen.id, route: chosen });
    go("navigate", "peek");
  };
  const end = () => { setTrip(undefined); setTo(undefined); go("home"); };
  const planAgainFromHere = () => {
    if (gps.fix) setFrom(gpsStop(gps.fix));
    setTrip(undefined);
    setKind("fastest");
    go("choose");
  };
  const accept = async (id: string) => { const next = await live.accept(id); if (next?.route && trip) setTrip({ id: trip.id, route: next.route }); };
  const keep = async (id: string) => { await live.keep(id); };

  // ------------------------------------------------------------ map data
  const activeUpdates = useMemo(() => (updates.data ?? []).filter((u) => u.status !== "ENDED"), [updates.data]);
  const closureLines = useMemo(() => updatesToFeatures(activeUpdates), [activeUpdates]);
  const closureIcons = useMemo<MapClosure[]>(() => activeUpdates.flatMap((u) => {
    const at = closureIconPoint(u);
    return at ? [{ id: u.id, at, label: updateLabel(u), planned: u.status === "PLANNED" }] : [];
  }), [activeUpdates]);
  const onRoute = useMemo(() => (screen === "preview" && chosen ? closuresOnRoute(chosen, activeUpdates) : []), [screen, chosen, activeUpdates]);
  const proposal = live.status?.proposal ?? null;
  const blocked = !!live.status && live.status.state !== "OK";

  const mapRoutes = useMemo<MapRoute[]>(() => {
    if (screen === "navigate" && route) return [{ id: route.id, coordinates: route.geometry.coordinates, selected: true, blocked }];
    if (screen === "preview" && chosen) return [{ id: chosen.id, coordinates: chosen.geometry.coordinates, selected: true }];
    if (screen === "choose" && fast) {
      const list: MapRoute[] = [{ id: fast.id, coordinates: fast.geometry.coordinates, selected: !(kind === "safer" && distinct), label: "Fastest" }];
      if (distinct && safe) list.push({ id: safe.id, coordinates: safe.geometry.coordinates, selected: kind === "safer", label: "Safer" });
      return list;
    }
    return [];
  }, [screen, route, chosen, fast, safe, kind, distinct, blocked]);

  const user: UserDot | undefined = screen === "navigate" && progress && position
    ? { lat: (position.estimated ? progress.snapped : position.at)[1], lon: (position.estimated ? progress.snapped : position.at)[0], heading, estimated: position.estimated }
    : gps.fix ? { lat: gps.fix.lat, lon: gps.fix.lon, heading: gps.fix.heading, accuracy: gps.fix.accuracy } : undefined;
  const camera: CameraMode = screen === "navigate" ? "follow" : screen === "choose" || screen === "preview" ? "overview" : "free";
  const showStops = screen === "choose" || screen === "preview" || screen === "navigate";
  const homeInset = desktop ? { bottom: 0, left: 416 } : { bottom: 110, left: 0 };
  const inset = screen === "home" ? homeInset : screen === "pick" && !desktop ? { bottom: 150, left: 0 } : sheetInset;
  const near = gps.fix ? { lat: gps.fix.lat, lon: gps.fix.lon } : undefined;

  const round = `flex h-12 w-12 items-center justify-center rounded-full shadow-lg ${dark ? "bg-slate-900 text-slate-100" : "bg-white text-slate-900"}`;
  const muted = dark ? "text-slate-400" : "text-slate-500";

  const whereTo = <button type="button" onClick={() => openSearch("to")} className={`flex h-14 w-full items-center gap-3 rounded-2xl px-4 text-left text-base font-semibold shadow-lg ${dark ? "bg-slate-800 text-slate-100" : "bg-white text-slate-900 ring-1 ring-slate-200"}`}>
    <Search size={20} className="text-blue-600" />Where to?
  </button>;
  const updatesList = <section aria-label="Road updates" className="flex flex-col gap-2">
    <h2 className={`flex items-center gap-1 text-xs font-semibold uppercase tracking-wide ${muted}`}><Construction size={14} />Official road updates</h2>
    {updates.isError && <p className={`text-sm ${muted}`}>Road updates can&apos;t be loaded right now.</p>}
    {updates.data && activeUpdates.length === 0 && <p className={`text-sm ${muted}`}>No closures or restrictions reported by the municipality.</p>}
    {activeUpdates.map((u) => <p key={u.id} className="border-l-4 border-rose-500 pl-2 text-sm">
      {updateLabel(u)}.{u.status === "PLANNED" ? ` Starts ${formatWhen(u.starts_at)}.` : ""} <span className={muted}>Expected to end {formatWhen(u.expected_end_at)}.</span>
    </p>)}
  </section>;

  return <div className={`fixed inset-0 overflow-hidden ${dark ? "bg-slate-950 text-slate-100" : "bg-slate-100 text-slate-900"}`}>
    <RideMap theme={theme} routes={mapRoutes} proposed={screen === "navigate" ? proposal?.route?.geometry.coordinates : undefined}
      closureLines={closureLines} closures={closureIcons}
      origin={showStops ? toCoord(screen === "navigate" ? undefined : from) : undefined}
      destination={showStops ? toCoord(to) : undefined}
      user={user} camera={camera} inset={inset} recenter={recenter} pick={screen === "pick"} onPickMove={setPickAt}
      onSelectRoute={(id) => setKind(safe && id === safe.id && distinct ? "safer" : "fastest")} />

    {screen === "home" && <Link href="/official" className={`absolute left-3 top-3 z-10 flex h-10 items-center gap-1.5 rounded-full px-3 text-xs font-semibold shadow-lg md:left-[432px] ${dark ? "bg-slate-900 text-slate-200" : "bg-white text-slate-700"}`}><ShieldCheck size={15} />Municipal staff</Link>}

    {/* Map buttons */}
    <div className={`absolute right-3 z-10 flex flex-col gap-2 ${screen === "navigate" && !desktop ? "top-36" : "top-3"}`}>
      <button type="button" onClick={() => setTheme(dark ? "light" : "dark")} aria-label={dark ? "Use the light map" : "Use the dark map"} className={round}>{dark ? <Sun size={20} /> : <Moon size={20} />}</button>
      {(screen === "home" || screen === "navigate") && <button type="button" onClick={() => { gps.start(); setRecenter((n) => n + 1); }} aria-label="Show my location" className={round}><LocateFixed size={20} /></button>}
    </div>

    {screen === "home" && (desktop
      ? <Sheet desktop dark={dark} label="Plan a trip" snap="half" onSnapChange={setSnap} onInset={setSheetInset} header={<h1 className="mb-1 text-xl font-black tracking-tight">Civix <span className={`text-sm font-semibold ${muted}`}>Kathmandu Valley roads</span></h1>}>
          <div className="flex flex-col gap-4">{whereTo}{updatesList}</div>
        </Sheet>
      : <div className="absolute inset-x-3 bottom-[max(1rem,env(safe-area-inset-bottom))] z-20 flex flex-col gap-2">
          {activeUpdates.length > 0 && <details className={`rounded-2xl px-4 py-2 text-sm shadow-lg ${dark ? "bg-slate-900" : "bg-white"}`}>
            <summary className="flex min-h-9 cursor-pointer items-center gap-2 font-semibold"><Construction size={16} className="text-rose-500" />{activeUpdates.length} official road {activeUpdates.length === 1 ? "update" : "updates"}</summary>
            <div className="max-h-48 overflow-y-auto pb-2">{updatesList}</div>
          </details>}
          {whereTo}
        </div>)}

    {screen === "search" && <Sheet desktop={desktop} dark={dark} label="Search" snap="full" onSnapChange={() => undefined} onInset={setSheetInset}>
      <SearchPanel dark={dark} field={field} from={from} to={to} near={near} gps={gps} recent={recent}
        onField={setField} onChoose={choose} onPickOnMap={(f) => { setField(f); setScreen("pick"); }} onBack={() => go(to && from ? "choose" : "home")} />
    </Sheet>}

    {screen === "pick" && <div className={`absolute z-20 flex flex-col gap-3 rounded-2xl p-4 shadow-2xl ${dark ? "bg-slate-900" : "bg-white"} ${desktop ? "left-4 top-4 w-[400px]" : "inset-x-3 bottom-[max(1rem,env(safe-area-inset-bottom))]"}`}>
      <div className="flex items-center gap-2">
        <button type="button" onClick={() => go("search", "full")} aria-label="Back to search" className="flex h-11 w-11 items-center justify-center rounded-full"><ArrowLeft size={22} /></button>
        <div className="min-w-0">
          <p className={`text-xs ${muted}`}>Move the map to put the pin on your {field === "from" ? "start" : "destination"}</p>
          <p className="truncate text-sm font-bold"><MapPin size={14} className="mr-1 inline" />{nearest.data ? `Near ${nearest.data.name}` : pickAt ? `${pickAt.lat.toFixed(5)}, ${pickAt.lon.toFixed(5)}` : "…"}</p>
        </div>
      </div>
      <button type="button" disabled={!pickAt} onClick={confirmPick} className="flex h-14 items-center justify-center gap-2 rounded-2xl bg-blue-600 text-base font-bold text-white disabled:opacity-40"><Check size={20} />Set as {field === "from" ? "start" : "destination"}</button>
    </div>}

    {screen === "choose" && <Sheet desktop={desktop} dark={dark} label="Choose a route" snap={snap} onSnapChange={setSnap} onInset={setSheetInset}>
      <RouteChoice dark={dark} from={from} to={to} vehicle={vehicle} fastest={options.fastest} safer={options.safer} kind={kind} departInput={departInput}
        onVehicle={(v) => { setVehicle(v); setKind("fastest"); }} onKind={setKind} onDepart={setDepartInput}
        onContinue={() => go("preview", "peek")} onBack={() => openSearch("to")} onEditStops={() => openSearch("to")} />
    </Sheet>}

    {screen === "preview" && chosen && <Sheet desktop={desktop} dark={dark} label="Route preview" snap={snap} onSnapChange={setSnap} onInset={setSheetInset}>
      <div className="flex flex-col gap-3">
        <div className="flex items-center gap-2">
          <button type="button" onClick={() => go("choose")} aria-label="Back to route choice" className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full"><ArrowLeft size={22} /></button>
          <div className="min-w-0 flex-1">
            <p className="text-2xl font-black">{formatMin(chosen.duration_seconds)} <span className={`text-base font-semibold ${muted}`}>{formatKm(chosen.distance_m)}</span></p>
            <p className={`truncate text-xs ${muted}`}>{chosen.arrive_at ? `Arrive about ${formatClock(chosen.arrive_at)} · ` : ""}{kind === "safer" && distinct ? "Safer route" : "Fastest route"} to {to?.name}</p>
          </div>
        </div>
        <section aria-label="Closures on the way" className="flex flex-col gap-1">
          {onRoute.length === 0 && !(chosen.explanation ?? []).some((e) => e.type === "SLOW_ROAD")
            ? <p className={`text-sm ${muted}`}>No official road updates on this route.</p>
            : <>
                {(chosen.explanation ?? []).filter((e) => e.type === "SLOW_ROAD").map((e) => <p key={e.message} className="rounded-xl bg-amber-50 p-2 text-sm text-amber-900">{e.message}</p>)}
                {onRoute.map((c) => <p key={c.id} className="rounded-xl bg-rose-50 p-2 text-sm text-rose-900"><b>{c.road}</b>: {KIND_LABELS[c.kind].toLowerCase()}, {CAUSE_LABELS[c.cause].toLowerCase()}{c.status === "PLANNED" ? `, starts ${formatWhen(c.starts_at)}` : ""}. Expected to end {formatWhen(c.expected_end_at)}.</p>)}
              </>}
        </section>
        <button type="button" onClick={start} className="h-14 rounded-2xl bg-emerald-600 text-lg font-black text-white">Start</button>
      </div>
    </Sheet>}

    {screen === "navigate" && route && progress && <>
      <div className={`absolute z-30 flex flex-col gap-2 ${desktop ? "left-[432px] right-20 top-4 max-w-lg" : "inset-x-3 top-[max(0.75rem,env(safe-area-inset-top))]"}`}>
        {progress.next && <TurnBanner step={progress.next} metres={progress.toNextM} text={bannerText(progress.next, progress.toNextM)} />}
        {proposal && <RerouteBanner proposal={proposal} onAccept={accept} onKeep={keep} />}
        {!proposal && blocked && live.status?.blockage && <p role="alert" className="rounded-2xl bg-rose-600 p-3 text-sm font-semibold text-white">This route can&apos;t be used: {live.status.blockage.message}</p>}
        {!position?.estimated && progress.offRoute && <div role="alert" className="flex items-center gap-2 rounded-2xl bg-slate-900 p-3 text-sm text-white">
          <span className="flex-1">You&apos;re about {Math.round(progress.offRouteM)} m off the route.</span>
          <button type="button" onClick={planAgainFromHere} className="h-10 rounded-xl bg-white px-3 font-bold text-slate-900">Plan again</button>
        </div>}
      </div>
      <Sheet desktop={desktop} dark={dark} label="Trip" snap={snap} onSnapChange={setSnap} onInset={setSheetInset}
        header={<div className="flex items-center gap-3 pb-2">
          <div className="min-w-0 flex-1" aria-label="Trip summary">
            <p className="text-2xl font-black text-emerald-600">{formatMin(live.status?.remaining_s ?? progress.remainingS)}</p>
            <p className={`text-sm ${muted}`}>{formatKm(progress.remainingM)} · arrive {formatClock(live.status?.eta ?? route.arrive_at)}</p>
          </div>
          <button type="button" onClick={end} aria-label="End trip" className="flex h-12 items-center gap-1 rounded-2xl bg-rose-600 px-4 font-bold text-white"><X size={18} />End</button>
        </div>}>
        <div className="flex flex-col gap-2">
          {progress.remainingM < 30 && <p className="rounded-xl bg-emerald-50 p-3 text-sm font-semibold text-emerald-900">You have arrived at {to?.name}.</p>}
          {position?.estimated && <p className="rounded-xl bg-amber-50 p-2 text-xs text-amber-900">No GPS, so your position is estimated from the trip clock. Turn on location for real directions.</p>}
          <p className={`flex items-center gap-1 text-xs ${muted}`}><Radio size={12} />{live.channel === "stream" ? "Watching the roads ahead live." : "Checking the roads ahead every 15 seconds."}</p>
          {live.error && <p className="text-xs text-rose-500">{live.error}</p>}
          <TurnList steps={steps} currentAt={progress.along} dark={dark} />
        </div>
      </Sheet>
    </>}
  </div>;
}
