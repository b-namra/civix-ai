"use client";

import { PlaceText } from "@/components/ui/place-text";
import { useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, GitMerge, List, Map as MapIcon, Search, Users } from "lucide-react";
import { useWorkspace } from "@/app/providers";
import { CityMap } from "@/components/map/city-map";
import { IncidentInspector } from "@/components/municipality/incident-inspector";
import { Button, Chip, EmptyState, ErrorState, LoadingRows } from "@/components/ui/kit";
import { useCivixDataset } from "@/hooks/use-civix";
import { useT } from "@/lib/i18n";
import { categoryWord, severityWord, statusWord } from "@/lib/staff-labels";
import { ApiError } from "@/lib/api/http";
import { officialToken } from "@/lib/api/road-updates";
import type { Incident, Severity } from "@/types";
import { DuplicatesPanel } from "./duplicates-panel";
import { TriageBadge } from "./triage-panel";
import { getTriageQueue, type Triage } from "@/lib/api/triage";
import { isDemoData } from "@/lib/api/client";
import { applyFilter, groupCounts, NO_FILTER, STATUS_GROUPS, type QueueFilter } from "./queue-filters";
import { StaffGate } from "./staff-gate";

const BAND_TO_SEVERITY: Record<string, Severity> = { high: "high", medium: "moderate", low: "low" };
const SEVERITIES: Array<Severity | "ALL"> = ["ALL", "critical", "high", "moderate", "low"];
const SEVERITY_DOT: Record<Severity, string> = { critical: "bg-status-closed", high: "bg-status-blocked", moderate: "bg-status-caution", low: "bg-status-flood", informational: "bg-ink-muted" };
const clock = (iso: string) => new Date(iso).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "Asia/Kathmandu" });

function Row({ incident, selected, onSelect, triage }: { incident: Incident; selected: boolean; onSelect: () => void; triage?: Triage }) {
  const { t, lang } = useT();
  const team = incident.assignment?.team ?? incident.assignedAuthority;
  return <li><button type="button" onClick={onSelect} aria-pressed={selected} data-incident-id={incident.id}
    className={`flex w-full items-start gap-3 rounded-2xl p-3 text-left ring-1 transition-colors ${selected ? "bg-brand-50 ring-brand-500" : "bg-white ring-line hover:bg-slate-50"}`}>
    <span className={`mt-1.5 h-3 w-3 shrink-0 rounded-full ${SEVERITY_DOT[incident.severity]}`} title={severityWord(lang, incident.severity)} aria-label={`${t("metricPriority")}: ${severityWord(lang, incident.severity)}`} />
    <span className="min-w-0 flex-1">
      <span className="flex flex-wrap items-center gap-x-2 text-sm font-bold text-ink"><span className="text-xs font-semibold text-ink-muted">{severityWord(lang, incident.severity)}</span>{categoryWord(lang, incident.category)}<span className="rounded-full bg-canvas px-2 py-0.5 text-xs font-semibold text-ink-muted">{statusWord(lang, incident.status)}</span></span>
      <span className="mt-0.5 block truncate text-xs text-ink-muted"><PlaceText lat={incident.location.latitude} lon={incident.location.longitude} line coordinates={false} /></span>
      <span className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-xs text-ink-muted">
        <span className={`flex items-center gap-1 ${team ? "font-semibold text-brand-700" : ""}`}><Users size={12} className="deco" aria-hidden />{team ?? t("unassigned")}</span>
        <TriageBadge triage={triage} lang={lang} />
        <span>{incident.observationCount} {incident.observationCount === 1 ? t("reportOneWord") : t("reportManyWord")}</span>
        <span>{incident.confidence == null ? t("notScored") : t("confidentPct", { n: Math.round(incident.confidence * 100) })}</span>
      </span>
    </span>
    <time className="shrink-0 text-xs text-ink-muted" dateTime={incident.updatedAt}>{clock(incident.updatedAt)}</time>
  </button></li>;
}

