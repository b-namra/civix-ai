"use client";

import { pollUnlessLive, useStreamState } from "@/lib/api/staff-events";
import { useCallback, useMemo, useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { History, MousePointerClick, Route, Trash2 } from "lucide-react";
import { useT } from "@/lib/i18n";
import { causeWord, kindWord } from "@/lib/staff-labels";
import { RoutingMap } from "@/features/routing/routing-map";
import { ApiError } from "@/lib/api/http";
import {
  createRoadUpdate, editRoadUpdate, endRoadUpdate, extendRoadUpdate, listRoadUpdates,
  roadUpdateHistory, selectStretches,
} from "@/lib/api/road-updates";
import {
  CAUSE_LABELS, KIND_LABELS, type RoadUpdate, type RoadUpdateCause, type RoadUpdateDirection,
  type RoadUpdateEvent, type RoadUpdateKind, type SelectedStretch,
} from "@/types/road-updates";
import type { Coordinate, Vehicle } from "@/types/routing";
import { ActiveClearances, RoadCheck } from "@/features/staff/road-checks";
import { formatWhen, isoToLocalInput, localInputToIso, selectionToFeatures, updatesToFeatures } from "./geo";

const input = "w-full min-h-10 rounded-lg border border-line bg-white px-3 py-2 text-sm text-ink";
const button = "inline-flex min-h-10 items-center justify-center gap-1.5 rounded-xl border bg-white px-3 text-sm font-semibold";
const message = (exc: unknown) => (exc instanceof Error ? exc.message : "Something went wrong.");
const VEHICLES: Array<[Vehicle, string]> = [["CAR", "Cars"], ["MOTORCYCLE", "Motorbikes"], ["FOOT", "People on foot"]];

/** Road control. The staff header (and its sign-out) comes from the staff shell. */
export function OfficialWorkspace() { return <RoadUpdatesScreen />; }

type Pick = SelectedStretch & { chosen: RoadUpdateDirection };

function RoadUpdatesScreen() {
  const { t } = useT();
  const [mode, setMode] = useState<"road" | "between">("road");
  const [pins, setPins] = useState<Coordinate[]>([]);
  const [picked, setPicked] = useState<Pick[]>([]);
  const [error, setError] = useState<string>();
  const [notice, setNotice] = useState<string>();

  const stream = useStreamState();
  const list = useQuery({ queryKey: ["official-road-updates"], queryFn: listRoadUpdates, refetchInterval: pollUnlessLive(stream), retry: false });
  const updates = useMemo(() => list.data ?? [], [list.data]);
  const refresh = useCallback(async () => { await list.refetch(); }, [list]);

  const add = (stretches: SelectedStretch[]) => setPicked((current) => {
    const known = new Set(current.map((p) => p.stretch_id));
    return [...current, ...stretches.filter((s) => !known.has(s.stretch_id)).map((s) => ({ ...s, chosen: "BOTH" as RoadUpdateDirection }))];
  });
  const onPick = async (point: Coordinate) => {
    setError(undefined); setNotice(undefined);
    try {
      if (mode === "road") { add((await selectStretches({ point })).stretches); return; }
      if (pins.length === 0) { setPins([point]); return; }
      const result = await selectStretches({ start: pins[0], end: point });
      setPins([]);
      add(result.stretches);
    } catch (exc) { setPins([]); setError(message(exc)); }
  };

  const groups = useMemo(() => ({
    ACTIVE: updates.filter((u) => u.status === "ACTIVE"),
    PLANNED: updates.filter((u) => u.status === "PLANNED"),
    ENDED: updates.filter((u) => u.status === "ENDED"),
  }), [updates]);
  const closures = useMemo(() => updatesToFeatures(updates.filter((u) => u.status !== "ENDED")), [updates]);
  const selection = useMemo(() => selectionToFeatures(picked), [picked]);

  return <section className="relative h-full min-h-[640px] overflow-hidden bg-white rounded-lg">
    <RoutingMap vectorTiles ariaLabel="Road updates map" showGrid={false} showRoads={false} onPick={onPick} closures={closures} selection={selection} pins={pins} />
    <aside className="absolute left-3 top-3 z-10 max-h-[calc(100%-1.5rem)] w-[min(420px,calc(100%-1.5rem))] space-y-3 overflow-y-auto border border-line bg-white rounded-2xl shadow-sm/95 p-4 text-ink">
      <header>
        <h1 className="text-lg font-bold">{t("roadControlTitle")}</h1>
        <p className="text-sm text-ink-muted">{t("roadControlHelp")}</p>
        <Link href="/staff/roads/routing" className="text-sm font-semibold text-brand-700 underline">{t("routingTools")}</Link>
      </header>

      <div role="radiogroup" aria-label={t("selectHow")} className="grid grid-cols-2 gap-1">
        <button type="button" role="radio" aria-checked={mode === "road"} onClick={() => { setMode("road"); setPins([]); }} className={`${button} ${mode === "road" ? "border-brand-500 bg-brand-50 text-brand-700" : "border-line text-ink-muted"}`}><MousePointerClick size={16} />{t("clickARoad")}</button>
        <button type="button" role="radio" aria-checked={mode === "between"} onClick={() => setMode("between")} className={`${button} ${mode === "between" ? "border-brand-500 bg-brand-50 text-brand-700" : "border-line text-ink-muted"}`}><Route size={16} />{t("twoPoints")}</button>
      </div>
      <p className="text-sm text-ink-muted">{mode === "road" ? t("clickRoadHelp") : t("twoPointsHelp")}</p>
      {error && <p role="alert" className="text-xs text-status-closed">{error}</p>}
      {list.error && !(list.error instanceof ApiError && list.error.status === 401) && <p role="alert" className="text-xs text-status-closed">{list.error.message}</p>}
      {notice && <p role="status" className="text-xs text-status-open">{notice}</p>}

      {picked.length > 0 && <section aria-label={t("rcTitle")} className="space-y-1"><h2 className="text-sm font-bold text-ink-muted">{t("rcTitle")}</h2>{picked.map((p) => <RoadCheck key={p.stretch_id} stretchId={p.stretch_id} name={p.name || p.stretch_id} />)}</section>}

      {picked.length > 0 && <NewUpdateForm picked={picked} setPicked={setPicked} onSaved={async (saved) => { setPicked([]); setNotice(`Saved: ${saved.road_names.join(", ")}. Open trips are checked now.`); await refresh(); }} />}

      <ActiveClearances />

      {(["ACTIVE", "PLANNED", "ENDED"] as const).map((key) => <section key={key} aria-label={`${key.toLowerCase()} updates`} className="space-y-2">
        <h2 className="text-sm font-bold text-ink-muted">{{ ACTIVE: t("activeNow"), PLANNED: t("plannedWord"), ENDED: t("endedWord") }[key]} ({groups[key].length})</h2>
        {groups[key].map((u) => <UpdateRow key={u.id} update={u} onChanged={refresh} />)}
      </section>)}
    </aside>
  </section>;
}

function NewUpdateForm({ picked, setPicked, onSaved }: { picked: Pick[]; setPicked: (p: Pick[]) => void; onSaved: (saved: RoadUpdate) => Promise<void> }) {
  const { t, lang } = useT();
  const [kind, setKind] = useState<RoadUpdateKind>("CLOSED");
  const [cause, setCause] = useState<RoadUpdateCause>("CONSTRUCTION");
  const [allowed, setAllowed] = useState<Vehicle[]>(["MOTORCYCLE", "FOOT"]);
  const [factor, setFactor] = useState(2);
  const [starts, setStarts] = useState("");
  const [ends, setEnds] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);
  const total = picked.reduce((sum, p) => sum + p.length_m, 0);
  const oneWay = kind === "ONE_WAY";

  const setDirection = (id: string, chosen: RoadUpdateDirection) => setPicked(picked.map((p) => (p.stretch_id === id ? { ...p, chosen } : p)));
  const save = async () => {
    setBusy(true); setError(undefined);
    try {
      const saved = await createRoadUpdate({
        kind, cause,
        segments: picked.map((p) => ({ stretch_id: p.stretch_id, direction: oneWay && p.chosen === "BOTH" ? (p.direction ?? "FORWARD") : p.chosen })),
        allowed_vehicles: kind === "VEHICLE_RESTRICTION" ? allowed : [],
        slowdown_factor: kind === "SLOW" ? factor : null,
        starts_at: localInputToIso(starts), expected_end_at: localInputToIso(ends), note: note.trim() || null,
      });
      await onSaved(saved);
    } catch (exc) { setError(message(exc)); } finally { setBusy(false); }
  };

  return <article aria-label="New road update" className="space-y-2 border border-brand-500 p-3 text-xs">
    <h2 className="text-sm font-bold text-brand-700">{t("previewWord")}: {picked.length} {picked.length === 1 ? t("stretchWord") : t("stretchesWord")}, {(total / 1000).toFixed(2)} km</h2>
    <ul className="space-y-1">
      {picked.map((p) => <li key={p.stretch_id} className="flex items-center gap-2">
        <span className="flex-1">{p.name} <span className="text-ink-muted">{Math.round(p.length_m)} m{p.one_way_on_map ? ", one-way on the map" : ""}</span></span>
        <select aria-label={`Direction for ${p.name}`} className="border border-line bg-white rounded-lg text-xs" value={p.chosen} onChange={(e) => setDirection(p.stretch_id, e.target.value as RoadUpdateDirection)}>
          {!oneWay && <option value="BOTH">{t("bothDirections")}</option>}
          {oneWay && p.chosen === "BOTH" && <option value="BOTH" disabled>{t("ruPickDirection")}</option>}
          {(["FORWARD", "BACKWARD"] as const).filter((d) => p.mapped_directions.includes(d)).map((d) => <option key={d} value={d}>{d === p.direction ? t("ruDirClicks") : d === "FORWARD" ? t("ruDirAlong") : t("ruDirAgainst")}</option>)}
        </select>
        <button type="button" aria-label={`Remove ${p.name}`} onClick={() => setPicked(picked.filter((x) => x.stretch_id !== p.stretch_id))} className="text-ink-muted"><Trash2 size={12} /></button>
      </li>)}
    </ul>
    {oneWay && <p className="text-xs text-ink-muted">{t("ruOneWayHelp")}</p>}
    <div className="grid grid-cols-2 gap-2">
      <label className="text-sm">{t("typeWord")}<select className={input} value={kind} onChange={(e) => setKind(e.target.value as RoadUpdateKind)}>{Object.keys(KIND_LABELS).map((v) => <option key={v} value={v}>{kindWord(lang, v)}</option>)}</select></label>
      <label className="text-sm">{t("causeWord")}<select className={input} value={cause} onChange={(e) => setCause(e.target.value as RoadUpdateCause)}>{Object.keys(CAUSE_LABELS).map((v) => <option key={v} value={v}>{causeWord(lang, v)}</option>)}</select></label>
    </div>
    {kind === "VEHICLE_RESTRICTION" && <fieldset className="flex gap-3 text-xs"><legend className="mb-1">{t("ruStillAllowed")}</legend>
      {VEHICLES.map(([v, l]) => <label key={v} className="flex items-center gap-1"><input type="checkbox" checked={allowed.includes(v)} onChange={(e) => setAllowed(e.target.checked ? [...allowed, v] : allowed.filter((x) => x !== v))} />{l}</label>)}
    </fieldset>}
    {kind === "SLOW" && <label className="block text-xs">Takes this many times longer than normal<input className={input} type="number" min={1.1} max={10} step={0.1} value={factor} onChange={(e) => setFactor(Number(e.target.value))} /></label>}
    <div className="grid grid-cols-2 gap-2">
      <label className="text-sm">{t("startsLabel")}<input aria-label="Starts" className={input} type="datetime-local" value={starts} onChange={(e) => setStarts(e.target.value)} /></label>
      <label className="text-sm">{t("endsLabel")}<input aria-label="Expected to end" className={input} type="datetime-local" value={ends} onChange={(e) => setEnds(e.target.value)} /></label>
    </div>
    <label className="block text-sm">{t("staffNote")}<textarea className={input} maxLength={1000} rows={2} value={note} onChange={(e) => setNote(e.target.value)} /></label>
    {error && <p role="alert" className="text-status-closed">{error}</p>}
    <div className="flex gap-2">
      <button type="button" disabled={busy || (oneWay && picked.some((p) => p.chosen === "BOTH" && !p.direction))} onClick={save} className={`${button} border-brand-500 text-brand-700`}>{busy ? t("savingWord") : t("saveRoadUpdate")}</button>
      <button type="button" onClick={() => setPicked([])} className={`${button} border-line text-ink`}>{t("clearSelection")}</button>
    </div>
  </article>;
}

