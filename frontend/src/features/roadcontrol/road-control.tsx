"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { pollUnlessLive, useStreamState } from "@/lib/api/staff-events";
import { useT } from "@/lib/i18n";
import { causeWord } from "@/lib/staff-labels";
import { RoutingMap } from "@/features/routing/routing-map";
import { ApiError } from "@/lib/api/http";
import { createRoadUpdate, listRoadUpdates, selectSpan, selectStretches } from "@/lib/api/road-updates";
import { getIncident } from "@/lib/api/client";
import { allPhotos, getInspectorReports } from "@/lib/api/staff-photos";
import { CAUSE_LABELS, type RoadUpdate, type RoadUpdateCause, type SpanPiece, type SpanSelection } from "@/types/road-updates";
import type { Coordinate } from "@/types/routing";
import { ActiveClearances, RoadCheck } from "@/features/staff/road-checks";
import { UpdateRow } from "@/features/road-updates/update-row";
import { selectionToFeatures, updatesToFeatures, formatWhen } from "@/features/road-updates/geo";
import { PhotoNotes } from "./photo-notes";
import { bearingBetween, confirmSentence, lineLength, pointAtDistance, toCoordinate, toLonLat, untilIso, whenWords, type Happening, type LonLat, type Until } from "./span-math";

const input = "w-full min-h-10 rounded-lg border border-line bg-white px-3 py-2 text-sm text-ink";
const button = "inline-flex min-h-10 items-center justify-center gap-1.5 rounded-xl border bg-white px-3 text-sm font-semibold";
const DRAFT_KEY = "civix.roadcontrol.draft";
const SATELLITE_URL = process.env.NEXT_PUBLIC_SATELLITE_TILES_URL; // e.g. a MapTiler satellite tile template with the key in it
const message = (exc: unknown) => (exc instanceof Error ? exc.message : "Something went wrong.");
const UNTIL: Until[] = ["2h", "today", "1d", "1w", "pick", "reopened"];
const UNTIL_WORD = { "2h": "rcU2h", today: "rcUToday", "1d": "rcU1d", "1w": "rcU1w", pick: "rcUPick", reopened: "rcUReopened" } as const;

type Ends = { start?: Coordinate; end?: Coordinate };
type Draft = { ends?: Ends; what?: Happening; cause?: RoadUpdateCause | ""; until?: Until; picked?: string; note?: string };
const readDraft = (): Draft => { try { return JSON.parse(sessionStorage.getItem(DRAFT_KEY) ?? "{}") as Draft; } catch { return {}; } };
const oppositeDir = (d: "FORWARD" | "BACKWARD") => (d === "FORWARD" ? "BACKWARD" : "FORWARD");

/** The part of each road, in travel order, as one line of [lon, lat]. */
const pathOf = (pieces: SpanPiece[]): LonLat[] => pieces.flatMap((p, i) => (i === 0 ? p.geometry.coordinates : p.geometry.coordinates.slice(1))) as LonLat[];

