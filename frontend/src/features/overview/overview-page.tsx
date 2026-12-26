"use client";

import Link from "next/link";
import { useCallback, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Bell, CloudRain, Flag, MapPin, Route, TriangleAlert } from "lucide-react";
import { CitizenBar } from "@/components/shell/citizen-bar";
import { Button, Card, Chip, EmptyState, ErrorState } from "@/components/ui/kit";
import { formatClock, formatWhen } from "@/features/road-updates/geo";
import { isDemoData } from "@/lib/api/client";
import { getOverview, isOverviewTimeout, OVERVIEW_CATEGORIES, overviewTimeout, type Overview, type OverviewArea, type OverviewWindow } from "@/lib/api/overview";
import { searchPlaces } from "@/lib/api/places";
import { useIsDesktop } from "@/features/ride/use-media";
import { useT, type WordKey } from "@/lib/i18n";
import { useResolvedTheme } from "@/lib/theme";
import { CAUSE_LABELS, type RoadUpdateCause } from "@/types/road-updates";
import { OverviewMap, type MapFocus, type TappedRoad } from "./overview-map";
import { IncidentCard } from "./incident-card";
import { boxKey, getPublicPins, type Box } from "@/lib/api/public-incidents";
import { boundsOf, busyAreas, ROAD_COLOURS, summarise, warningsTotal } from "./overview-model";

const CATEGORY_WORD: Record<string, string> = { ROAD_DAMAGE: "Road damage", GARBAGE: "Garbage", ILLEGAL_DUMPING: "Illegal dumping", WATERLOGGING: "Waterlogging", ROAD_OBSTRUCTION: "Road blocked", OTHER: "Other" };
const CATEGORY_NE: Record<string, string> = { ROAD_DAMAGE: "सडक बिग्रेको", GARBAGE: "फोहोर", ILLEGAL_DUMPING: "अवैध फोहोर फाल्ने", WATERLOGGING: "जलभराव", ROAD_OBSTRUCTION: "बाटो अवरुद्ध", OTHER: "अन्य" };
const STATUS_WORD: Record<string, WordKey> = { CLOSED: "closed", LIKELY_BLOCKED: "likelyBlocked", CAUTION: "caution", RESTRICTED: "caution", FLOOD_PRONE: "flood" };
const WINDOWS: Array<[OverviewWindow, WordKey]> = [["24h", "last24h"], ["7d", "last7d"], ["30d", "last30d"]];

function Stat({ value, label, colour }: { value: number | string; label: string; colour?: string }) {
  return <div className="flex min-w-0 flex-1 flex-col rounded-xl bg-canvas px-3 py-2">
    <span className="text-2xl font-black tabular-nums" style={colour ? { color: colour } : undefined}>{value}</span>
    <span className="text-xs font-semibold text-ink-muted">{label}</span>
  </div>;
}