function UpdateRow({ update, onChanged }: { update: RoadUpdate; onChanged: () => Promise<void> }) {
  const { t, lang } = useT();
  const [open, setOpen] = useState<"edit" | "extend" | "history" | "roads">();
  const [history, setHistory] = useState<RoadUpdateEvent[]>();
  const [newEnd, setNewEnd] = useState(isoToLocalInput(update.expected_end_at));
  const [newNote, setNewNote] = useState(update.note ?? "");
  const [newCause, setNewCause] = useState<RoadUpdateCause>(update.cause);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string>();
  const run = async (action: () => Promise<unknown>) => {
    setError(undefined);
    try { await action(); setOpen(undefined); setReason(""); await onChanged(); } catch (exc) { setError(message(exc)); }
  };
  const showHistory = async () => {
    if (open === "history") { setOpen(undefined); return; }
    try { setHistory(await roadUpdateHistory(update.id)); setOpen("history"); } catch (exc) { setError(message(exc)); }
  };
  const live = update.status !== "ENDED";

  return <article aria-label={`Road update ${update.road_names.join(", ")}`} className="space-y-1 rounded-xl border border-line p-3 text-sm">
    <p><b>{update.road_names.join(", ") || t("ruUnnamed")}</b>: {kindWord(lang, update.kind)}, {causeWord(lang, update.cause).toLowerCase()}{update.kind === "SLOW" && update.slowdown_factor ? ` (×${update.slowdown_factor})` : ""}</p>
    <p className="text-ink-muted">{formatWhen(update.starts_at)} → {update.ended_at ? t("ruEnded", { when: formatWhen(update.ended_at) }) : formatWhen(update.expected_end_at)}. {t("ruBy", { who: update.created_by ?? t("ruUnknown") })}{update.updated_by && update.updated_by !== update.created_by ? t("ruLastChanged", { who: update.updated_by }) : ""}.</p>
    {update.note && <p className="text-ink">{t("ruNote", { note: update.note })}</p>}
    {!update.on_current_map && <p className="text-status-caution">{t("ruNotOnMap")}</p>}
    <div className="flex flex-wrap gap-1">
      {live && <button type="button" className={`${button} border-status-closed text-status-closed`} onClick={() => run(() => endRoadUpdate(update.id, update.version, reason || undefined))}>{t("endNow")}</button>}
      {live && <button type="button" className={`${button} border-line`} onClick={() => setOpen(open === "extend" ? undefined : "extend")}>{t("extendWord")}</button>}
      {live && <button type="button" className={`${button} border-line`} onClick={() => setOpen(open === "edit" ? undefined : "edit")}>{t("editWord")}</button>}
      <button type="button" aria-expanded={open === "roads"} className={`${button} border-line`} onClick={() => setOpen(open === "roads" ? undefined : "roads")}>{t("rcRowOpen")}</button>
      <button type="button" className={`${button} flex items-center gap-1 border-line`} onClick={showHistory}><History size={14} />{t("historyWord")}</button>
    </div>
    {open === "roads" && <section aria-label={t("rcRowRoads")} className="space-y-1">
      <h3 className="text-xs font-bold text-ink-muted">{t("rcRowRoads")}</h3>
      {update.segments.map((seg, i) => <RoadCheck key={seg.stretch_id} stretchId={seg.stretch_id} defaultOpen={update.segments.length === 1}
        name={update.segments.length === update.road_names.length ? update.road_names[i] || seg.stretch_id : `${update.road_names[0] ?? t("ruUnnamed")} (${i + 1}/${update.segments.length})`} />)}
    </section>}
    {open === "extend" && <div className="flex gap-1">
      <input aria-label="New end time" type="datetime-local" className={input} value={newEnd} onChange={(e) => setNewEnd(e.target.value)} />
      <button type="button" className={`${button} border-brand-500`} onClick={() => run(() => extendRoadUpdate(update.id, update.version, localInputToIso(newEnd) ?? "", reason || undefined))}>{t("saveWord")}</button>
    </div>}
    {open === "edit" && <div className="space-y-1">
      <select aria-label="Cause" className={input} value={newCause} onChange={(e) => setNewCause(e.target.value as RoadUpdateCause)}>{Object.keys(CAUSE_LABELS).map((v) => <option key={v} value={v}>{causeWord(lang, v)}</option>)}</select>
      <textarea aria-label="Note" className={input} rows={2} maxLength={1000} value={newNote} onChange={(e) => setNewNote(e.target.value)} />
      <input aria-label="Reason for the change" placeholder={t("reasonForChange")} className={input} value={reason} onChange={(e) => setReason(e.target.value)} />
      <button type="button" className={`${button} border-brand-500`} onClick={() => run(() => editRoadUpdate(update.id, update.version, { cause: newCause, note: newNote.trim() || null }, reason || undefined))}>{t("ruSaveChanges")}</button>
    </div>}
    {open === "history" && history && <ol className="space-y-0.5 border-l border-line pl-2 text-ink-muted">
      {history.map((e, i) => <li key={i}>{formatWhen(e.at)}: {t("ruHistoryBy", { action: e.action.replace("_", " ").toLowerCase(), who: e.by ?? t("ruUnknown") })}{e.reason ? `: ${e.reason}` : ""}</li>)}
    </ol>}
    {error && <p role="alert" className="text-status-closed">{error}</p>}
  </article>;
}
