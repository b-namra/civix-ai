"use client";

/* eslint-disable @next/next/no-img-element -- signed photo links change, so next/image cannot optimise them */

import { PlaceText } from "@/components/ui/place-text";
import { useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { MapPin, Route, X } from "lucide-react";
import { Button } from "@/components/ui/kit";
import { ApiError } from "@/lib/api/http";
import { getPublicIncident, meToo, type PublicStep } from "@/lib/api/public-incidents";
import { REPORT_CATEGORIES } from "@/lib/api/report";
import { officialToken } from "@/lib/api/road-updates";
import { useT, type WordKey } from "@/lib/i18n";
import { statusWord } from "@/lib/staff-labels";

const STEP_WORD: Record<PublicStep, WordKey> = {
  reported: "stepReported", combined: "stepCombined", verified: "stepVerified", acknowledged: "stepAcknowledged", assigned: "stepAssigned",
  work_started: "stepWorkStarted", resolved: "stepResolved", confirmed_by_reporter: "stepConfirmed", reopened: "stepReopened",
};
const day = (iso: string | null) => (iso ? new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "Asia/Kathmandu" }) : "");

/** One public problem: what it is, where, what happened so far, who is on it, photos and a plain summary. */
export function IncidentCard({ id, onClose }: { id: string; onClose: () => void }) {
  const { t, lang } = useT();
  const [message, setMessage] = useState<{ text: string; ok: boolean }>();
  const [busy, setBusy] = useState(false);
  const detail = useQuery({ queryKey: ["public-incident", id], queryFn: ({ signal }) => getPublicIncident(id, signal), retry: false, staleTime: 30_000 });
  const d = detail.data;
  const category = d ? REPORT_CATEGORIES.find((c) => c.id === d.report_category) : undefined;

  const sayMeToo = async () => {
    if (!officialToken.get()) { setMessage({ text: t("incMeTooSignIn"), ok: false }); return; }
    setBusy(true); setMessage(undefined);
    try {
      const result = await meToo(id);
      setMessage({ text: result.duplicate ? t("incMeTooAlready") : t("incMeTooDone"), ok: !result.duplicate });
      void detail.refetch();
    } catch (error) {
      const code = error instanceof ApiError ? error.code : undefined;
      setMessage({ text: code === "INCIDENT_CLOSED" ? t("incMeTooClosed") : code === "TOO_FAR" ? t("incMeTooFar") : error instanceof ApiError && error.status === 401 ? t("incMeTooSignIn") : t("incMeTooFailed"), ok: false });
    } finally { setBusy(false); }
  };

  return <aside aria-label="Problem details" className="flex max-h-[70dvh] w-[min(94vw,24rem)] flex-col gap-3 overflow-y-auto rounded-2xl bg-white p-4 text-sm shadow-2xl ring-1 ring-line">
    <div className="flex items-start gap-2">
      <div className="min-w-0 flex-1">
        <h2 className="text-base font-black">{category ? category[lang] : d?.report_category ?? "…"}</h2>
        {d && <p className="mt-0.5 flex items-center gap-1 text-ink-muted"><MapPin size={14} aria-hidden />{d.latitude !== null && d.longitude !== null ? <PlaceText lat={d.latitude} lon={d.longitude} fallback={d.place_name ?? t("incPlace")} /> : (d.place_name ?? t("incPlace"))}</p>}
      </div>
      <button type="button" onClick={onClose} aria-label={t("close")} className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full hover:bg-black/5"><X size={18} /></button>
    </div>
    {detail.isPending && <p role="status" className="text-ink-muted">{t("incLoading")}</p>}
    {detail.isError && <p role="alert" className="text-status-closed">{t("incLoadFailed")}</p>}
    {d && <>
      <div className="flex flex-wrap gap-2 text-xs font-bold">
        <span className="rounded-full bg-brand-50 px-2.5 py-1 text-brand-700">{statusWord(lang, d.status)}</span>
        <span className="rounded-full bg-slate-100 px-2.5 py-1">{t("incReports", { n: d.report_count })}</span>
      </div>

      <section aria-label={t("incTimeline")}>
        <h3 className="mb-1 text-xs font-bold uppercase tracking-wide text-ink-muted">{t("incTimeline")}</h3>
        <ol className="flex flex-col gap-1 border-l-2 border-brand-100 pl-3">
          {d.timeline.map((step, i) => <li key={`${step.step}-${i}`} className="flex justify-between gap-2"><span>{t(STEP_WORD[step.step] ?? "stepReported")}</span><span className="shrink-0 text-ink-muted">{day(step.at)}</span></li>)}
        </ol>
      </section>

      {(d.responsible_office || d.due_at) && <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
        {d.responsible_office && <><dt className="text-ink-muted">{t("incOffice")}</dt><dd>{d.responsible_office.name}{d.responsible_office.confirmed ? "" : ` ${t("incOfficeDraft")}`}</dd></>}
        {d.due_at && <><dt className="text-ink-muted">{t("incDue")}</dt><dd>{day(d.due_at)}</dd></>}
      </dl>}

      {d.after_photo && <figure><figcaption className="mb-1 text-xs font-bold uppercase tracking-wide text-ink-muted">{t("incAfterPhoto")}</figcaption>
        {}<img src={d.after_photo.url} alt={t("incAfterPhoto")} className="max-h-48 w-full rounded-xl object-cover" /></figure>}
      {d.photos.length > 0 && <section><h3 className="mb-1 text-xs font-bold uppercase tracking-wide text-ink-muted">{t("incPhotos")}</h3>
        <div className="grid grid-cols-2 gap-2">{d.photos.map((p, i) => <figure key={i}><img src={p.url} alt={`${t("incPhotos")} ${i + 1}`} className="h-28 w-full rounded-xl object-cover" />{(p.taken_on || p.road_name) && <figcaption className="mt-0.5 text-xs text-ink-muted" data-testid="public-photo-caption">{[p.taken_on, p.road_name].filter(Boolean).join(" · ")}</figcaption>}</figure>)}</div></section>}
      {d.public_notes.length > 0 && <section><h3 className="mb-1 text-xs font-bold uppercase tracking-wide text-ink-muted">{t("incNotes")}</h3>
        {d.public_notes.map((n, i) => <p key={i} className="rounded-lg bg-slate-50 p-2">{n.text}<span className="block text-xs text-ink-muted">{day(n.at)}</span></p>)}</section>}

      <section className="rounded-xl bg-slate-50 p-3" aria-label={t("incSummaryLabel")}>
        <h3 className="text-xs font-bold uppercase tracking-wide text-ink-muted">{t("incSummaryLabel")}</h3>
        <p className="mt-1">{d.summary.text}</p>
        <p className="mt-1 text-xs text-ink-muted">{t("incSummaryNote")}</p>
      </section>

      <div className="flex flex-col gap-2">
        {d.status !== "RESOLVED" && <Button variant="secondary" busy={busy} onClick={sayMeToo}>{t("incMeToo")}</Button>}
        {message && <p role="status" className={`text-sm font-semibold ${message.ok ? "text-brand-700" : "text-status-closed"}`}>{message.text}{!officialToken.get() && message.text === t("incMeTooSignIn") && <> <Link href="/profile" className="underline">{t("signInWord")}</Link></>}</p>}
        {d.latitude !== null && d.longitude !== null && <Link href={`/route?avoid=${d.latitude.toFixed(5)},${d.longitude.toFixed(5)}`} className="inline-flex h-11 items-center justify-center gap-2 rounded-xl bg-brand-600 text-sm font-bold text-white hover:bg-brand-700"><Route size={16} aria-hidden />{t("incAvoid")}</Link>}
      </div>
    </>}
  </aside>;
}