function NowCard({ o }: { o: Overview }) {
  const { t } = useT();
  const sum = summarise(o);
  const rainText = sum.rain.state === "forecast-down" ? t("rainForecastDown") : sum.rain.state === "warnings" ? t("rainWarnings", { n: sum.rain.places }) : t("rainNoWarnings");
  const stamp = (iso: string | null) => (iso ? formatClock(iso) : "—");
  return <Card className="flex flex-col gap-3">
    <section aria-label={t("kathmanduNow")} className="flex flex-col gap-3">
      <div className="flex items-baseline justify-between gap-2">
        <h2 className="text-lg font-black">{t("kathmanduNow")}</h2>
        <span className="text-xs text-ink-muted">{t("updated")} {stamp(o.generated_at)}</span>
      </div>
      {sum.roadsLoading && <p role="status" className="flex items-center gap-2 rounded-xl bg-amber-50 px-3 py-2 text-sm font-semibold text-amber-900"><span className="inline-block h-3 w-3 animate-spin rounded-full border-2 border-amber-700 border-t-transparent" aria-hidden />{t("roadsLoadingLine")}</p>}
      <div className="flex gap-2">
        <Stat value={sum.roadsLoading ? "—" : sum.closed} label={t("roadsClosed")} colour={ROAD_COLOURS.CLOSED} />
        <Stat value={sum.roadsLoading ? "—" : sum.likelyBlocked} label={t("roadsLikely")} colour={ROAD_COLOURS.LIKELY_BLOCKED} />
        <Stat value={sum.roadsLoading ? "—" : sum.caution} label={t("roadsCaution")} colour={ROAD_COLOURS.CAUTION} />
      </div>
      <div className="flex items-center gap-2 rounded-xl bg-canvas px-3 py-2 text-sm"><Bell size={16} className="deco text-brand-600" aria-hidden /><b className="tabular-nums">{sum.alerts}</b> {t(sum.alerts === 1 ? "activeAlertOne" : "activeAlerts")}</div>
      <div className="flex flex-col gap-1 rounded-xl bg-canvas px-3 py-2 text-sm">
        <p className="flex items-start gap-2 font-semibold"><CloudRain size={16} className="deco mt-0.5 shrink-0 text-status-flood" aria-hidden /><span><span className="text-ink-muted">{t("rainStatus")}: </span>{rainText}</span></p>
        <p className="text-xs text-ink-muted">
          {t("liveRain")}: {o.sources.rain.available ? `${t("available")} · ${stamp(o.sources.rain.last_success_at)}` : t("notAvailable")} · {t("forecastRain")}: {o.sources.rain_forecast.available ? `${t("available")} · ${stamp(o.sources.rain_forecast.last_success_at)}` : t("notAvailable")}
        </p>
      </div>
    </section>
  </Card>;
}

function Upcoming({ o, onShow }: { o: Overview; onShow: (focus: Omit<MapFocus, "nonce">) => void }) {
  const { t, lang } = useT();
  const closures = o.warnings.scheduled_closures.items;
  const rain = o.warnings.rain_forecast.warnings;
  const cause = (c: string) => (CAUSE_LABELS[c as RoadUpdateCause] ?? c).toLowerCase();
  return <section aria-label={t("upcoming")} className="flex flex-col gap-2">
    <h2 className="text-base font-black">{t("upcoming")}</h2>
    {closures.length === 0 && rain.length === 0 && <Card><p className="text-sm text-ink-muted">{t("upcomingEmpty")}</p></Card>}
    <ul className="flex flex-col gap-2">
      {closures.map((c) => <li key={c.id}><button type="button" onClick={() => { const b = boundsOf(c.geometry); if (b) onShow({ bounds: b }); }}
        className="flex w-full items-start gap-3 rounded-2xl bg-white p-3 text-left ring-1 ring-line hover:bg-slate-50">
        <TriangleAlert size={18} className="deco mt-0.5 shrink-0 text-status-closed" aria-hidden />
        <span className="min-w-0 flex-1"><b className="block text-sm">{t("scheduledClosure")}: {c.road_names.join(", ") || "—"}</b>
          <span className="block text-xs text-ink-muted">{formatWhen(c.starts_at)} → {c.expected_end_at ? formatWhen(c.expected_end_at) : "?"} · {cause(c.cause)}</span></span>
        <span className="shrink-0 text-xs font-semibold text-brand-700">{t("showOnMap")}</span></button></li>)}
      {rain.map((r) => <li key={r.cell_id}><button type="button" onClick={() => onShow({ center: [r.center.lon, r.center.lat], zoom: 13 })}
        className="flex w-full items-start gap-3 rounded-2xl bg-white p-3 text-left ring-1 ring-line hover:bg-slate-50">
        <CloudRain size={18} className="deco mt-0.5 shrink-0 text-status-flood" aria-hidden />
        <span className="min-w-0 flex-1"><b className="block text-sm">{t("rainWarning")}</b><span className="block text-xs text-ink-muted">{r.center.lat.toFixed(3)}, {r.center.lon.toFixed(3)} · {o.warnings.rain_forecast.horizon_hours} h</span></span>
        <span className="shrink-0 text-xs font-semibold text-brand-700">{t("showOnMap")}</span></button></li>)}
    </ul>
    {lang === "ne" && closures.length > 0 && <p className="text-xs text-ink-muted">समय काठमाडौं समयमा देखाइएको छ।</p>}
  </section>;
}

