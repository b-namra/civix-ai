"use client";

import { useState } from "react";
import { Bell, BellRing, LocateFixed, MapPin, Radio, Search, Trash2 } from "lucide-react";
import { CitizenBar } from "@/components/shell/citizen-bar";
import { Button, Card, EmptyState, ErrorState, LoadingRows } from "@/components/ui/kit";
import { inputClass, problemText, SignInPanel } from "@/features/account/sign-in-panel";
import { useT } from "@/lib/i18n";
import { useAlertsFeed } from "@/hooks/use-alerts";
import { usePlaceSearch } from "@/features/ride/use-place-search";
import { followArea, markAlertRead, markAllAlertsRead, signOut, unfollowArea } from "@/lib/api/alerts";
import { isDemoData } from "@/lib/api/client";
import type { Place } from "@/types/places";
import type { UserAlert } from "@/types/alerts";
import { splitAlerts } from "@/lib/alerts-state";

const RADII = [500, 1000, 2000, 3000];
const SOURCE: Record<string, string> = { OFFICIAL: "Official", CITIZEN_REPORTS: "Reported by citizens, not an official closure", RAIN_HEURISTIC: "Rain amount, not a flood forecast" };
const input = inputClass;

function FollowPanel({ onChanged, count }: { onChanged: () => void; count: number }) {
  const { t } = useT();
  const [query, setQuery] = useState("");
  const [picked, setPicked] = useState<Place | null>(null);
  const [here, setHere] = useState<{ lat: number; lon: number } | null>(null);
  const [radius, setRadius] = useState(1000);
  const [problem, setProblem] = useState<string>();
  const [busy, setBusy] = useState(false);
  const found = usePlaceSearch(picked ? "" : query);
  const useMyLocation = () => {
    setProblem(undefined);
    navigator.geolocation.getCurrentPosition(
      (p) => { setHere({ lat: p.coords.latitude, lon: p.coords.longitude }); setPicked(null); },
      () => setProblem("Your position could not be read. Allow location, or search for a place instead."),
      { enableHighAccuracy: true, timeout: 15_000 },
    );
  };
  const target = picked ? { lat: picked.lat, lon: picked.lon, name: picked.name } : here ? { ...here, name: "Near me" } : null;
  const follow = async () => {
    if (!target) return;
    setBusy(true); setProblem(undefined);
    try {
      await followArea({ name: `${target.name} (${radius / 1000} km)`.slice(0, 80), latitude: target.lat, longitude: target.lon, radius_m: radius });
      setPicked(null); setHere(null); setQuery(""); onChanged();
    } catch (error) { setProblem(problemText(error)); } finally { setBusy(false); }
  };
  return <Card className="flex flex-col gap-3">
    <section aria-label="Follow an area" className="flex flex-col gap-3">
      <h2 className="flex items-center gap-2 text-lg font-bold"><MapPin size={18} className="text-brand-600" />{t("followArea")}</h2>
      <p className="text-sm text-ink-muted">{t("followHelp")}</p>
      <div className="flex gap-2">
        <label className="relative min-w-0 flex-1"><Search size={16} className="absolute left-3 top-3.5 text-ink-muted" />
          <input className={`${input} pl-9`} aria-label="Search for a place" placeholder={t("searchForPlace")} value={picked ? picked.name : query} onChange={(e) => { setPicked(null); setHere(null); setQuery(e.target.value); }} /></label>
        <Button variant="secondary" onClick={useMyLocation} aria-label="Use my location"><LocateFixed size={18} /></Button>
      </div>
      {!picked && !here && found.data && found.data.length > 0 && <ul aria-label="Search results" className="flex flex-col divide-y divide-line rounded-xl ring-1 ring-line">
        {found.data.map((p) => <li key={p.id}><button className="flex min-h-11 w-full flex-col px-3 py-2 text-left text-sm hover:bg-slate-50" onClick={() => setPicked(p)}><b>{p.name}</b><span className="text-xs text-ink-muted">{p.label}</span></button></li>)}
      </ul>}
      {here && <p className="text-sm text-ink">Using your position ({here.lat.toFixed(4)}, {here.lon.toFixed(4)}).</p>}
      <label className="text-sm font-semibold">{t("radius")}<select className={`${input} mt-1`} value={radius} onChange={(e) => setRadius(Number(e.target.value))}>{RADII.map((r) => <option key={r} value={r}>{r / 1000} km</option>)}</select></label>
      {problem && <p role="alert" className="text-sm font-semibold text-status-closed">{problem}</p>}
      <Button busy={busy} disabled={!target || count >= 20} onClick={follow}>{t("followArea")}</Button>
    </section>
  </Card>;
}

const HISTORY = { en: "Ended alerts", ne: "समाप्त सूचनाहरू" } as const;
const ENDED_WORD = { en: "Ended", ne: "समाप्त" } as const;

