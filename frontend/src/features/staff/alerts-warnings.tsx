"use client";

import Link from "next/link";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { BellRing, Construction, Plus } from "lucide-react";
import { Button, Card, EmptyState, ErrorState } from "@/components/ui/kit";
import { API_URL } from "@/lib/api/http";
import { isDemoData } from "@/lib/api/client";
import { listRoadUpdates } from "@/lib/api/road-updates";
import { listAreaAlerts, type AlertStatus, type AreaAlert } from "@/lib/api/official";
import { pollUnlessLive, useStreamState } from "@/lib/api/staff-events";
import { CAUSE_LABELS, KIND_LABELS } from "@/types/road-updates";
import { useT, type WordKey } from "@/lib/i18n";
import { AlertForm } from "./alert-form";

const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "Asia/Kathmandu" }) : "—");
const STATUSES: AlertStatus[] = ["DRAFT", "SCHEDULED", "SENT", "ENDED", "CANCELLED"];
const STATUS_WORD: Record<AlertStatus, WordKey> = { DRAFT: "aaDRAFT", SCHEDULED: "aaSCHEDULED", SENT: "aaSENT", ENDED: "aaENDED", CANCELLED: "aaCANCELLED" };
const TONE: Record<AlertStatus, string> = { DRAFT: "bg-slate-100 text-slate-700", SCHEDULED: "bg-amber-100 text-amber-900", SENT: "bg-emerald-100 text-emerald-900", ENDED: "bg-slate-100 text-slate-500", CANCELLED: "bg-slate-100 text-slate-500" };