function AreaRow({ name, area, onZoom, roadsLoading }: { roadsLoading?: boolean; name: string; area: OverviewArea | (Omit<OverviewArea, "municipality" | "wards" | "wards_loaded">); onZoom: () => void; indent?: boolean }) {
  const { t } = useT();
  return <li><button type="button" onClick={onZoom} className={`flex w-full items-center gap-3 rounded-2xl bg-white p-3 text-left ring-1 ring-line hover:bg-slate-50`}>
    <MapPin size={16} className="deco shrink-0 text-brand-600" aria-hidden />
    <span className="min-w-0 flex-1"><b className="block truncate text-sm">{name}</b>
      <span className="block text-xs text-ink-muted">{area.open_incidents.total} {t(area.open_incidents.total === 1 ? "openIncidentOne" : "openIncidents")} · {roadsLoading ? `— ${t("roadsNotOk")}` : `${area.roads_not_ok.total} ${t(area.roads_not_ok.total === 1 ? "roadsNotOkOne" : "roadsNotOk")}`} · {warningsTotal(area)} {t(warningsTotal(area) === 1 ? "warningOne" : "warningsWord")}</span></span>
  </button></li>;
}

function Areas({ o, onZoom }: { o: Overview; onZoom: (name: string) => void }) {
  const { t } = useT();
  const areas = useMemo(() => busyAreas(o), [o]);
  return <section aria-label={t("areas")} className="flex flex-col gap-2">
    <h2 className="text-base font-black">{t("areas")}</h2>
    {areas.length === 0 && <Card><p className="text-sm text-ink-muted">{t("areasEmpty")}</p></Card>}
    <ul className="flex flex-col gap-2">
      {areas.map((a) => <li key={a.municipality?.code ?? "outside"} className="flex flex-col gap-2">
        <ul><AreaRow roadsLoading={o.roads.loading === true} name={a.municipality?.name ?? "Outside the loaded boundaries"} area={a} onZoom={() => a.municipality && onZoom(a.municipality.name)} /></ul>
        {a.wards.length > 0 && <ul className="flex flex-col gap-2 pl-4">{a.wards.map((w) => <AreaRow key={w.ward.code} indent roadsLoading={o.roads.loading === true} name={`Ward ${w.ward.name}`} area={w} onZoom={() => onZoom(`${a.municipality?.name ?? ""} ${w.ward.name}`)} />)}</ul>}
      </li>)}
    </ul>
  </section>;
}

function Legend() {
  const { t } = useT();
  const desktop = useIsDesktop();
  const items: Array<[string, WordKey, boolean?]> = [
    [ROAD_COLOURS.CLOSED, "closed"], [ROAD_COLOURS.LIKELY_BLOCKED, "likelyBlocked"], [ROAD_COLOURS.CAUTION, "restricted"], [ROAD_COLOURS.FLOOD_PRONE, "floodWhileRain"], ["#d92d3a", "scheduledLine", true],
  ];
  const body = <>
    <ul className="flex flex-col gap-1">{items.map(([colour, word, dashed]) => <li key={word} className="flex items-center gap-2"><span className="h-1.5 w-7 shrink-0 rounded-full" style={dashed ? { background: `repeating-linear-gradient(90deg, ${colour} 0 6px, transparent 6px 10px)` } : { background: colour }} aria-hidden />{t(word)}</li>)}</ul>
    <div className="mt-2 flex items-center gap-2"><span className="h-3 w-12 shrink-0 rounded" style={{ background: "linear-gradient(90deg,#ffd166,#f77f00,#c1121f)" }} aria-hidden /><span>{t("fewReports")} → {t("manyReports")}</span></div>
  </>;
  // On a phone the key starts folded, so it does not cover the map.
  if (!desktop) return <details aria-label={t("legendTitle")} className="absolute bottom-3 right-3 z-10 w-60 rounded-2xl bg-white/95 p-3 text-xs shadow-lg ring-1 ring-line">
    <summary className="cursor-pointer text-sm font-bold">{t("legendTitle")}</summary><div className="mt-2">{body}</div></details>;
  return <section aria-label={t("legendTitle")} className="absolute right-3 top-3 z-10 w-60 rounded-2xl bg-white/95 p-3 text-xs shadow-lg ring-1 ring-line">
    <h3 className="mb-1.5 font-bold uppercase tracking-wide text-ink-muted">{t("legendTitle")}</h3>{body}</section>;
}