function Body() {
  const { t, lang } = useT();
  const { data, isLoading, error, refetch } = useCivixDataset();
  const { selectedIncidentId, setSelectedIncidentId } = useWorkspace();
  const queries = useQueryClient();
  const [tab, setTab] = useState<"incidents" | "duplicates">("incidents");
  const [view, setView] = useState<"list" | "map">("list");
  const [filter, setFilter] = useState<QueueFilter>(NO_FILTER);
  // Order and severity like the server's staff queue: staff value first, then the rules' suggestion.
  const triageQueue = useQuery({ queryKey: ["triage-queue"], queryFn: getTriageQueue, enabled: !isDemoData, retry: false, staleTime: 15_000, refetchInterval: 60_000 });
  const incidents = useMemo(() => (data?.incidents ?? []).map((i) => {
    const band = triageQueue.data?.get(i.id)?.triage.severity;
    // Without a staff severity, show the rules' band so the dot, the word and the filter agree with the badge.
    return i.severityScore == null && band?.value != null && band.band ? { ...i, severity: BAND_TO_SEVERITY[band.band] ?? i.severity } : i;
  }), [data, triageQueue.data]);
  const shown = useMemo(() => {
    const list = applyFilter(incidents, filter);
    const ranks = triageQueue.data;
    if (!ranks) return list;
    return [...list].sort((a, b) => (ranks.get(a.id)?.rank ?? 1e9) - (ranks.get(b.id)?.rank ?? 1e9));
  }, [incidents, filter, triageQueue.data]);
  const counts = useMemo(() => groupCounts(incidents), [incidents]);
  const categories = useMemo(() => [...new Set(incidents.map((i) => i.category))].sort(), [incidents]);
  const selected = incidents.find((i) => i.id === selectedIncidentId);
  const reports = useMemo(() => (selected ? (data?.observations ?? []).filter((o) => o.linkedIncident === selected.id) : []), [data, selected]);
  const set = (patch: Partial<QueueFilter>) => setFilter((f) => ({ ...f, ...patch }));
  const filtered = filter.status !== "ALL" || filter.severity !== "ALL" || filter.category !== "ALL" || filter.text !== "";

  const forbidden = error instanceof ApiError && (error.status === 401 || error.status === 403);
  return <div className="flex h-full flex-col bg-canvas text-ink">
    <div className="flex flex-wrap items-center gap-3 border-b border-line bg-white px-4 py-3 md:px-6">
      <div className="mr-auto"><h1 className="flex items-center gap-2 text-xl font-bold"><AlertTriangle size={20} className="deco text-brand-600" aria-hidden />{t("incidentsTitle")}</h1>
        <p className="text-xs text-ink-muted">{tab === "duplicates" ? t("duplicatesHint") : isLoading ? t("loadingDots") : t("shownOf", { n: shown.length, m: incidents.length })}</p></div>
      <div role="tablist" aria-label="Incident views" className="flex gap-1 rounded-full bg-canvas p-1">
        {([["incidents", t("tabQueue"), null], ["duplicates", t("tabDuplicates"), GitMerge]] as const).map(([id, text, Icon]) => <button key={id} role="tab" aria-selected={tab === id} onClick={() => setTab(id)}
          className={`flex h-9 items-center gap-1.5 rounded-full px-3 text-sm font-semibold ${tab === id ? "bg-white text-brand-700 shadow-sm" : "text-ink-muted"}`}>{Icon && <Icon size={15} className="deco" aria-hidden />}{text}</button>)}
      </div>
      {tab === "incidents" && <div role="group" aria-label="View" className="flex gap-1 rounded-full bg-canvas p-1">
        {([["list", t("viewList"), List], ["map", t("map"), MapIcon]] as const).map(([id, text, Icon]) => <button key={id} aria-pressed={view === id} onClick={() => setView(id)}
          className={`flex h-9 items-center gap-1.5 rounded-full px-3 text-sm font-semibold ${view === id ? "bg-white text-brand-700 shadow-sm" : "text-ink-muted"}`}><Icon size={15} className="deco" aria-hidden />{text}</button>)}
      </div>}
    </div>

    {tab === "duplicates" ? <div className="min-h-0 flex-1 overflow-y-auto"><div className="mx-auto max-w-3xl p-4 md:p-6"><DuplicatesPanel /></div></div> : <>
      <div className="flex flex-wrap items-center gap-2 border-b border-line bg-white px-4 py-2 md:px-6">
        <label className="relative w-full sm:w-64"><Search size={15} className="absolute left-3 top-3 text-ink-muted" aria-hidden />
          <input aria-label="Search incidents" className="h-10 w-full rounded-full border border-line bg-white pl-9 pr-3 text-sm" placeholder={t("searchIncidents")} value={filter.text} onChange={(e) => set({ text: e.target.value })} /></label>
        <div role="group" aria-label="Status" className="flex gap-1 overflow-x-auto p-0.5">{STATUS_GROUPS.map((g) => <Chip key={g.id} active={filter.status === g.id} onClick={() => set({ status: g.id })}>{t(g.label)}<span className="opacity-70">{counts[g.id]}</span></Chip>)}</div>
        <div role="group" aria-label="Severity" className="flex gap-1 overflow-x-auto p-0.5">{SEVERITIES.map((s) => <Chip key={s} active={filter.severity === s} onClick={() => set({ severity: s })}>{s === "ALL" ? t("anySeverity") : severityWord(lang, s)}</Chip>)}</div>
        <select aria-label="Category" className="h-9 rounded-full border border-line bg-white px-3 text-sm font-semibold" value={filter.category} onChange={(e) => set({ category: e.target.value })}>
          <option value="ALL">{t("allCategoriesOpt")}</option>{categories.map((c) => <option key={c} value={c}>{categoryWord(lang, c)}</option>)}</select>
        {filtered && <Button variant="ghost" className="h-9 !px-3 text-xs" onClick={() => setFilter(NO_FILTER)}>{t("clearFilters")}</Button>}
      </div>
      <div className="flex min-h-0 flex-1">
        <div className="min-w-0 flex-1 overflow-y-auto">
          {isLoading && <div className="p-4"><LoadingRows rows={6} label="Loading incidents" /></div>}
          {error && <ErrorState title={forbidden ? "This account can't open staff data" : t("incidentsLoadFailed")} onRetry={forbidden ? undefined : () => void refetch()}>
            {forbidden ? "Sign out and sign in with a municipal staff account." : t("checkApiConnection")}
            {forbidden && <span className="mt-3 block"><Button variant="secondary" onClick={() => { officialToken.clear(); void queries.invalidateQueries(); window.dispatchEvent(new Event("civix-auth")); }}>Sign out</Button></span>}</ErrorState>}
          {!isLoading && !error && view === "list" && (shown.length === 0
            ? <EmptyState icon={<AlertTriangle className="deco" />} title={incidents.length === 0 ? t("noIncidentsYet") : t("noIncidentsMatch")}>{incidents.length === 0 ? t("noIncidentsHelp") : t("tryOtherFilter")}</EmptyState>
            : <ul className="mx-auto flex max-w-4xl flex-col gap-2 p-4 md:p-6">{shown.map((i) => <Row key={i.id} incident={i} triage={triageQueue.data?.get(i.id)?.triage} selected={i.id === selectedIncidentId} onSelect={() => setSelectedIncidentId(i.id === selectedIncidentId ? undefined : i.id)} />)}</ul>)}
          {!isLoading && !error && view === "map" && data && <div className="h-full min-h-[420px] p-3"><CityMap incidents={shown} facilities={data.facilities} heatCells={[]} className="h-full rounded-2xl" onHeatSelect={() => undefined} /></div>}
        </div>
        {selected && <IncidentInspector key={selected.id} incident={selected} reports={reports} />}
      </div>
    </>}
  </div>;
}

/** The staff incident queue: filters, list or map, and the inspector for the one you pick. */
export function IncidentQueue() { return <StaffGate><Body /></StaffGate>; }
