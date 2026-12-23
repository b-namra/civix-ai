"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "@/components/ui/kit";
import { ApiError } from "@/lib/api/http";
import { createClearance, endClearance, listClearances, roadEvidence } from "@/lib/api/official";
import { useT, type WordKey } from "@/lib/i18n";
import { why } from "./alert-form";

const field = "w-full min-h-10 rounded-lg border border-line bg-white px-3 py-2 text-sm text-ink";
const when = (iso: string) => new Date(iso).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "Asia/Kathmandu" });

/** The evidence behind a road's status, and the staff "checked, clear" override with a reason and an expiry. */
export function RoadCheck({ stretchId, name, defaultOpen = false }: { stretchId: string; name: string; defaultOpen?: boolean }) {
  const { t } = useT();
  const client = useQueryClient();
  const [open, setOpen] = useState(defaultOpen);
  const [reason, setReason] = useState("");
  const [hours, setHours] = useState("6");
  const [message, setMessage] = useState<{ ok: boolean; text: string }>();
  const evidence = useQuery({ queryKey: ["road-evidence", stretchId], queryFn: () => roadEvidence(stretchId), enabled: open, retry: false });
  const clear = useMutation({
    mutationFn: () => createClearance({ stretch_ids: [stretchId], reason: reason.trim(), hours: Number(hours) }),
    onSuccess: (result) => { setMessage({ ok: true, text: t("rcCleared", { status: result.clearances[0]?.after.status ?? "OPEN" }) }); setReason(""); void client.invalidateQueries({ queryKey: ["road-evidence", stretchId] }); void client.invalidateQueries({ queryKey: ["official-clearances"] }); },
    onError: (error) => setMessage({ ok: false, text: error instanceof ApiError && error.code === "OFFICIAL_UPDATE_APPLIES" ? t("rcOfficialApplies") : t("rcClearFailed", { why: why(error) }) }),
  });
  const hoursValue = Number(hours);
  const valid = reason.trim().length >= 5 && hoursValue > 0 && hoursValue <= 72;
  return <div className="rounded-xl border border-line p-2 text-sm">
    <div className="flex items-center gap-2"><b className="min-w-0 flex-1 truncate">{name}</b>
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="min-h-9 rounded-lg border border-line px-2 text-xs font-semibold text-brand-700">{t("rcOpen")}</button></div>
    {open && <div className="mt-2 flex flex-col gap-2">
      {evidence.isPending && <p className="text-ink-muted">{t("loadingDots")}</p>}
      {evidence.isError && <p role="alert" className="text-status-closed">{why(evidence.error)}</p>}
      {evidence.data && <>
        <p><span className="text-ink-muted">{t("rcVerdict")}:</span> <b>{evidence.data.verdict.status}</b> ({Math.round(evidence.data.verdict.confidence * 100)}%)</p>
        <ul className="list-disc pl-5 text-xs text-ink-muted">{evidence.data.verdict.reasons.map((r, i) => <li key={i}>{r.text ?? r.code}</li>)}</ul>
        {evidence.data.items.length === 0 ? <p className="text-xs text-ink-muted">{t("rcNoItems", { h: evidence.data.window_hours })}</p>
          : <ul className="flex flex-col gap-1" aria-label="Evidence">{evidence.data.items.map((i) => <li key={i.id} className={`rounded-lg p-2 text-xs ring-1 ${i.counted ? "bg-white ring-line" : "bg-slate-50 text-ink-muted ring-line"}`}>
            <b>{i.kind === "PHOTO_MODEL" ? "Photo" : "Report"}</b> · {i.condition} · {when(i.observed_at)} · {i.counted ? `${t("rcCounted")} (${i.weight.toFixed(2)})` : `${t("rcNotCounted")}: ${i.not_counted_because ? t(`rcWhy_${i.not_counted_because}` as WordKey) : ""}`}</li>)}</ul>}
        {evidence.data.clearance?.active && <p className="rounded-lg bg-emerald-50 p-2 text-xs text-emerald-900">{evidence.data.clearance.reason} · {t("rcUntil", { when: when(evidence.data.clearance.expires_at) })}</p>}
      </>}
      <fieldset className="flex flex-col gap-2 rounded-lg bg-canvas p-2"><legend className="px-1 text-xs font-bold">{t("rcClearTitle")}</legend>
        <p className="text-xs text-ink-muted">{t("rcClearHelp")}</p>
        <label className="text-xs font-semibold">{t("rcReason")}<input className={`${field} mt-1`} maxLength={500} value={reason} onChange={(e) => { setReason(e.target.value); setMessage(undefined); }} /></label>
        <label className="text-xs font-semibold">{t("rcHours")}<input className={`${field} mt-1`} inputMode="numeric" value={hours} onChange={(e) => setHours(e.target.value)} /></label>
        {message && <p role={message.ok ? "status" : "alert"} className={`text-xs font-semibold ${message.ok ? "text-status-open" : "text-status-closed"}`}>{message.text}</p>}
        <Button disabled={!valid} busy={clear.isPending} onClick={() => clear.mutate()}>{t("rcClearSend")}</Button>
      </fieldset>
    </div>}
  </div>;
}

/** Roads staff have marked clear, with a way to end each early. */
export function ActiveClearances() {
  const { t } = useT();
  const client = useQueryClient();
  const list = useQuery({ queryKey: ["official-clearances"], queryFn: () => listClearances(true), retry: false });
  const end = useMutation({ mutationFn: (id: string) => endClearance(id), onSuccess: () => void client.invalidateQueries({ queryKey: ["official-clearances"] }) });
  const rows = list.data ?? [];
  return <section aria-label={t("rcActive")} className="space-y-1"><h2 className="text-sm font-bold text-ink-muted">{t("rcActive")} ({rows.length})</h2>
    {rows.length === 0 ? <p className="text-xs text-ink-muted">{t("rcNoneActive")}</p> : rows.map((c) => <div key={c.id} className="flex items-center gap-2 rounded-xl border border-line p-2 text-xs">
      <span className="min-w-0 flex-1"><b className="block truncate">{c.road_stretch_id}</b>{c.reason} · {t("rcUntil", { when: when(c.expires_at) })}</span>
      <button type="button" className="min-h-9 rounded-lg border border-line px-2 font-semibold" onClick={() => end.mutate(c.id)}>{t("rcEndClearance")}</button></div>)}
  </section>;
}
