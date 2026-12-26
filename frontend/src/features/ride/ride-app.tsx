"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { ArrowLeft, Bell, Check, Construction, Flag, Globe2, Layers, LocateFixed, MapPin, Moon, Radio, Search, Sun, X } from "lucide-react";
import { LangToggle } from "@/components/ui/lang-toggle";
import { ReportPanel } from "@/features/report/report-panel";
import { useT } from "@/lib/i18n";
import { getOverview } from "@/lib/api/overview";
import { getPublicRoadUpdates, postTripPosition } from "@/lib/api/road-updates";
import { nearestPlace } from "@/lib/api/places";
import { CAUSE_LABELS, KIND_LABELS, type PublicRoadUpdate } from "@/types/road-updates";
import type { Stop } from "@/types/places";
import type { Coordinate, LiveRoute, Vehicle } from "@/types/routing";
import { type MapTheme } from "@/features/map/style";
import { useResolvedTheme } from "@/lib/theme";
import { formatClock, formatWhen, localInputToIso, updatesToFeatures } from "@/features/road-updates/geo";
import { useLiveTrip } from "@/features/routing/use-live-trip";
import { bearing, cumulative, pointAt, type LonLat } from "./geo";
import { RoadLegend, RoadStatusCard, type RoadPick } from "./road-status-ui";
import { segmentAtTap, updateTone } from "./road-tone";
import { TurnBanner, TurnList } from "./navigation-ui";
import { routeProgress } from "./progress";
import { RerouteBanner } from "./reroute-banner";
import { RideMap, type CameraMode, type MapClosure, type MapRoute, type UserDot } from "./ride-map";
import { TripAlert } from "./trip-alert";
import { RouteChoice, type RouteKind } from "./route-choice";
import { closureIconPoint, closuresOnRoute, formatKm, formatMin, routePassesNear, sameRoute } from "./route-options";
import { gpsStop, SearchPanel, type Field } from "./search-panel";
import { Sheet, type SnapName } from "./sheet";
import { bannerText, buildManeuvers } from "./turns";
import { useGeolocation } from "./use-geolocation";
import { useIsDesktop } from "./use-media";
import { useRecentPlaces } from "./use-recent-places";
import { useRouteOptions } from "./use-route-options";

type Screen = "home" | "search" | "pick" | "choose" | "preview" | "navigate" | "report" | "report-pick";
const POSITION_EVERY_MS = 10_000;
const toCoord = (s?: Stop): Coordinate | undefined => (s ? { lat: s.lat, lon: s.lon } : undefined);
const updateLabel = (u: PublicRoadUpdate) => `${u.road_names.join(", ") || "Unnamed road"}: ${KIND_LABELS[u.kind].toLowerCase()}, ${CAUSE_LABELS[u.cause].toLowerCase()}`;

/**
 * The /route page as a ride-hailing style map: search, choose how to travel,
 * preview, then turn-by-turn navigation with live warnings about the road ahead.
 */