/** Alerts & warnings: official area alerts (create, schedule, edit, end) and the road warnings in force. */
export function AlertsWarnings() {
  const { t, lang } = useT();
  const client = useQueryClient();
  const stream = useStreamState();
  const [filter, setFilter] = useState<AlertStatus | "ALL">("ALL");
  const [editing, setEditing] = useState<AreaAlert | "new" | null>(null);
  const roads = useQuery({ queryKey: ["official-road-updates"], queryFn: listRoadUpdates, enabled: !isDemoData, refetchInterval: pollUnlessLive(stream), retry: false });
  const alerts = useQuery({ queryKey: ["official-area-alerts"], queryFn: () => listAreaAlerts(), enabled: !isDemoData, refetchInterval: pollUnlessLive(stream, 30_000), retry: false });
  const active = (roads.data ?? []).filter((r) => r.status !== "ENDED");
  const shown = (alerts.data ?? []).filter((a) => filter === "ALL" || a.status === filter);
  const changed = () => void client.invalidateQueries({ queryKey: ["official-area-alerts"] });
  return <div className="h-full overflow-y-auto bg-canvas p-4 text-ink md:p-6"><div className="mx-auto flex max-w-4xl flex-col gap-5">
    <div><h1 className="flex items-center gap-2 text-xl font-bold"><BellRing size={20} className="text-brand-600" />{t("alertsWarningsTitle")}</h1>
      <p className="mt-1 text-sm text-ink-muted">{t("alertsWarningsHelp")}</p></div>
    <Card className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2"><h2 className="flex flex-1 items-center gap-2 text-base font-bold"><BellRing size={18} aria-hidden />{t("aaTitle")}</h2>
        {!isDemoData && <Button onClick={() => setEditing("new")}><Plus size={16} aria-hidden />{t("aaNew")}</Button>}</div>
      <p className="text-xs text-ink-muted">{t("aaHelp")} <a href={`${API_URL}/alerts/cap.xml`} target="_blank" rel="noopener noreferrer" className="font-semibold text-brand-700 underline">{t("aaCapFeed")}</a></p>
      <div className="flex flex-wrap gap-1.5" role="group" aria-label="Status filter">
        {(["ALL", ...STATUSES] as const).map((s) => <button key={s} type="button" aria-pressed={filter === s} onClick={() => setFilter(s)} className={`h-8 rounded-full px-3 text-xs font-semibold ${filter === s ? "bg-brand-600 text-white" : "bg-white ring-1 ring-line"}`}>{s === "ALL" ? t("aaStatusAll") : t(STATUS_WORD[s])}</button>)}</div>
      {editing === "new" && <div className="rounded-xl bg-canvas p-3 ring-1 ring-line"><AlertForm onChanged={() => { changed(); }} onClose={() => setEditing(null)} /></div>}
      {isDemoData ? <EmptyState title="Sample data">Live alerts need the real server.</EmptyState>
        : alerts.isError ? <ErrorState title={t("alertsFeedLoadFailed")} onRetry={() => void alerts.refetch()} />
        : alerts.isPending ? <p className="text-sm text-ink-muted">{t("loadingDots")}</p>
        : shown.length === 0 ? <EmptyState title={t("aaNone")}>{t("alertsDraftHelp")}</EmptyState>
        : <ul className="flex flex-col gap-2">{shown.map((a) => <li key={a.id} className="rounded-xl bg-white p-3 text-sm ring-1 ring-line">
          <div className="flex flex-wrap items-center gap-2"><span className={`rounded-full px-2 py-0.5 text-xs font-bold ${TONE[a.status]}`}>{t(STATUS_WORD[a.status])}</span>
            <strong className="min-w-0 flex-1">{a.text[lang].headline || a.text.en.headline}</strong>
            <span className="text-xs text-ink-muted">{a.severity} · {a.area.kind === "WARD" ? `${t("aaWard")} ${a.area.name ?? ""}` : a.area.name ?? a.area.kind}</span>
            <Button variant="ghost" onClick={() => setEditing(editing !== "new" && editing?.id === a.id ? null : a)}>{t("aaEdit")}</Button></div>
          <p className="mt-0.5 text-xs text-ink-muted">{a.sent_at ? `${when(a.sent_at)}` : a.send_at ? `${t("aaSCHEDULED")} ${when(a.send_at)}` : when(a.created_at)} → {when(a.expires_at)}{a.delivery?.people != null ? ` · ${a.delivery.people === 1 ? t("aaSentOne") : t("aaSent", { n: a.delivery.people })}` : ""}</p>
          {editing !== "new" && editing?.id === a.id && <div className="mt-3 border-t border-line pt-3"><AlertForm alert={a} onChanged={() => changed()} onClose={() => setEditing(null)} /></div>}
        </li>)}</ul>}
    </Card>
    <Card className="flex flex-col gap-3">
      <h2 className="flex items-center gap-2 text-base font-bold"><Construction size={18} aria-hidden />{t("roadWarningsTitle")}</h2>
      {isDemoData ? <EmptyState title="Sample data">Live warnings need the real server.</EmptyState>
        : roads.isError ? <ErrorState title={t("roadWarningsLoadFailed")} onRetry={() => void roads.refetch()} />
        : roads.isPending ? <p className="text-sm text-ink-muted">{t("loadingDots")}</p>
        : active.length === 0 ? <EmptyState title={t("noRoadWarnings")}>{t("nothingClosed")}</EmptyState>
        : <ul className="flex flex-col gap-2">{active.map((r) => <li key={r.id} className="rounded-xl bg-canvas p-3 text-sm ring-1 ring-line"><strong>{r.road_names.join(", ") || t("unnamedRoad")}</strong> · {KIND_LABELS[r.kind]} · {CAUSE_LABELS[r.cause]}<span className="mt-0.5 block text-xs text-ink-muted">{r.status === "PLANNED" ? t("startsWord") : t("sinceWord")} {when(r.starts_at ?? r.created_at)} · {t("expectedEnd")} {when(r.expected_end_at)}</span></li>)}</ul>}
      <Link href="/staff/roads" className="text-sm font-semibold text-brand-700 underline">{t("openRoadControl")}</Link>
    </Card>
  </div></div>;
}