/** The public first screen: the whole valley at a glance, from GET /overview. */
export function OverviewPage() {
  const { t, lang } = useT();
  const mapTheme = useResolvedTheme();
  const [category, setCategory] = useState<string | null>(null);
  const [window, setWindow] = useState<OverviewWindow>("7d");
  const [showHeat, setShowHeat] = useState(true);
  const [showRoads, setShowRoads] = useState(true);
  const [focus, setFocus] = useState<MapFocus>();
  const [road, setRoad] = useState<TappedRoad | null>(null);
  const [note, setNote] = useState<string>();
  const [view, setView] = useState<Box | null>(null);
  const [pinId, setPinId] = useState<string>();
  const mapBox = useRef<HTMLDivElement>(null);
  const query = useQuery({ queryKey: ["overview", category, window], queryFn: ({ signal }) => getOverview({ category, window }, signal), enabled: !isDemoData, retry: (count, error) => count < 1 && !isOverviewTimeout(error), staleTime: 60_000, refetchInterval: (q) => (q.state.data?.roads.loading ? overviewTimeout.loadingPollMs : 120_000), placeholderData: (previous) => previous });
  const data = query.data;
  // Single problems appear only when the map is zoomed in to street level.
  const pinsQuery = useQuery({ queryKey: ["public-pins", view ? boxKey(view) : null, category, window], queryFn: ({ signal }) => getPublicPins(view as Box, { category, window: window === "24h" ? "24h" : window === "7d" ? "7d" : "30d" }, signal), enabled: !isDemoData && !!view, retry: false, staleTime: 30_000, refetchInterval: 60_000, placeholderData: (previous) => previous });
  const pins = view && pinsQuery.data && !pinsQuery.data.too_large ? pinsQuery.data.incidents : undefined;
  const show = useCallback((f: Omit<MapFocus, "nonce">) => { setNote(undefined); mapBox.current?.scrollIntoView?.({ behavior: "smooth", block: "nearest" }); setFocus((prev) => ({ ...f, nonce: (prev?.nonce ?? 0) + 1 })); }, []);
  // The overview carries no coordinates for an area, so find it by name in the places index.
  const zoomTo = useCallback(async (name: string) => {
    try {
      const found = await searchPlaces(name);
      if (found[0]) show({ center: [found[0].lon, found[0].lat], zoom: 13 }); else setNote(t("noAreaLocation"));
    } catch { setNote(t("noAreaLocation")); }
  }, [show, t]);

  const sum = data ? summarise(data) : null;
  const unavailable = isDemoData || (query.isError && !data);
  const side = <div className="flex flex-col gap-4">
    {unavailable && <Card><ErrorState title={t("overviewUnavailable")} onRetry={isDemoData ? undefined : () => void query.refetch()}>{isDemoData ? "This copy of the app is showing sample data, which has no city overview." : isOverviewTimeout(query.error) ? t("overviewSlowHelp") : t("overviewUnavailableHelp")}</ErrorState></Card>}
    {!unavailable && !data && <div role="status" aria-label={t("overviewLoading")} className="flex flex-col gap-3"><p className="text-sm text-ink-muted">{t("overviewLoading")}</p><div className="skeleton h-40" /><div className="skeleton h-24" /><div className="skeleton h-24" /></div>}
    {data && <>
      <NowCard o={data} />
      <div className="grid grid-cols-2 gap-2">
        <Link href="/route" className="inline-flex h-12 items-center justify-center gap-2 rounded-xl bg-brand-600 text-sm font-bold text-white hover:bg-brand-700"><Route size={18} className="deco" aria-hidden />{t("planRoute")}</Link>
        <Link href="/route?report=1" className="inline-flex h-12 items-center justify-center gap-2 rounded-xl bg-white text-sm font-bold text-ink ring-1 ring-line hover:bg-slate-50"><Flag size={18} className="deco" aria-hidden />{t("reportAProblem")}</Link>
      </div>
      {sum?.quiet && <Card><EmptyState icon={<MapPin className="deco" />} title={t("quietCity")}>{t("quietCityHelp")}</EmptyState></Card>}
      <Upcoming o={data} onShow={show} />
      <Areas o={data} onZoom={zoomTo} />
      {note && <p role="status" className="rounded-xl bg-amber-50 p-3 text-sm text-amber-900">{note}</p>}
      <p className="text-center text-xs text-ink-muted">{t("basedOn")}. {lang === "en" ? data.disclaimer : ""}</p>
    </>}
    {unavailable && <p className="text-center text-xs text-ink-muted">{t("basedOn")}</p>}
  </div>;

  return <div className="flex h-dvh flex-col bg-canvas text-ink">
    <CitizenBar />
    <div className="flex min-h-0 flex-1 flex-col overflow-y-auto md:flex-row md:overflow-hidden">
      <div ref={mapBox} className="relative h-[52dvh] shrink-0 md:h-auto md:flex-1 md:order-2">
        <OverviewMap theme={mapTheme} overview={data} showHeat={showHeat} showRoads={showRoads} focus={focus} onTapRoad={(r) => { setRoad(r); if (r) setPinId(undefined); }} pins={pins} onView={setView} onPickPin={(id) => { setPinId(id); setRoad(null); }} />
        <div className="absolute left-3 top-3 z-10 flex max-w-[calc(100%-1.5rem)] flex-col gap-2 md:max-w-[60%]">
          <div role="group" aria-label="Time window" className="flex gap-1 self-start rounded-full bg-white p-1 shadow-lg ring-1 ring-line">{WINDOWS.map(([w, word]) => <button key={w} type="button" aria-pressed={window === w} onClick={() => setWindow(w)} className={`h-8 rounded-full px-3 text-xs font-bold ${window === w ? "bg-brand-600 text-white" : "text-ink"}`}>{t(word)}</button>)}</div>
          <div role="group" aria-label="Category" className="flex gap-1 overflow-x-auto px-0.5 pt-0.5 pb-1 md:flex-wrap md:overflow-visible"><Chip active={category === null} onClick={() => setCategory(null)}>{t("allCategories")}</Chip>
            {OVERVIEW_CATEGORIES.map((c) => <Chip key={c} active={category === c} onClick={() => setCategory(category === c ? null : c)}>{(lang === "ne" ? CATEGORY_NE : CATEGORY_WORD)[c]}</Chip>)}</div>
          <div className="flex gap-1"><Chip active={showHeat} onClick={() => setShowHeat(!showHeat)}>{t("heatmapLayer")}</Chip><Chip active={showRoads} onClick={() => setShowRoads(!showRoads)}>{t("roadsLayer")}</Chip></div>
        </div>
        <Legend />
        {pinId && <div className="absolute bottom-3 left-3 z-20"><IncidentCard key={pinId} id={pinId} onClose={() => setPinId(undefined)} /></div>}
        {road && !pinId && <aside aria-label="Road details" className="absolute bottom-3 left-3 z-10 rounded-2xl bg-white p-3 text-sm shadow-xl ring-1 ring-line">
          <b className="block">{road.name ?? "Unnamed road"}</b>
          <span className="mt-1 inline-block rounded-full px-2.5 py-0.5 text-xs font-bold text-white" style={{ background: ROAD_COLOURS[road.status as keyof typeof ROAD_COLOURS] ?? "#6b7b83" }}>{STATUS_WORD[road.status] ? t(STATUS_WORD[road.status]) : road.status}</span>
          <Button variant="ghost" className="ml-2 h-8 !px-2 text-xs" onClick={() => setRoad(null)}>{t("close")}</Button>
        </aside>}
        {query.isFetching && data && <span role="status" className="absolute bottom-3 right-3 z-10 rounded-full bg-white px-3 py-1 text-xs shadow">{t("updated")}…</span>}
      </div>
      <div className="w-full shrink-0 overflow-y-auto p-4 md:order-1 md:w-[430px] md:border-r md:border-line md:bg-white/60">{side}</div>
    </div>
  </div>;
}
