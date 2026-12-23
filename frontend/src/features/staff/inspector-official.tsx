"use client";

import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Ban, BellRing, Construction } from "lucide-react";
import { Button } from "@/components/ui/kit";
import { Modal } from "@/components/ui/modal";
import { ApiError } from "@/lib/api/http";
import { closureDraft, draftAlertFromIncident, rejectIncident, REJECT_CODES, type ClosureDraft, type RejectCode } from "@/lib/api/official";
import { createRoadUpdate } from "@/lib/api/road-updates";
import { useT, type WordKey } from "@/lib/i18n";
import { causeWord, kindWord } from "@/lib/staff-labels";
import { CAUSE_LABELS, KIND_LABELS, type RoadUpdateCause, type RoadUpdateKind } from "@/types/road-updates";
import { AlertForm, why } from "./alert-form";

const field = "w-full min-h-10 rounded-lg border border-line bg-white px-3 py-2 text-sm text-ink";
const localOf = (iso: string) => { const d = new Date(iso); const p = (n: number) => String(n).padStart(2, "0"); return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`; };

/** The official tools of the inspector: alert from an incident, road closure from an incident, and reject with a reason. */
export function InspectorOfficial({ incidentId, enabled, onDone }: { incidentId: string; enabled: boolean; onDone: (message: string) => void }) {
  const { t } = useT();
  const [open, setOpen] = useState<"alert" | "closure" | "reject" | null>(null);
  const toggle = (which: "alert" | "closure" | "reject") => setOpen(open === which ? null : which);
  return <div className="flex flex-col gap-3 text-sm">
    <div className="flex flex-wrap gap-2">
      <Button variant="secondary" disabled={!enabled} onClick={() => toggle("alert")} aria-haspopup="dialog"><BellRing size={16} aria-hidden />{t("offAlertOpen")}</Button>
      <Button variant="secondary" disabled={!enabled} onClick={() => toggle("closure")} aria-haspopup="dialog"><Construction size={16} aria-hidden />{t("offClosureOpen")}</Button>
      <Button variant="secondary" disabled={!enabled} onClick={() => toggle("reject")} aria-expanded={open === "reject"}><Ban size={16} aria-hidden />{t("offRejectOpen")}</Button>
    </div>
    {open === "alert" && <Modal title={t("offAlertOpen")} wide onClose={() => setOpen(null)}><AlertFromIncident incidentId={incidentId} onDone={(m) => { setOpen(null); onDone(m); }} /></Modal>}
    {open === "closure" && <Modal title={t("offClosureOpen")} wide onClose={() => setOpen(null)}><ClosureFromIncident incidentId={incidentId} onDone={(m) => { setOpen(null); onDone(m); }} /></Modal>}
    {open === "reject" && <RejectForm incidentId={incidentId} onDone={(m) => { setOpen(null); onDone(m); }} />}
  </div>;
}

function AlertFromIncident({ incidentId, onDone }: { incidentId: string; onDone: (message: string) => void }) {
  const { t } = useT();
  // Making the draft saves it, so it is made once per incident and reused when the section is opened again.
  const draft = useQuery({ queryKey: ["incident-alert-draft", incidentId], queryFn: () => draftAlertFromIncident(incidentId), staleTime: Infinity, retry: false });
  if (draft.isError) return <p role="alert" className="font-semibold text-status-closed">{t("offDraftFailed")} {why(draft.error)}</p>;
  if (!draft.data) return <p role="status" className="text-ink-muted">{t("offDrafting")}</p>;
  return <div className="rounded-xl bg-canvas p-3 ring-1 ring-line"><AlertForm alert={draft.data} onChanged={(a, m) => { if (a.status === "SENT" || a.status === "SCHEDULED") onDone(m); }} /></div>;
}

function ClosureFromIncident({ incidentId, onDone }: { incidentId: string; onDone: (message: string) => void }) {
  const { t } = useT();
  const draft = useQuery({ queryKey: ["incident-closure-draft", incidentId], queryFn: () => closureDraft(incidentId), gcTime: 0, retry: false });
  if (draft.isError) return <p role="alert" className="font-semibold text-status-closed">{draft.error instanceof ApiError && draft.error.code === "NO_ROAD_NEARBY" ? t("offNoRoad") : `${t("offDraftFailed")} ${why(draft.error)}`}</p>;
  if (!draft.data) return <p role="status" className="text-ink-muted">{t("offDrafting")}</p>;
  return <ClosureForm draft={draft.data} onDone={onDone} />;
}

function ClosureForm({ draft, onDone }: { draft: ClosureDraft; onDone: (message: string) => void }) {
  const { t, lang } = useT();
  const queries = useQueryClient();
  const [problem, setProblem] = useState<string>();
  const [kind, setKind] = useState<RoadUpdateKind>(draft.road_update.kind as RoadUpdateKind);
  const [cause, setCause] = useState<RoadUpdateCause>(draft.road_update.cause as RoadUpdateCause);
  const [from, setFrom] = useState(localOf(draft.road_update.starts_at));
  const [until, setUntil] = useState(localOf(draft.road_update.expected_end_at));
  const [note, setNote] = useState(draft.road_update.note ?? "");
  const [factor, setFactor] = useState(String(draft.road_update.slowdown_factor ?? 1.5));
  const [busy, setBusy] = useState(false);
  const send = async () => {
    setBusy(true); setProblem(undefined);
    try {
      await createRoadUpdate({ kind, cause, segments: draft.road_update.segments as never, allowed_vehicles: [], slowdown_factor: kind === "SLOW" ? Number(factor) : null, starts_at: new Date(from).toISOString(), expected_end_at: until ? new Date(until).toISOString() : null, note: note.trim() || null });
      void queries.invalidateQueries({ queryKey: ["official-road-updates"] });
      onDone(t("offClosureDone"));
    } catch (e) { setProblem(why(e)); } finally { setBusy(false); }
  };
  return <form onSubmit={(e) => e.preventDefault()} className="flex flex-col gap-2 rounded-xl bg-canvas p-3 ring-1 ring-line" aria-label={t("offClosureOpen")}>
    <p className="text-xs text-ink-muted">{t("offClosureHelp")} {t("offRoadNear", { d: Math.round(draft.distance_m) })}</p>
    <div className="grid grid-cols-2 gap-2">
      <label className="font-semibold">{t("offKind")}<select className={`${field} mt-1`} value={kind} onChange={(e) => setKind(e.target.value as RoadUpdateKind)}>{(Object.keys(KIND_LABELS) as RoadUpdateKind[]).filter((k) => k === "CLOSED" || k === "SLOW").map((k) => <option key={k} value={k}>{kindWord(lang, k)}</option>)}</select></label>
      <label className="font-semibold">{t("offCause")}<select className={`${field} mt-1`} value={cause} onChange={(e) => setCause(e.target.value as RoadUpdateCause)}>{(Object.keys(CAUSE_LABELS) as RoadUpdateCause[]).map((c) => <option key={c} value={c}>{causeWord(lang, c)}</option>)}</select></label>
      <label className="font-semibold">{t("offFrom")}<input type="datetime-local" className={`${field} mt-1`} value={from} onChange={(e) => setFrom(e.target.value)} /></label>
      <label className="font-semibold">{t("offUntil")}<input type="datetime-local" className={`${field} mt-1`} value={until} onChange={(e) => setUntil(e.target.value)} /></label>
    </div>
    {kind === "SLOW" && <label className="font-semibold">×<input className={`${field} mt-1`} inputMode="decimal" value={factor} onChange={(e) => setFactor(e.target.value)} /></label>}
    <label className="font-semibold">{t("offNote")}<textarea className={`${field} mt-1`} rows={2} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} /></label>
    {problem && <p role="alert" className="font-semibold text-status-closed">{problem}</p>}
    <Button busy={busy} disabled={!from} onClick={() => void send()}>{t("offClosureSend")}</Button>
  </form>;
}

function RejectForm({ incidentId, onDone }: { incidentId: string; onDone: (message: string) => void }) {
  const { t } = useT();
  const queries = useQueryClient();
  const [code, setCode] = useState<RejectCode>("NOT_A_PROBLEM");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string>();
  const send = async () => {
    setBusy(true); setProblem(undefined);
    try {
      const result = await rejectIncident(incidentId, code, reason.trim());
      void queries.invalidateQueries({ queryKey: ["civix"] });
      onDone(t("offRejectDone", { n: result.reporters_notified }));
    } catch (e) { setProblem(`${t("offRejectFailed")} ${why(e)}`); } finally { setBusy(false); }
  };
  return <form onSubmit={(e) => e.preventDefault()} className="flex flex-col gap-2 rounded-xl bg-canvas p-3 ring-1 ring-line" aria-label={t("offRejectOpen")}>
    <label className="font-semibold">{t("offReasonCode")}<select className={`${field} mt-1`} value={code} onChange={(e) => setCode(e.target.value as RejectCode)}>{REJECT_CODES.map((c) => <option key={c} value={c}>{t(`rej${c}` as WordKey)}</option>)}</select></label>
    <label className="font-semibold">{t("offReasonText")}<textarea className={`${field} mt-1`} rows={3} maxLength={1000} value={reason} onChange={(e) => setReason(e.target.value)} /></label>
    {problem && <p role="alert" className="font-semibold text-status-closed">{problem}</p>}
    <Button variant="danger" busy={busy} disabled={reason.trim().length < 5} onClick={() => void send()}>{t("offRejectSend")}</Button>
  </form>;
}
