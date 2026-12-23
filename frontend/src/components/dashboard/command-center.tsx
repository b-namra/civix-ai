"use client";

import { useCallback, useMemo, useState } from "react";
import { AlertCircle, Building2, Eye, Gauge, ListChecks, Map, PanelLeft, Search, ShieldCheck, TrafficCone } from "lucide-react";
import { useWorkspace } from "@/app/providers";
import { CityMap } from "@/components/map/city-map";
import { HeatExplanation } from "@/components/municipality/heat-explanation";
import { IncidentInspector } from "@/components/municipality/incident-inspector";
import { ReviewQueue } from "@/components/municipality/review-queue";
import { useCivixDataset } from "@/hooks/use-civix";
import { useT } from "@/lib/i18n";
import type { CivicHeatCell } from "@/types";

const rail = [{ id: "map", key: "railMap", icon: Map }, { id: "queue", key: "railQueue", icon: ListChecks }, { id: "roads", key: "railRoads", icon: TrafficCone }, { id: "facilities", key: "railFacilities", icon: Building2 }] as const;

export function CommandCenter({ mapOnly = false }: { mapOnly?: boolean }) {
  const { t } = useT();
  const { data, isLoading, isError } = useCivixDataset();
  const { selectedIncidentId, setSelectedIncidentId, publicPreview, setPublicPreview, setQueueOpen } = useWorkspace();
  const [selectedCell, setSelectedCell] = useState<CivicHeatCell>();
  const selectHeat = useCallback((cell: CivicHeatCell) => { setSelectedIncidentId(undefined); setSelectedCell(cell); }, [setSelectedIncidentId]);
  const selectIncident = useCallback((id: string) => { setSelectedCell(undefined); setSelectedIncidentId(id); }, [setSelectedIncidentId]);
  const selected = data?.incidents.find((item) => item.id === selectedIncidentId);
  const metrics = useMemo(() => data ? {
    critical: data.incidents.filter((item) => item.severity === "critical").length,
    pending: data.incidents.filter((item) => item.verificationState !== "VERIFIED").length,
    roads: data.incidents.filter((item) => item.roadImpact?.state === "CLOSED" || item.roadImpact?.state === "DISRUPTED").length,
    overdue: data.incidents.filter((item) => (item.priorityScore ?? 0) > .75 && !["RESOLVED", "CLOSED"].includes(item.status)).length,
  } : undefined, [data]);
  if (isLoading) return <div className="municipal-loading"><Gauge /><strong>Preparing the live municipal map…</strong></div>;
  if (isError || !data || !metrics) return <div className="municipal-loading"><AlertCircle /><strong>Operational data unavailable</strong><span>Check the Civix API connection or use the validated demo scenario.</span></div>;
  if (mapOnly) return <div className="h-full p-3"><CityMap incidents={data.incidents} facilities={data.facilities} heatCells={data.heatCells} className="h-full rounded-2xl" onHeatSelect={selectHeat} />{selected && <IncidentInspector incident={selected} />}</div>;
  // A live database can have no incidents yet: there is then no top priority to show.
  const condition = metrics.critical > 0 ? t("condCritical") : metrics.roads > 0 || metrics.overdue > 0 ? t("condElevated") : t("condNormal");
  const top = [...data.incidents].sort((a, b) => (b.priorityScore ?? -1) - (a.priorityScore ?? -1))[0];

  return <div className="command-center">
    <header className="municipal-statusbar">
      <button className="municipality-select"><span className="city-mark"><Building2 /></span><span><small>{t("municipalityWord")}</small><strong>Kathmandu Metropolitan City</strong></span><span aria-hidden>⌄</span></button>
      <div className="civic-condition"><span className="condition-dot" /><span><small>{t("civicCondition")}</small><strong>{condition}</strong></span></div>
      <StatusMetric label={t("sevCritical")} value={metrics.critical} tone="danger" />
      <StatusMetric label={t("pendingVerification")} value={metrics.pending} />
      <StatusMetric label={t("roadsDisrupted")} value={metrics.roads} />
      <StatusMetric label={t("beyondSla")} value={metrics.overdue} />
      <label className="municipal-search"><Search /><input placeholder={t("searchPlaceOrIncident")} aria-label="Search place or incident" /><kbd>⌘K</kbd></label>
      <div className="freshness"><i /><span><strong>{data.demo ? t("sampleData") : t("liveData")}</strong><small>Updated {new Date(data.fetchedAt).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Kathmandu" })}</small></span></div>
    </header>
    <div className="map-workspace">
      <nav className="map-rail" aria-label="Command center tools">
        {rail.map(({ id, key, icon: Icon }, index) => <button key={id} className={index === 0 ? "active" : ""} onClick={() => id === "queue" && setQueueOpen(true)}><Icon /><span>{t(key)}</span></button>)}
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
