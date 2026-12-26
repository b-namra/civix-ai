"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, ClipboardList, Plus, Radio } from "lucide-react";
import { CitizenBar } from "@/components/shell/citizen-bar";
import { Button, Card, EmptyState, ErrorState, LoadingRows } from "@/components/ui/kit";
import { SignInPanel } from "@/features/account/sign-in-panel";
import { useAlertsFeed } from "@/hooks/use-alerts";
import { isDemoData } from "@/lib/api/client";
import { listMyReports, STAGE_WORDS, stageOf, type MyReport } from "@/lib/api/my-reports";
import { REPORT_CATEGORIES } from "@/lib/api/report";
import { useT } from "@/lib/i18n";
import { useWhere } from "@/hooks/use-where";
import { destinationText } from "@/lib/where";

const STAGE_TONE: Record<string, string> = { received: "bg-slate-100 text-ink-muted", reviewing: "bg-sky-50 text-sky-800", assigned: "bg-sky-50 text-sky-800", fixing: "bg-amber-50 text-amber-800", fixed: "bg-emerald-50 text-emerald-800", closed: "bg-slate-100 text-ink-muted" };
const ROAD_WORD: Record<string, string> = { closed: "Closed", likely_blocked: "Likely blocked", caution: "Caution", ok: "Open" };

function Row({ report, lang }: { report: MyReport; lang: "en" | "ne" }) {
  const { t } = useT();
  const stage = stageOf(report.incident?.status);
  const category = REPORT_CATEGORIES.find((c) => c.api === report.category);
  const label = category ? category[lang] : report.category.replaceAll("_", " ").toLowerCase().replace(/^./, (c) => c.toUpperCase());
  const when = new Date(report.received_at ?? report.observed_at ?? 0).toLocaleString(lang === "ne" ? "ne-NP" : "en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "Asia/Kathmandu" });
  const after = report.incident?.resolution?.after_photo_url;
  const went = destinationText(useWhere(report.latitude, report.longitude).data, lang, "after");
  return <li><Card className="flex flex-col gap-2 !p-4" >
    <div className="flex flex-wrap items-center gap-2"><b className="text-base">{label}</b><span data-stage={stage} className={`rounded-full px-2.5 py-1 text-xs font-bold ${STAGE_TONE[stage]}`}>{STAGE_WORDS[stage][lang]}</span><time className="ml-auto text-xs text-ink-muted">{when}</time></div>
    {report.description && <p className="text-sm text-ink">{report.description}</p>}
    {went && <p className="text-xs font-semibold text-ink-muted" data-testid="my-report-sent-to">{went}</p>}
    {report.road_status && report.road_status.label !== "ok" && <p className="text-xs text-ink-muted">{t("roadNow")}: <b>{ROAD_WORD[report.road_status.label] ?? report.road_status.label}</b></p>}
    {stage === "fixed" && <p className="flex items-center gap-1.5 text-sm font-semibold text-emerald-800"><CheckCircle2 size={16} aria-hidden />{report.incident?.resolution?.note ?? STAGE_WORDS.fixed[lang]}</p>}
    {after && <a className="text-sm font-semibold text-brand-700 underline" href={after} target="_blank" rel="noopener noreferrer">{t("afterPhoto")}</a>}
  </Card></li>;
}

export function MyReportsPage() {
  const { t, lang } = useT();
  const feed = useAlertsFeed();
  const reports = useQuery({ queryKey: ["my-reports", feed.account?.username], queryFn: listMyReports, enabled: feed.signedIn === true, refetchInterval: 15_000, retry: false });
  const shell = (children: React.ReactNode) => <div className="flex h-dvh flex-col bg-canvas text-ink"><CitizenBar /><div className="min-h-0 flex-1 overflow-y-auto"><div className="mx-auto flex max-w-2xl flex-col gap-4 p-4 md:p-6">{children}</div></div></div>;
  if (isDemoData) return shell(<EmptyState icon={<ClipboardList />} title={t("myReports")}>This copy of the app is showing sample data, which has no reports.</EmptyState>);
  return shell(<>
    <header className="flex flex-wrap items-center gap-3">
      <h1 className="flex items-center gap-2 text-2xl font-bold"><ClipboardList className="text-brand-600" />{t("myReports")}</h1>
      {feed.signedIn && <span className="flex items-center gap-1 text-xs font-semibold text-ink-muted" role="status"><Radio size={14} className={feed.live === "live" ? "text-status-open" : "text-status-caution"} />{feed.live === "live" ? t("live") : t("reconnecting")}</span>}
      <Link href="/route?report=1" className="ml-auto"><Button className="h-10"><Plus size={16} aria-hidden />{t("reportOne")}</Button></Link>
    </header>
    {feed.signedIn === null && <LoadingRows rows={3} label="Checking your sign-in" />}
    {feed.signedIn === false && <SignInPanel onDone={feed.signedInNow} title={t("signInForReports")} reason="Your reports are tied to your account. A new account here is always a citizen account." />}
    {feed.signedIn && <>
      {reports.isError && <ErrorState title={t("reportsLoadFailed")} onRetry={() => void reports.refetch()} />}
      {reports.isPending && !reports.isError && <LoadingRows rows={3} label="Loading your reports" />}
      {reports.data?.length === 0 && <Card><EmptyState icon={<ClipboardList />} title={t("noReportsYet")} /></Card>}
      <ul aria-label={t("myReports")} className="flex flex-col gap-3">{reports.data?.map((r) => <Row key={r.observation_id} report={r} lang={lang} />)}</ul>
    </>}
  </>);
}
