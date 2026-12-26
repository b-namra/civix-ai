"use client";

import Link from "next/link";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Ban, BellRing, Construction } from "lucide-react";
import { Button } from "@/components/ui/kit";
import { Modal } from "@/components/ui/modal";
import { draftAlertFromIncident, rejectIncident, REJECT_CODES, type RejectCode } from "@/lib/api/official";
import { useT, type WordKey } from "@/lib/i18n";
import { AlertForm, why } from "./alert-form";

const field = "w-full min-h-10 rounded-lg border border-line bg-white px-3 py-2 text-sm text-ink";

/** The official tools of the inspector: alert from an incident, road closure from an incident, and reject with a reason. */
export function InspectorOfficial({ incidentId, enabled, onDone }: { incidentId: string; enabled: boolean; onDone: (message: string) => void }) {
  const { t } = useT();
  const [open, setOpen] = useState<"alert" | "reject" | null>(null);
  const toggle = (which: "alert" | "reject") => setOpen(open === which ? null : which);
  return <div className="flex flex-col gap-3 text-sm">
    <div className="flex flex-wrap gap-2">
      <Button variant="secondary" disabled={!enabled} onClick={() => toggle("alert")} aria-haspopup="dialog"><BellRing size={16} aria-hidden />{t("offAlertOpen")}</Button>
      {enabled
        ? <Link href={`/staff/roads?incident=${encodeURIComponent(incidentId)}`} className="inline-flex min-h-10 items-center justify-center gap-2 rounded-xl bg-white px-4 text-sm font-semibold text-ink ring-1 ring-line hover:bg-slate-50"><Construction size={16} aria-hidden />{t("offClosureOpen")}</Link>
        : <Button variant="secondary" disabled><Construction size={16} aria-hidden />{t("offClosureOpen")}</Button>}
      <Button variant="secondary" disabled={!enabled} onClick={() => toggle("reject")} aria-expanded={open === "reject"}><Ban size={16} aria-hidden />{t("offRejectOpen")}</Button>
    </div>
    {open === "alert" && <Modal title={t("offAlertOpen")} wide onClose={() => setOpen(null)}><AlertFromIncident incidentId={incidentId} onDone={(m) => { setOpen(null); onDone(m); }} /></Modal>}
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
