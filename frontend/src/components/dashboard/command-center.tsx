"use client";

import { useCallback, useMemo, useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { AlertCircle, Building2, Eye, Gauge, ListChecks, Map, PanelLeft, ShieldCheck, TrafficCone } from "lucide-react";
import { useWorkspace } from "@/app/providers";
import { CityMap } from "@/components/map/city-map";
import { HeatExplanation } from "@/components/municipality/heat-explanation";
import { IncidentInspector } from "@/components/municipality/incident-inspector";
import { ReviewQueue } from "@/components/municipality/review-queue";
import { useCivixDataset } from "@/hooks/use-civix";
import { whoAmI } from "@/lib/api/alerts";
import { isDemoData } from "@/lib/api/client";
import { getStaffDashboard } from "@/lib/api/official";
import { listMunicipalities } from "@/lib/api/municipalities";
import { IncidentSearch } from "./incident-search";
import { useT } from "@/lib/i18n";
import type { CivicHeatCell } from "@/types";

const rail = [{ id: "map", key: "railMap", icon: Map }, { id: "queue", key: "railQueue", icon: ListChecks }, { id: "roads", key: "railRoads", icon: TrafficCone }, { id: "facilities", key: "railFacilities", icon: Building2 }] as const;

export function CommandCenter({ mapOnly = false }: { mapOnly?: boolean }) {
  const { t, lang } = useT();
  const { data, isLoading, isError } = useCivixDataset();
  const { selectedIncidentId, setSelectedIncidentId, publicPreview, setPublicPreview, queueOpen, setQueueOpen, layers, toggleLayer } = useWorkspace();
  const me = useQuery({ queryKey: ["staff-me"], queryFn: whoAmI, enabled: !isDemoData, retry: false, staleTime: 60_000 });
  // Overdue by the municipality's own service targets, counted by the server.
  const municipalities = useQuery({ queryKey: ["municipalities"], queryFn: ({ signal }) => listMunicipalities(signal), enabled: !isDemoData && lang === "ne", retry: false, staleTime: 60 * 60_000 });
  const dashboard = useQuery({ queryKey: ["staff-dashboard"], queryFn: getStaffDashboard, enabled: !isDemoData, retry: false, staleTime: 30_000, refetchInterval: 60_000 });
  const [selectedCell, setSelectedCell] = useState<CivicHeatCell>();
  const selectHeat = useCallback((cell: CivicHeatCell) => { setSelectedIncidentId(undefined); setSelectedCell(cell); }, [setSelectedIncidentId]);
  const selectIncident = useCallback((id: string) => { setSelectedCell(undefined); setSelectedIncidentId(id); }, [setSelectedIncidentId]);
  const selected = data?.incidents.find((item) => item.id === selectedIncidentId);
  const metrics = useMemo(() => data ? {
    critical: data.incidents.filter((item) => item.severity === "critical").length,
    pending: data.incidents.filter((item) => item.verificationState !== "VERIFIED").length,
    roads: data.incidents.filter((item) => item.roadImpact?.state === "CLOSED" || item.roadImpact?.state === "DISRUPTED").length,
    highPriority: data.incidents.filter((item) => (item.priorityScore ?? 0) > .75 && !["RESOLVED", "CLOSED"].includes(item.status)).length,
  } : undefined, [data]);
  if (isLoading) return <div className="municipal-loading"><Gauge /><strong>Preparing the live municipal map…</strong></div>;
  if (isError || !data || !metrics) return <div className="municipal-loading"><AlertCircle /><strong>Operational data unavailable</strong><span>Check the Civix API connection or use the validated demo scenario.</span></div>;
  if (mapOnly) return <div className="h-full p-3"><CityMap incidents={data.incidents} facilities={data.facilities} heatCells={data.heatCells} className="h-full rounded-2xl" onHeatSelect={selectHeat} />{selected && <IncidentInspector incident={selected} />}</div>;
  // A live database can have no incidents yet: there is then no top priority to show.
  const overdue = dashboard.data?.overdue;
  const condition = metrics.critical > 0 ? t("condCritical") : metrics.roads > 0 || (overdue ?? metrics.highPriority) > 0 ? t("condElevated") : t("condNormal");
  // The account's own municipality; an account without one (system admin) sees all of them. The server
  // has no per-municipality filter for the incident list yet, so this is shown as text, not a menu.
  const municipality = isDemoData ? "Kathmandu Metropolitan City" : me.data ? (me.data.municipality_name && lang === "ne" ? municipalities.data?.find((m) => m.name === me.data?.municipality_name)?.name_ne : undefined) ?? me.data.municipality_name ?? (me.data.role === "SYSTEM_ADMIN" ? t("allMunicipalities") : "—") : "…";
  const top = [...data.incidents].sort((a, b) => (b.priorityScore ?? -1) - (a.priorityScore ?? -1))[0];

  return <div className="command-center">
    <header className="municipal-statusbar">
      <div className="municipality-select" data-testid="command-municipality"><span className="city-mark"><Building2 /></span><span><small>{t("municipalityWord")}</small><strong>{municipality}</strong></span></div>
      <div className="civic-condition"><span className="condition-dot" /><span><small>{t("civicCondition")}</small><strong>{condition}</strong></span></div>
      <StatusMetric label={t("sevCritical")} value={metrics.critical} tone="danger" />
      <StatusMetric label={t("pendingVerification")} value={metrics.pending} />
      <StatusMetric label={t("roadsDisrupted")} value={metrics.roads} />
      {overdue != null ? <StatusMetric label={t("beyondSla")} value={overdue} /> : <StatusMetric label={t("highPriority")} value={metrics.highPriority} />}
      <IncidentSearch incidents={data.incidents} onOpen={selectIncident} />
      <div className="freshness"><i /><span><strong>{data.demo ? t("sampleData") : t("liveData")}</strong><small>Updated {new Date(data.fetchedAt).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Kathmandu" })}</small></span></div>
    </header>
    <div className="map-workspace">
      <nav className="map-rail" aria-label="Command center tools">
        {rail.map(({ id, key, icon: Icon }) => {
          const on = id === "map" ? !queueOpen : id === "queue" ? queueOpen : id === "facilities" ? layers.infrastructure : false;
          const act = () => {
            if (id === "map") { setQueueOpen(false); setSelectedCell(undefined); }
            else if (id === "queue") setQueueOpen(true);
            else toggleLayer("infrastructure");
          };
          if (id === "roads") return <Link key={id} href="/staff/roads" data-rail={id} className="map-rail-link"><Icon /><span>{t(key)}</span></Link>;
          return <button key={id} className={on ? "active" : ""} aria-pressed={id === "facilities" || id === "map" || id === "queue" ? on : undefined} data-rail={id} onClick={act}><Icon /><span>{t(key)}</span></button>;
        })}
        <div className="rail-spacer" />
        <button className={publicPreview ? "public-active" : ""} onClick={() => setPublicPreview(!publicPreview)}><Eye /><span>{publicPreview ? t("railExitPublic") : t("railPublic")}</span></button>
      </nav>
      <main className="map-stage">
        <CityMap incidents={data.incidents} facilities={data.facilities} heatCells={data.heatCells} className="h-full" onHeatSelect={selectHeat} />
        <div className="map-summary" aria-label="City overview"><div><span>{t("summaryCondition")}</span><strong>{condition}</strong><small>{t("summaryFrom")}</small></div><button onClick={() => setQueueOpen(true)}><span>{t("summaryAwaiting")}</span><strong>{metrics.pending}</strong><small>{t("summaryOpenQueue")}</small></button>{top && <button onClick={() => selectIncident(top.id)}><span>{t("summaryTop")}</span><strong>{top.title}</strong><small>{top.locationName}</small></button>}</div>
      </main>
      {selected && <IncidentInspector incident={selected} />}
      {selectedCell && <HeatExplanation cell={selectedCell} incidents={data.incidents} onClose={() => setSelectedCell(undefined)} onIncident={selectIncident} />}
    </div>
    <ReviewQueue incidents={data.incidents} />
    <button className="mobile-queue-button" onClick={() => setQueueOpen(true)}><PanelLeft />Review queue</button>
    {data.demo && <div className="demo-label"><ShieldCheck />Validated demo scenario · operational actions call policy-gated APIs when live</div>}
  </div>;
}

function StatusMetric({ label, value, tone }: { label: string; value: number; tone?: string }) { return <div className={`status-metric ${tone ?? ""}`}><strong>{value}</strong><span>{label}</span></div>; }
