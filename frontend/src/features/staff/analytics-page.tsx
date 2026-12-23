"use client";

import { useMemo } from "react";
import { BarChart3 } from "lucide-react";
import { Card, EmptyState, ErrorState, LoadingRows } from "@/components/ui/kit";
import { useCivixDataset } from "@/hooks/use-civix";
import { useT } from "@/lib/i18n";
import { categoryWord, severityWord, statusWord } from "@/lib/staff-labels";
import { analyse } from "./analytics-model";

function Kpi({ label, value, note }: { label: string; value: string; note?: string }) {
  return <Card className="!p-4"><p className="text-sm text-ink-muted">{label}</p><p className="mt-1 text-3xl font-bold tracking-tight">{value}</p>{note && <p className="text-xs text-ink-muted">{note}</p>}</Card>;
}

function Bars({ title, rows, name }: { title: string; rows: Array<[string, number]>; name: (key: string) => string }) {
  const max = Math.max(1, ...rows.map(([, n]) => n));
  return <Card className="flex flex-col gap-3"><h2 className="text-base font-bold">{title}</h2>
    <ul className="flex flex-col gap-2">{rows.map(([key, n]) => <li key={key} className="grid grid-cols-[minmax(0,9rem)_1fr_2.5rem] items-center gap-3 text-sm"><span className="truncate">{name(key)}</span><span className="h-3 rounded-full bg-canvas"><span className="block h-3 rounded-full bg-brand-500" style={{ width: `${(n / max) * 100}%` }} /></span><b className="text-right">{n}</b></li>)}</ul>
  </Card>;
}

/** Numbers from the incidents on record, for the supervisor. Nothing here is invented. */
export function AnalyticsPage() {
  const { t, lang } = useT();
  const { data, isLoading, isError, refetch } = useCivixDataset();
  const stats = useMemo(() => (data ? analyse(data.incidents, data.fetchedAt ? Date.parse(data.fetchedAt) : 0) : null), [data]);
  const fix = stats?.medianResolveHours;
  const fixText = fix == null ? t("notEnoughData") : fix < 1 ? t("underOneHour") : fix >= 48 ? t("daysShort", { n: Math.round(fix / 24) }) : t("hoursShort", { n: Math.round(fix) });
  const maxDay = Math.max(1, ...(stats?.perDay.map((d) => d.count) ?? [1]));
  return <div className="h-full overflow-y-auto bg-canvas p-4 text-ink md:p-6"><div className="mx-auto flex max-w-5xl flex-col gap-5">
    <div><h1 className="flex items-center gap-2 text-xl font-bold"><BarChart3 size={20} className="text-brand-600" />{t("analyticsTitle")}</h1><p className="mt-1 text-sm text-ink-muted">{t("analyticsHelp")}</p>{data?.demo && <p className="mt-1 text-sm font-semibold text-status-caution">{t("sampleDataNote")}</p>}</div>
    {isLoading && <LoadingRows rows={4} label={t("loadingDots")} />}
    {isError && <ErrorState title={t("incidentsLoadFailed")} onRetry={() => void refetch()}>{t("checkApiConnection")}</ErrorState>}
    {stats && stats.total === 0 && <Card><EmptyState icon={<BarChart3 />} title={t("noDataYet")} /></Card>}
    {stats && stats.total > 0 && <>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <Kpi label={t("kpiOpen")} value={String(stats.open)} />
        <Kpi label={t("kpiNewWeek")} value={String(stats.newInWeek)} />
        <Kpi label={t("kpiResolvedWeek")} value={String(stats.resolvedInWeek)} />
        <Kpi label={t("kpiUnassigned")} value={String(stats.openUnassigned)} />
        <Kpi label={t("kpiMedianFix")} value={fixText} />
      </div>
      <Card className="flex flex-col gap-3"><h2 className="text-base font-bold">{t("perDayTitle")}</h2>
        <div role="img" aria-label={t("perDayTitle")} className="flex h-36 items-end gap-1.5">{stats.perDay.map((d) => <div key={d.day} className="flex h-full flex-1 flex-col justify-end gap-1" title={`${d.day}: ${d.count}`}><span className="text-center text-xs text-ink-muted">{d.count || ""}</span><span className="block min-h-0.5 rounded-t bg-brand-500" style={{ height: `${(d.count / maxDay) * 100}%` }} /></div>)}</div>
        <div className="flex justify-between text-xs text-ink-muted"><span>{stats.perDay[0].day.slice(5)}</span><span>{stats.perDay.at(-1)?.day.slice(5)}</span></div>
      </Card>
      <div className="grid gap-4 lg:grid-cols-3">
        <Bars title={t("byStatusTitle")} rows={stats.byStatus} name={(k) => statusWord(lang, k)} />
        <Bars title={t("byCategoryTitle")} rows={stats.byCategory} name={(k) => categoryWord(lang, k)} />
        <Bars title={t("bySeverityTitle")} rows={stats.bySeverity} name={(k) => severityWord(lang, k)} />
      </div>
    </>}
  </div></div>;
}