export function RideApp() {
  const { t } = useT();
  const desktop = useIsDesktop();
  // The map follows the site's light or dark mode unless the traveller flips it here.
  const siteTheme = useResolvedTheme();
  const [mapOverride, setMapOverride] = useState<MapTheme | null>(null);
  const theme: MapTheme = mapOverride ?? siteTheme;
  const setTheme = (next: MapTheme) => setMapOverride(next);
  const dark = theme === "dark";
  const gps = useGeolocation();
  const { recent, remember } = useRecentPlaces();
  // "/route?report=1" (from the city overview) opens straight on the report form.
  const [screen, setScreen] = useState<Screen>(() => (new URLSearchParams(window.location.search).get("report") === "1" ? "report" : "home"));
  const [field, setField] = useState<Field>("to");
  const [from, setFrom] = useState<Stop>();
  const [to, setTo] = useState<Stop>();
  const [pickAt, setPickAt] = useState<Coordinate>();
  const [reportAt, setReportAt] = useState<Coordinate>();
  const [showStatus, setShowStatus] = useState(true);
  const [legendOpen, setLegendOpen] = useState(false);
  const [roadPick, setRoadPick] = useState<RoadPick>();
  const [vehicle, setVehicle] = useState<Vehicle>("MOTORCYCLE");
  const [kind, setKind] = useState<RouteKind>("fastest");
  const [departInput, setDepartInput] = useState("");
  const [snap, setSnap] = useState<SnapName>("half");
  const [sheetInset, setSheetInset] = useState({ bottom: 0, left: 0 });
  const [recenter, setRecenter] = useState(0);
  const [trip, setTrip] = useState<{ id: string; route: LiveRoute }>();
  const departAt = localInputToIso(departInput) ?? undefined;
  // "/route?avoid=lat,lon" (from a problem on the overview): prefer a route that stays away from it.
  const [avoidAt] = useState<Coordinate | undefined>(() => {
    const [lat, lon] = (new URLSearchParams(window.location.search).get("avoid") ?? "").split(",").map(Number);
    return Number.isFinite(lat) && Number.isFinite(lon) ? { lat: lat as number, lon: lon as number } : undefined;
  });

  const updates = useQuery({ queryKey: ["public-road-updates"], queryFn: getPublicRoadUpdates, refetchInterval: 15_000, retry: false });
  // Every road that is not OK, from the city overview (the heatmap and areas are not needed here).
  const overview = useQuery({ queryKey: ["overview", null, "7d"], queryFn: ({ signal }) => getOverview({ window: "7d" }, signal), refetchInterval: 30_000, staleTime: 15_000, retry: false });
  const statusLines = useMemo<GeoJSON.FeatureCollection | undefined>(() => overview.data?.roads?.layer ?? undefined, [overview.data]);
  const statusCount = (overview.data?.roads?.layer?.features.length ?? 0);
  const options = useRouteOptions(toCoord(from), toCoord(to), vehicle, departAt, screen === "choose" || screen === "preview");
  const fast = options.fastest[vehicle].data;
  const safe = options.safer.data;
  const distinct = !!fast && !!safe && !sameRoute(fast, safe);
  const chosen = kind === "safer" && distinct ? safe : fast;
  const avoid = useMemo(() => {
    if (!avoidAt || !fast) return undefined;
    const fastHits = routePassesNear(fast, avoidAt);
    const saferHits = safe && distinct ? routePassesNear(safe, avoidAt) : fastHits;
    return { fastHits, saferHits, saferClear: !!safe && distinct && !saferHits };
  }, [avoidAt, fast, safe, distinct]);
  const avoidApplied = useRef(false);
  useEffect(() => {
    if (avoid?.fastHits && avoid.saferClear && !avoidApplied.current) { avoidApplied.current = true; setKind("safer"); }
  }, [avoid]);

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
    enabled: (screen === "pick" || screen === "report-pick") && !!pickAt,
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
  // On the report screen the GPS position is the starting point, until the person moves it.
  const reportPoint: Coordinate | undefined = reportAt ?? (gps.fix ? { lat: gps.fix.lat, lon: gps.fix.lon } : undefined);
  const accept = async (id: string) => { const next = await live.accept(id); if (next?.route && trip) setTrip({ id: trip.id, route: next.route }); };
  const keep = async (id: string) => { await live.keep(id); };

  // ------------------------------------------------------------ map data
  const activeUpdates = useMemo(() => (updates.data ?? []).filter((u) => u.status !== "ENDED"), [updates.data]);
  const closureLines = useMemo(() => updatesToFeatures(activeUpdates), [activeUpdates]);
  const closureIcons = useMemo<MapClosure[]>(() => activeUpdates.flatMap((u) => {
    const at = closureIconPoint(u);
    return at ? [{ id: u.id, at, label: updateLabel(u), planned: u.status === "PLANNED", tone: ((t) => (t === "FLOOD" || t === "CAUTION" ? t : "CLOSED"))(updateTone(u)) }] : [];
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
  const inset = screen === "home" ? homeInset : (screen === "pick" || screen === "report-pick") && !desktop ? { bottom: 150, left: 0 } : screen === "report-pick" ? { bottom: 0, left: 0 } : sheetInset;
  const near = gps.fix ? { lat: gps.fix.lat, lon: gps.fix.lon } : undefined;

  const round = `flex h-12 w-12 items-center justify-center rounded-full shadow-lg ${dark ? "bg-slate-900 text-slate-100" : "bg-white text-slate-900"}`;
  const muted = dark ? "text-slate-400" : "text-slate-500";

  const whereTo = <button type="button" onClick={() => openSearch("to")} className={`flex h-14 w-full items-center gap-3 rounded-2xl px-4 text-left text-base font-semibold shadow-lg ${dark ? "bg-slate-800 text-slate-100" : "bg-white text-slate-900 ring-1 ring-slate-200"}`}>
    <Search size={20} className="text-brand-600" />{t("whereTo")}
  </button>;
  const updatesList = <section aria-label="Road updates" className="flex flex-col gap-2">
    <h2 className={`flex items-center gap-1 text-xs font-semibold uppercase tracking-wide ${muted}`}><Construction size={14} />Official road updates</h2>
    {updates.isError && <p className={`text-sm ${muted}`}>Road updates can&apos;t be loaded right now.</p>}
    {updates.data && activeUpdates.length === 0 && <p className={`text-sm ${muted}`}>No closures or restrictions reported by the municipality.</p>}
    {activeUpdates.map((u) => <p key={u.id} className="border-l-4 border-rose-500 pl-2 text-sm">
      {updateLabel(u)}.{u.status === "PLANNED" ? ` Starts ${formatWhen(u.starts_at)}.` : ""} <span className={muted}>Expected to end {formatWhen(u.expected_end_at)}.</span>
    </p>)}
  </section>;

  return <div className={`palette-fixed fixed inset-0 overflow-hidden ${dark ? "bg-slate-950 text-slate-100" : "bg-slate-100 text-slate-900"}`}>
    <RideMap theme={theme} routes={mapRoutes} proposed={screen === "navigate" ? proposal?.route?.geometry.coordinates : undefined}
      closureLines={closureLines} closures={closureIcons}
      origin={showStops ? toCoord(screen === "navigate" ? undefined : from) : undefined}
      destination={showStops ? toCoord(to) : undefined}
      user={user} camera={camera} inset={inset} recenter={recenter} pick={screen === "pick" || screen === "report-pick"} onPickMove={(p) => { setPickAt(p); if (screen === "report-pick") setReportAt(p); }}
      showRoadStatus={showStatus} statusLines={statusLines}
      onTapStatusRoad={(road) => setRoadPick({ kind: "segment", segment: { id: road.id, physical_segment_id: road.id, name: road.name ?? "", length_m: 0 } })}
      onTapUpdate={(id) => { const update = activeUpdates.find((u) => u.id === id); if (update) setRoadPick({ kind: "update", update }); }}
      onTapRoute={(at) => { const r = screen === "navigate" ? route : chosen; const hit = r ? segmentAtTap(r.geometry.coordinates, r.road_segments, at) : null; if (hit) setRoadPick({ kind: "segment", segment: hit }); }}
      onTapEmpty={() => setRoadPick(undefined)}
      onSelectRoute={(id) => setKind(safe && id === safe.id && distinct ? "safer" : "fastest")} />

    {/* Map buttons */}
    <div className={`absolute right-3 z-10 flex flex-col items-end gap-2 ${screen === "navigate" && !desktop ? "top-36" : screen === "home" && !desktop ? "top-20" : "top-3"}`}>
      {screen === "home" && !desktop && <LangToggle />}
      {screen === "home" && !desktop && <Link href="/" aria-label={t("overview")} className={round}><Globe2 size={20} /></Link>}
      {screen === "home" && !desktop && <Link href="/alerts" aria-label={t("yourAlerts")} className={round}><Bell size={20} /></Link>}
      <button type="button" onClick={() => setTheme(dark ? "light" : "dark")} aria-label={dark ? "Use the light map" : "Use the dark map"} className={round}>{dark ? <Sun size={20} /> : <Moon size={20} />}</button>
      <button type="button" onClick={() => setLegendOpen((v) => !v)} aria-pressed={legendOpen} aria-label={t("layers")} className={round}><Layers size={20} /></button>
      {(screen === "home" || screen === "navigate") && <button type="button" onClick={() => { gps.start(); setRecenter((n) => n + 1); }} aria-label="Show my location" className={round}><LocateFixed size={20} /></button>}
    </div>
    {legendOpen && <div className={`absolute z-20 flex flex-col gap-2 ${desktop ? "right-20 top-3" : "right-[4.5rem] top-[8.5rem]"}`}>
      <RoadLegend dark={dark} count={activeUpdates.length + statusCount} />
      <label className={`flex h-11 items-center gap-2 rounded-2xl px-3 text-sm font-semibold shadow-lg ${dark ? "bg-slate-900" : "bg-white ring-1 ring-line"}`}>
        <input type="checkbox" className="h-4 w-4 accent-brand-600" checked={showStatus} onChange={(e) => setShowStatus(e.target.checked)} />Show on map</label>
    </div>}
    {roadPick && <div className={`absolute z-30 ${desktop ? "bottom-4 right-20" : "inset-x-3 bottom-24 flex justify-center"}`}><RoadStatusCard pick={roadPick} dark={dark} onClose={() => setRoadPick(undefined)} /></div>}

    {screen === "home" && (desktop
      ? <Sheet desktop dark={dark} label="Plan a trip" snap="half" onSnapChange={setSnap} onInset={setSheetInset} header={<div className="mb-3 flex items-center gap-2">
          <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-brand-600 text-white"><MapPin size={20} aria-hidden /></span>
          <h1 className="text-xl font-black tracking-tight">Civix</h1>
          <LangToggle className="ml-auto" />
          <Link href="/" aria-label={t("overview")} className="flex h-11 w-11 items-center justify-center rounded-full ring-1 ring-line hover:bg-black/5"><Globe2 size={19} /></Link>
          <Link href="/alerts" aria-label={t("yourAlerts")} className="flex h-11 w-11 items-center justify-center rounded-full ring-1 ring-line hover:bg-black/5"><Bell size={19} /></Link>
        </div>}>
          <div className="flex flex-col gap-4">{whereTo}
            <button type="button" onClick={() => go("report")} className="flex h-12 items-center justify-center gap-2 rounded-2xl bg-brand-600 text-base font-bold text-white"><Flag size={18} aria-hidden />{t("reportAProblem")}</button>
            {updatesList}</div>
        </Sheet>
      : <>
          <div className="absolute inset-x-3 top-[max(0.75rem,env(safe-area-inset-top))] z-20">{whereTo}</div>
          <div className="absolute inset-x-3 bottom-[max(1rem,env(safe-area-inset-bottom))] z-20 flex items-end gap-2">
            <div className="min-w-0 flex-1">{activeUpdates.length > 0 && <details className={`rounded-2xl px-4 py-2 text-sm shadow-lg ${dark ? "bg-slate-900" : "bg-white"}`}>
              <summary className="flex min-h-9 cursor-pointer items-center gap-2 font-semibold"><Construction size={16} className="text-status-closed" />{activeUpdates.length} official road {activeUpdates.length === 1 ? "update" : "updates"}</summary>
              <div className="max-h-48 overflow-y-auto pb-2">{updatesList}</div>
            </details>}</div>
            <button type="button" onClick={() => go("report")} aria-label={t("reportAProblem")} className="flex h-14 shrink-0 items-center gap-2 rounded-full bg-brand-600 px-5 text-base font-bold text-white shadow-xl"><Flag size={20} aria-hidden />{t("report")}</button>
          </div>
        </>)}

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
      <button type="button" disabled={!pickAt} onClick={confirmPick} className="flex h-14 items-center justify-center gap-2 rounded-2xl bg-brand-600 text-base font-bold text-white disabled:opacity-40"><Check size={20} />Set as {field === "from" ? "start" : "destination"}</button>
    </div>}

    {/* Kept mounted while the pin is moved, so the category and photo are not lost. */}
    {(screen === "report" || screen === "report-pick") && <div className={screen === "report-pick" ? "hidden" : undefined}><Sheet desktop={desktop} dark={dark} label={t("reportTitle")} snap="full" onSnapChange={setSnap} onInset={setSheetInset}>
      <ReportPanel dark={dark} at={reportPoint} gpsStatus={gps.status}
        onUseMyLocation={() => { gps.start(); setReportAt(undefined); }}
        onPickOnMap={() => setScreen("report-pick")} onPhotoLocation={setReportAt} onClose={() => { setReportAt(undefined); go("home"); }} />
    </Sheet></div>}

    {screen === "report-pick" && <div className={`absolute z-20 flex flex-col gap-3 rounded-2xl p-4 shadow-2xl ${dark ? "bg-slate-900" : "bg-white"} ${desktop ? "left-4 top-4 w-[400px]" : "inset-x-3 bottom-[max(1rem,env(safe-area-inset-bottom))]"}`}>
      <div className="flex items-center gap-2">
        <button type="button" onClick={() => setScreen("report")} aria-label="Back to the report" className="flex h-11 w-11 items-center justify-center rounded-full"><ArrowLeft size={22} /></button>
        <div className="min-w-0">
          <p className={`text-xs ${muted}`}>{t("movePinMap")}</p>
          <p className="truncate text-sm font-bold"><MapPin size={14} className="mr-1 inline" />{nearest.data ? `Near ${nearest.data.name}` : pickAt ? `${pickAt.lat.toFixed(5)}, ${pickAt.lon.toFixed(5)}` : "…"}</p>
        </div>
      </div>
      <button type="button" disabled={!pickAt} onClick={() => { if (pickAt) setReportAt(pickAt); setScreen("report"); setSnap("full"); }} className="flex h-14 items-center justify-center gap-2 rounded-2xl bg-brand-600 text-base font-bold text-white disabled:opacity-40"><Check size={20} />{t("setPin")}</button>
    </div>}

    {screen === "choose" && <Sheet desktop={desktop} dark={dark} label="Choose a route" snap={snap} onSnapChange={setSnap} onInset={setSheetInset}>
      {avoidAt && avoid && <p role="status" className={`mb-2 rounded-xl px-3 py-2 text-sm font-semibold ${avoid.fastHits && !avoid.saferClear ? "bg-amber-50 text-amber-900" : "bg-brand-50 text-brand-700"}`}>{t("avoidBanner")} {avoid.fastHits && avoid.saferClear ? t("avoidChanged") : avoid.fastHits ? t("avoidBoth") : t("avoidClear")}</p>}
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
        <TripAlert from={from} to={to} vehicle={vehicle} safer={kind === "safer" && distinct} />
        <button type="button" onClick={start} className="h-14 rounded-2xl bg-brand-600 text-lg font-black text-white">Start</button>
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
            <p className="text-2xl font-black text-brand-600">{formatMin(live.status?.remaining_s ?? progress.remainingS)}</p>
            <p className={`text-sm ${muted}`}>{formatKm(progress.remainingM)} · arrive {formatClock(live.status?.eta ?? route.arrive_at)}</p>
          </div>
          <button type="button" onClick={end} aria-label="End trip" className="flex h-12 items-center gap-1 rounded-2xl bg-rose-600 px-4 font-bold text-white"><X size={18} />End</button>
        </div>}>
        <div className="flex flex-col gap-2">
          {progress.remainingM < 30 && <p className="rounded-xl bg-brand-50 p-3 text-sm font-semibold text-brand-700">You have arrived at {to?.name}.</p>}
          {position?.estimated && <p className="rounded-xl bg-amber-50 p-2 text-xs text-amber-900">No GPS, so your position is estimated from the trip clock. Turn on location for real directions.</p>}
          <p className={`flex items-center gap-1 text-xs ${muted}`}><Radio size={12} />{live.channel === "stream" ? "Watching the roads ahead live." : "Checking the roads ahead every 15 seconds."}</p>
          {live.error && <p className="text-xs text-rose-500">{live.error}</p>}
          <TurnList steps={steps} currentAt={progress.along} dark={dark} />
        </div>
      </Sheet>
    </>}
  </div>;
}