function AlertCard({ alert, lang, onRead }: { alert: UserAlert; lang: "en" | "ne"; onRead: () => void }) {
  const { t } = useT();
  const over = !!alert.area_alert && !alert.area_alert.in_force;
  const unread = !alert.read_at && !over;
  const tone = over ? "bg-slate-400" : alert.status === "CLOSED" ? "bg-status-closed" : alert.status === "LIKELY_BLOCKED" ? "bg-status-blocked" : "bg-status-flood";
  return <li><button onClick={onRead} aria-label={`${unread ? "Unread: " : ""}${alert.title[lang]}`} className={`flex w-full gap-3 rounded-card p-4 text-left ring-1 ${unread ? "bg-brand-50 ring-brand-100" : "bg-white ring-line"}`}>
    <span className={`mt-1 h-3 w-3 shrink-0 rounded-full ${tone}`} aria-hidden />
    <span className="min-w-0 flex-1">
      <span className="flex flex-wrap items-center gap-2 text-xs text-ink-muted">{unread && <b className="rounded-full bg-brand-600 px-2 py-0.5 text-white">{t("newBadge")}</b>}{over && <b data-testid="alert-ended" className="rounded-full bg-slate-200 px-2 py-0.5 text-slate-700">{alert.area_alert?.label?.[lang] ?? ENDED_WORD[lang]}</b>}{SOURCE[alert.source] ?? alert.source}<time className="ml-auto" dateTime={alert.created_at}>{new Date(alert.created_at).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kathmandu" })}</time></span>
      <span className="mt-1 block text-base font-bold text-ink">{alert.title[lang]}</span>
      <span className="block text-sm text-ink-muted">{alert.body[lang]}</span>
    </span>
  </button></li>;
}

export function AlertsPage() {
  const feed = useAlertsFeed();
  const { lang, t } = useT();
  const [problem, setProblem] = useState<string>();
  const split = splitAlerts(feed.alerts?.alerts ?? []);
  const activeUnread = split.active.filter((a) => !a.read_at).length;
  const act = async (action: () => Promise<unknown>) => { setProblem(undefined); try { await action(); await feed.refresh(); } catch (error) { setProblem(problemText(error)); } };

  const shell = (children: React.ReactNode) => <div className="flex h-dvh flex-col bg-canvas text-ink"><CitizenBar /><div className="min-h-0 flex-1 overflow-y-auto"><div className="mx-auto flex max-w-2xl flex-col gap-4 p-4 md:p-6">{children}</div></div></div>;

  if (isDemoData) return shell(<EmptyState icon={<Bell />} title={t("yourAlerts")}>Alerts need the live Civix API. This copy of the app is showing sample data.</EmptyState>);

  return shell(<>
    <header className="flex flex-wrap items-center gap-3">
      <h1 className="flex items-center gap-2 text-2xl font-bold"><Bell className="text-brand-600" />{t("yourAlerts")}</h1>
      {feed.signedIn && <span className="flex items-center gap-1 text-xs font-semibold text-ink-muted" role="status"><Radio size={14} className={feed.live === "live" ? "text-status-open" : "text-status-caution"} />{feed.live === "live" ? t("live") : t("reconnecting")}</span>}
    </header>

    {feed.signedIn === null && <LoadingRows rows={3} label="Checking your sign-in" />}
    {feed.signedIn === false && <SignInPanel onDone={feed.signedInNow} title="Sign in to get alerts" reason="Alerts are for people who are signed in. A new account here is always a citizen account." />}
    {feed.signedIn && <>
      <div className="flex items-center gap-3 text-sm"><span>{t("signedInAs")} <b>{feed.account?.display_name ?? feed.account?.username}</b></span><Button variant="secondary" className="ml-auto h-9" onClick={async () => { await signOut(); feed.signedOut(); }}>{t("signOut")}</Button></div>
      {problem && <p role="alert" className="text-sm font-semibold text-status-closed">{problem}</p>}
      <FollowPanel count={feed.areas?.length ?? 0} onChanged={() => void feed.refresh()} />
      <section aria-label="Followed areas" className="flex flex-col gap-2">
        <h2 className="text-lg font-bold">{t("areasYouFollow")}</h2>
        {feed.areas?.length === 0 && <Card><p className="text-sm text-ink-muted">{t("noAreas")}</p></Card>}
        {feed.areas?.map((a) => <Card key={a.id} className="flex items-center gap-3 !p-3"><MapPin size={18} className="shrink-0 text-brand-600" /><div className="min-w-0 flex-1"><b className="block truncate">{a.name}</b><span className="text-xs text-ink-muted">{a.kind === "AREA" ? `${(a.radius_m ?? 0) / 1000} km · ${a.stretches} road stretches` : "Planned trip"}</span></div>
          <Button variant="secondary" className="h-10 !px-3" aria-label={`Stop following ${a.name}`} onClick={() => act(() => unfollowArea(a.id))}><Trash2 size={16} /></Button></Card>)}
      </section>
      <section aria-label="Alerts" className="flex flex-col gap-2">
        <div className="flex items-center gap-2"><h2 className="flex items-center gap-2 text-lg font-bold"><BellRing size={18} className="text-brand-600" />{t("alerts")}{activeUnread > 0 ? ` (${activeUnread})` : ""}</h2>
          {activeUnread > 0 && <Button variant="ghost" className="ml-auto h-9" onClick={() => act(markAllAlertsRead)}>{t("markAllRead")}</Button>}</div>
        {feed.error && <ErrorState title="Your alerts could not be loaded" onRetry={() => void feed.refresh()}>Check your connection.</ErrorState>}
        {!feed.error && !feed.alerts && <LoadingRows rows={3} label="Loading alerts" />}
        {feed.alerts && split.active.length === 0 && <Card><EmptyState icon={<Bell />} title={t("allQuiet")}>{t("noAlerts")}</EmptyState></Card>}
        <ul className="flex flex-col gap-2" data-testid="alerts-active">{split.active.map((a) => <AlertCard key={a.id} alert={a} lang={lang} onRead={() => !a.read_at && void act(() => markAlertRead(a.id))} />)}</ul>
      </section>
      {split.ended.length > 0 && <section aria-label={HISTORY[lang]} className="flex flex-col gap-2">
        <h2 className="text-lg font-bold text-ink-muted">{HISTORY[lang]}</h2>
        <ul className="flex flex-col gap-2 opacity-80" data-testid="alerts-ended">{split.ended.map((a) => <AlertCard key={a.id} alert={a} lang={lang} onRead={() => !a.read_at && void act(() => markAlertRead(a.id))} />)}</ul>
      </section>}
    </>}
  </>);
}