/** Road control: staff choose the exact part of a road, say what is happening, and confirm. */
export function RoadControlScreen() {
  const { t, lang } = useT();
  const params = useSearchParams();
  const incidentId = params.get("incident");
  const [draft] = useState(readDraft);
  const [ends, setEnds] = useState<Ends>(draft.ends ?? {});
  const [history, setHistory] = useState<Ends[]>([]);
  const [alt, setAlt] = useState(0);
  const [whole, setWhole] = useState<SpanPiece[] | null>(null);
  const [wholeError, setWholeError] = useState<string>();
  const [what, setWhat] = useState<Happening>(draft.what ?? "CLOSED");
  const [cause, setCause] = useState<RoadUpdateCause | "">(draft.cause ?? "");
  const [until, setUntil] = useState<Until>(draft.until ?? "today");
  const [picked, setPicked] = useState(draft.picked ?? "");
  const [startAt, setStartAt] = useState("");
  const [note, setNote] = useState(draft.note ?? "");
  const [dir, setDir] = useState<"along" | "against" | null>(null);
  const [confirmLong, setConfirmLong] = useState(false);
  const [lengthEdit, setLengthEdit] = useState<{ forMetres: number; text: string } | null>(null);
  const [lengthMsg, setLengthMsg] = useState<string>();
  const [tried, setTried] = useState(false);
  const [busy, setBusy] = useState(false);
  const [saveError, setSaveError] = useState<string>();
  const [saved, setSaved] = useState<RoadUpdate | null>(null);
  const [satellite, setSatellite] = useState(false);

  const stream = useStreamState();
  const list = useQuery({ queryKey: ["official-road-updates"], queryFn: listRoadUpdates, refetchInterval: pollUnlessLive(stream), retry: false });
  const updates = useMemo(() => list.data ?? [], [list.data]);
  const refresh = useCallback(async () => { await list.refetch(); }, [list]);

  // An incident link: start at its place, with the citizen's photo beside the map.
  const incident = useQuery({ queryKey: ["rc-incident", incidentId], queryFn: () => getIncident(incidentId as string), enabled: !!incidentId, retry: false });
  const reports = useQuery({ queryKey: ["inspector-photos", incidentId], queryFn: () => getInspectorReports(incidentId as string), enabled: !!incidentId, retry: false });
  const photo = reports.data ? allPhotos(reports.data).find((p) => p.url) : undefined;
  const incidentAt = incident.data?.location;
  const fly = useMemo(() => (incidentAt ? { at: { lat: incidentAt.latitude, lon: incidentAt.longitude }, zoom: 18, nonce: 1 } : undefined), [incidentAt]);

  // Keep the work if the session ends while drawing.
  useEffect(() => { try { sessionStorage.setItem(DRAFT_KEY, JSON.stringify({ ends, what, cause, until, picked, note })); } catch { /* storage full or off */ } }, [ends, what, cause, until, picked, note]);

  // Ask the server which part lies between the two points (again whenever an end moves).
  const span = useQuery({
    queryKey: ["rc-span", ends.start, ends.end, alt],
    queryFn: ({ signal }) => selectSpan(ends.start as Coordinate, ends.end as Coordinate, alt, signal),
    enabled: !!ends.start && !!ends.end && !whole, retry: false, staleTime: 30_000, placeholderData: (previous) => previous,
  });
  const sel: SpanSelection | null = ends.start && ends.end && !whole ? span.data ?? null : null;
  const selBusy = span.isFetching;
  const selError = wholeError ?? (ends.start && ends.end && !whole && span.isError ? message(span.error) : undefined);

  const pieces: SpanPiece[] = useMemo(() => whole ?? sel?.stretches ?? [], [whole, sel]);
  const metres = whole ? whole.reduce((s, p) => s + p.length_m, 0) : sel?.total_length_m ?? 0;
  const line = useMemo(() => pathOf(pieces), [pieces]);
  const lengthText = lengthEdit && lengthEdit.forMetres === metres ? lengthEdit.text : metres ? String(Math.round(metres * 10) / 10) : "";
  const roadName = useMemo(() => {
    const names = [...new Set(pieces.map((p) => p.name))].filter((n) => n && n !== "an unnamed road");
    return names.length ? names.join(", ") : t("rcUnnamed");
  }, [pieces, t]);
  const detail = sel?.detail;
  const towardsEnd = detail?.towards_end ?? t("rcTowardsEnd");
  const towardsStart = detail?.towards_start ?? t("rcTowardsStart");
  const towards = dir === "against" ? towardsStart : dir === "along" ? towardsEnd : null;

  const push = (next: Ends) => { setWholeError(undefined); setHistory((h) => [...h, ends]); setEnds(next); setWhole(null); setAlt(0); setDir(null); setSaved(null); setConfirmLong(false); };
  const onPick = (point: Coordinate) => {
    if (saved) return;
    if (!ends.start || (ends.start && ends.end)) push({ start: point }); else push({ start: ends.start, end: point });
  };
  const onHandleDrag = (index: number, at: Coordinate) => push(index === 0 ? { ...ends, start: at } : { ...ends, end: at });
  const undo = () => { const prev = history[history.length - 1]; if (!prev) return; setHistory(history.slice(0, -1)); setEnds(prev); setWhole(null); setAlt(0); setDir(null); };
  const clear = () => { setHistory([]); setEnds({}); setWhole(null); setAlt(0); setDir(null); setSaved(null); setWholeError(undefined); setConfirmLong(false); };
  const selectWhole = async () => {
    const at = ends.start ?? ends.end; if (!at) return;
    setWholeError(undefined);
    try {
      const r = await selectStretches({ point: at }); const s = r.stretches[0]; if (!s) return;
      const piece: SpanPiece = { stretch_id: s.stretch_id, name: s.name, highway_class: s.highway_class, from_m: 0, to_m: s.length_m, stretch_length_m: s.length_m, length_m: s.length_m, direction: "FORWARD", one_way_on_map: s.one_way_on_map, mapped_directions: s.mapped_directions, geometry: s.geometry };
      const coords = s.geometry.coordinates;
      setHistory((h) => [...h, ends]); setWhole([piece]);
      setEnds({ start: { lon: coords[0]![0]!, lat: coords[0]![1]! }, end: { lon: coords[coords.length - 1]![0]!, lat: coords[coords.length - 1]![1]! } });
      setDir(null); setConfirmLong(false);
    } catch (exc) { setWholeError(message(exc)); }
  };
  // Typing a length moves the end: the server cuts the part back, or carries it on along the road.
  const applyLength = async () => {
    const wanted = Number(lengthText.replace(",", "."));
    if (!ends.start || !ends.end || whole || !(wanted > 0) || Math.abs(wanted - metres) < 0.05) return;
    try {
      const fitted = await selectSpan(ends.start, ends.end, alt, undefined, wanted);
      setLengthMsg(fitted.total_length_m < wanted - 1 ? t("rcLengthShort", { m: Math.round(fitted.total_length_m) }) : undefined);
      push({ start: ends.start, end: fitted.detail.end_point });
    } catch (exc) { setLengthMsg(message(exc)); }
  };

  // ---------------------------------------------------------------- the form
  const endIso = untilIso(until, new Date(), picked);
  const now = new Date();
  const errors = {
    pick: !ends.start ? t("rcErrNoStart") : !ends.end && !whole ? t("rcErrNoEnd") : selError ?? undefined,
    direction: what === "ONE_WAY" && !dir ? t("rcErrNoDirection") : undefined,
    cause: !cause ? t("rcErrNoWhy") : undefined,
    until: until === "pick" && !picked ? t("rcErrNoTime") : until === "pick" && endIso && new Date(endIso) <= now ? t("rcErrPastTime") : undefined,
    long: metres > 1000 && !confirmLong ? t("rcErrLong") : undefined,
  };
  const sentence = metres > 0 ? confirmSentence({ what, metres, road: roadName, towards, untilIso: endIso, now, lang }) : "";

  const save = async () => {
    setTried(true); setSaveError(undefined);
    if (Object.values(errors).some(Boolean) || !pieces.length) return;
    setBusy(true);
    try {
      const segments = pieces.map((p) => ({
        stretch_id: p.stretch_id,
        direction: (what === "ONE_WAY" ? (dir === "against" ? oppositeDir(p.direction) : p.direction) : "BOTH") as "BOTH" | "FORWARD" | "BACKWARD",
        ...(whole ? {} : { from_m: p.from_m, to_m: p.to_m }),
      }));
      const result = await createRoadUpdate({
        kind: what === "SLOW" ? "SLOW" : what, cause: cause as RoadUpdateCause, segments, allowed_vehicles: [],
        slowdown_factor: what === "SLOW" ? 2 : null,
        starts_at: startAt ? new Date(`${startAt}:00+05:45`).toISOString() : null,
        expected_end_at: endIso, note: note.trim() || null, confirm_long: confirmLong,
      });
      setSaved(result); sessionStorage.removeItem(DRAFT_KEY); setTried(false);
      await refresh();
    } catch (exc) {
      setSaveError(exc instanceof ApiError && exc.status === 401 ? t("rcSessionEnded") : message(exc));
    } finally { setBusy(false); }
  };

  const closures = useMemo(() => updatesToFeatures(updates.filter((u) => u.status !== "ENDED")), [updates]);
  const selection = useMemo(() => selectionToFeatures(pieces.map((p) => ({ ...p, length_m: p.length_m, direction: p.direction, one_way_on_map: p.one_way_on_map, mapped_directions: p.mapped_directions } as never))), [pieces]);
  const handles = useMemo(() => [ends.start && { at: ends.start, label: "A", name: lang === "ne" ? "सुरु (तान्न सकिन्छ)" : "Start of the selection. Drag to move." }, ends.end && { at: ends.end, label: "B", name: lang === "ne" ? "अन्त्य (तान्न सकिन्छ)" : "End of the selection. Drag to move." }].filter(Boolean) as Array<{ at: Coordinate; label: string; name: string }>, [ends.start, ends.end, lang]);
  const arrows = useMemo(() => {
    if (what !== "ONE_WAY" || line.length < 2) return undefined;
    const total = lineLength(line);
    const a = pointAtDistance(line, total * 0.3), b = pointAtDistance(line, total * 0.7);
    const bearAlong = a.bearing; const bearAgainst = (bearingBetween(toLonLat(toCoordinate(b.point)), line[Math.max(0, line.findIndex((p) => p === line[0]))] ?? line[0]!) + 0) % 360;
    return [
      { at: toCoordinate(a.point), bearing: bearAlong, label: t("rcTowards", { place: towardsEnd }), active: dir === "along", onClick: () => setDir("along") },
      { at: toCoordinate(b.point), bearing: (b.bearing + 180) % 360 || bearAgainst, label: t("rcTowards", { place: towardsStart }), active: dir === "against", onClick: () => setDir("against") },
    ];
  }, [what, line, dir, t, towardsEnd, towardsStart]);

  const fieldErr = (key: keyof typeof errors) => (tried || (key === "pick" && ends.start && !ends.end)) && errors[key] ? <p role="alert" className="mt-1 text-xs text-status-closed">{errors[key]}</p> : null;
  const reminders = updates.filter((u) => u.reminder_due);

  return <section className="relative h-full min-h-[640px] overflow-hidden bg-white rounded-lg">
    <RoutingMap vectorTiles ariaLabel="Road updates map" showGrid={false} showRoads={false} onPick={onPick} closures={closures} selection={selection}
      handles={handles} onHandleDrag={onHandleDrag} arrows={arrows} satelliteUrl={SATELLITE_URL} showSatellite={satellite && !!SATELLITE_URL} flyTo={fly} />
    {SATELLITE_URL && <div role="group" aria-label="Map type" className="absolute right-3 top-3 z-10 flex border border-line bg-white text-sm">
      {[[false, t("rcMap")], [true, t("rcSatellite")]].map(([v, label]) => <button key={String(v)} type="button" aria-pressed={satellite === v} onClick={() => setSatellite(v as boolean)} className={`min-h-10 px-3 font-semibold ${satellite === v ? "bg-slate-900 text-white" : ""}`}>{label as string}</button>)}
    </div>}
    {incidentId && photo?.url && <aside aria-label={t("rcPhotoTitle")} className="absolute bottom-3 right-3 z-10 w-[min(360px,calc(100%-1.5rem))] border border-line bg-white p-3 shadow-sm">
      <h2 className="mb-1 text-sm font-bold">{t("rcPhotoTitle")}</h2><PhotoNotes src={photo.url} /></aside>}
    <aside className="absolute left-3 top-3 z-10 max-h-[calc(100%-1.5rem)] w-[min(420px,calc(100%-1.5rem))] space-y-3 overflow-y-auto border border-line bg-white rounded-2xl p-4 text-ink">
      <header>
        <h1 className="text-lg font-bold">{t("roadControlTitle")}</h1>
        <p className="text-sm text-ink-muted">{t("roadControlHelp")}</p>
        {incidentId && <p className="text-xs text-ink-muted">{t("rcFromIncident")}</p>}
        <Link href="/staff/roads/routing" className="text-sm font-semibold text-brand-700 underline">{t("routingTools")}</Link>
      </header>

      {reminders.map((u) => <p key={u.id} role="status" className="border border-status-caution bg-amber-50 p-2 text-xs">{u.road_names.join(", ")}: {t("rcReminder", { when: formatWhen(u.starts_at) })}</p>)}

      {saved ? <section aria-label={t("rcSavedTitle")} className="space-y-2 border border-status-open p-3">
        <p role="status" className="text-sm font-bold text-status-open">{t("rcSavedTitle")}</p>
        <p className="text-sm">{sentence}</p>
        <UpdateRow update={saved} onChanged={async () => { await refresh(); const fresh = (await list.refetch()).data?.find((u) => u.id === saved.id); if (fresh) setSaved(fresh); }} />
        <button type="button" className={`${button} border-line`} onClick={clear}>{t("rcNew")}</button>
      </section> : <section aria-label="New road update" className="space-y-3">
        <fieldset className="space-y-2">
          <legend className="text-sm font-bold">{t("rcStepPick")}</legend>
          <p className="text-sm text-ink-muted">{!ends.start ? t("rcClickStart") : !ends.end && !whole ? t("rcClickEnd") : ""}</p>
          {selBusy && <p className="text-xs text-ink-muted">{t("rcSelecting")}</p>}
          {pieces.length > 0 && <p className="text-sm font-semibold" aria-live="polite">{t("rcSelected", { m: Math.round(metres * 10) / 10, road: roadName })}</p>}
          {pieces.length > 0 && <div className="flex items-end gap-2">
            <label className="flex-1 text-sm">{t("rcLengthLabel")}<input aria-label={t("rcLengthLabel")} inputMode="decimal" className={input} value={lengthText} onChange={(e) => setLengthEdit({ forMetres: metres, text: e.target.value })} onBlur={applyLength} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); applyLength(); } }} /></label>
          </div>}
          {pieces.length > 0 && <p className="text-xs text-ink-muted">{lengthMsg ?? t("rcLengthHelp")}</p>}
          <div className="flex flex-wrap gap-2">
            <button type="button" className={`${button} border-line`} onClick={undo} disabled={history.length === 0}>{t("rcUndo")}</button>
            <button type="button" className={`${button} border-line`} onClick={clear} disabled={!ends.start}>{t("rcClear")}</button>
            <button type="button" className={`${button} border-line`} onClick={selectWhole} disabled={!ends.start && !ends.end} title={t("rcWholeHelp")}>{t("rcWhole")}</button>
          </div>
          {detail && detail.alternatives.length > 1 && !whole && <div role="radiogroup" aria-label={t("rcWaysTitle")} className="space-y-1 border border-line p-2">
            <p className="text-xs font-semibold">{t("rcWaysTitle")}</p>
            {detail.alternatives.map((o, i) => <label key={i} className="flex items-center gap-2 text-sm"><input type="radio" name="way" checked={alt === i} onChange={() => setAlt(i)} />{t("rcWayOption", { roads: o.roads.filter((r) => r !== "an unnamed road").join(", ") || t("rcUnnamed"), m: Math.round(o.length_m) })}</label>)}
          </div>}
          {detail && detail.other_roads_near_start.length > 0 && <p className="text-xs text-status-caution">{t("rcNearOther", { roads: detail.other_roads_near_start.join(", ") })}</p>}
          {fieldErr("pick")}
          {selError && !tried && <p role="alert" className="text-xs text-status-closed">{selError}</p>}
        </fieldset>

        <fieldset className="space-y-2">
          <legend className="text-sm font-bold">{t("rcStepWhat")}</legend>
          <div role="radiogroup" aria-label={t("rcStepWhat")} className="grid grid-cols-3 gap-1">
            {([["CLOSED", "rcClosed"], ["ONE_WAY", "rcOneWay"], ["SLOW", "rcCaution"]] as const).map(([v, w]) => <button key={v} type="button" role="radio" aria-checked={what === v} onClick={() => { setWhat(v); setDir(null); }} className={`${button} ${what === v ? "!border-slate-900 !bg-slate-900 !text-white" : "border-line"}`}>{t(w)}</button>)}
          </div>
          {what === "ONE_WAY" && <p className="text-xs text-ink-muted">{dir ? t("rcTowards", { place: towards ?? "" }) : t("rcOneWayPick")}</p>}
          {fieldErr("direction")}
        </fieldset>

        <fieldset className="space-y-1">
          <legend className="text-sm font-bold">{t("rcStepWhy")}</legend>
          <select aria-label={t("rcStepWhy")} className={input} value={cause} onChange={(e) => setCause(e.target.value as RoadUpdateCause)}>
            <option value="">—</option>{Object.keys(CAUSE_LABELS).map((v) => <option key={v} value={v}>{causeWord(lang, v)}</option>)}</select>
          {fieldErr("cause")}
        </fieldset>

        <fieldset className="space-y-1">
          <legend className="text-sm font-bold">{t("rcStepUntil")}</legend>
          <div role="radiogroup" aria-label={t("rcStepUntil")} className="grid grid-cols-3 gap-1">
            {UNTIL.map((u) => <button key={u} type="button" role="radio" aria-checked={until === u} onClick={() => setUntil(u)} className={`${button} ${until === u ? "!border-slate-900 !bg-slate-900 !text-white" : "border-line"}`}>{t(UNTIL_WORD[u])}</button>)}
          </div>
          {until === "pick" && <input aria-label={t("rcUPick")} type="datetime-local" className={input} value={picked} onChange={(e) => setPicked(e.target.value)} />}
          {endIso && until !== "pick" && <p className="text-xs text-ink-muted">{whenWords(endIso, now)}</p>}
          {fieldErr("until")}
        </fieldset>

        <details className="text-sm"><summary className="min-h-10 cursor-pointer py-2 font-semibold">{t("rcMore")}</summary>
          <label className="mt-1 block">{t("rcStartTime")}<input aria-label={t("rcStartTime")} type="datetime-local" className={input} value={startAt} onChange={(e) => setStartAt(e.target.value)} /></label>
          <label className="mt-2 block">{t("rcNote")}<textarea className={input} rows={2} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} /></label>
        </details>

        {sentence && <div className="space-y-2 border border-slate-900 p-3">
          <h2 className="text-sm font-bold">{t("rcConfirmTitle")}</h2>
          <p className="text-sm font-semibold" aria-live="polite">{sentence}</p>
          {metres > 1000 && <label className="flex items-start gap-2 text-sm"><input type="checkbox" checked={confirmLong} onChange={(e) => setConfirmLong(e.target.checked)} />{t("rcLongConfirm", { m: Math.round(metres) })}</label>}
          {fieldErr("long")}
          {saveError && <p role="alert" className="text-sm text-status-closed">{saveError}</p>}
          <button type="button" disabled={busy} onClick={save} className={`${button} w-full !border-slate-900 !bg-slate-900 !text-white`}>{busy ? t("rcSaving") : t("rcSave")}</button>
        </div>}
        {!sentence && saveError && <p role="alert" className="text-sm text-status-closed">{saveError}</p>}
      </section>}

      {ends.start && pieces.length > 0 && !saved && <section aria-label={t("rcTitle")} className="space-y-1"><h2 className="text-sm font-bold text-ink-muted">{t("rcTitle")}</h2>{[...new Map(pieces.map((p) => [p.stretch_id, p])).values()].map((p) => <RoadCheck key={p.stretch_id} stretchId={p.stretch_id} name={p.name || p.stretch_id} />)}</section>}

      <ActiveClearances />
      {(["ACTIVE", "PLANNED", "ENDED"] as const).map((key) => { const items = updates.filter((u) => u.status === key); return <section key={key} aria-label={`${key.toLowerCase()} updates`} className="space-y-2">
        <h2 className="text-sm font-bold text-ink-muted">{{ ACTIVE: t("activeNow"), PLANNED: t("plannedWord"), ENDED: t("endedWord") }[key]} ({items.length})</h2>
        {items.map((u) => <UpdateRow key={u.id} update={u} onChanged={refresh} />)}
      </section>; })}
    </aside>
  </section>;
}
