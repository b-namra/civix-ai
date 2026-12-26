"use client";

import { useState } from "react";
import { History } from "lucide-react";
import { useT } from "@/lib/i18n";
import { causeWord, kindWord } from "@/lib/staff-labels";
import { editRoadUpdate, endRoadUpdate, extendRoadUpdate, roadUpdateHistory } from "@/lib/api/road-updates";
import { CAUSE_LABELS, type RoadUpdate, type RoadUpdateCause, type RoadUpdateEvent } from "@/types/road-updates";
import { RoadCheck } from "@/features/staff/road-checks";
import { formatWhen, isoToLocalInput, localInputToIso } from "./geo";

const input = "w-full min-h-10 rounded-lg border border-line bg-white px-3 py-2 text-sm text-ink";
const button = "inline-flex min-h-10 items-center justify-center gap-1.5 rounded-xl border bg-white px-3 text-sm font-semibold";
const message = (exc: unknown) => (exc instanceof Error ? exc.message : "Something went wrong.");

/** One saved road update with its Edit, Extend and Reopen actions. */
export function UpdateRow({ update, onChanged }: { update: RoadUpdate; onChanged: () => Promise<void> }) {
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
      {live && <button type="button" className={`${button} border-status-closed text-status-closed`} onClick={() => run(() => endRoadUpdate(update.id, update.version, reason || undefined))}>{update.kind === "CLOSED" ? t("rcReopen") : t("endNow")}</button>}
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
