"use client";

import { useState } from "react";
import { Bell, BellRing, LocateFixed, MapPin, Radio, Search, Trash2 } from "lucide-react";
import { useAlertsFeed } from "@/hooks/use-alerts";
import { usePlaceSearch } from "@/features/ride/use-place-search";
import { followArea, markAlertRead, markAllAlertsRead, signIn, signOut, signUp, unfollowArea } from "@/lib/api/alerts";
import { isDemoData } from "@/lib/api/client";
import { ApiError } from "@/lib/api/http";
import type { Place } from "@/types/places";
import type { UserAlert } from "@/types/alerts";

const RADII = [500, 1000, 2000, 3000];
const SOURCE: Record<string, string> = { OFFICIAL: "Official", CITIZEN_REPORTS: "Reported by citizens, not an official closure", RAIN_HEURISTIC: "Rain amount, not a flood forecast" };
const card = "rounded-2xl border border-slate-200 bg-white p-4 shadow-sm";
const input = "h-11 w-full rounded-xl border border-slate-300 bg-white px-3 text-sm text-slate-900";
const button = "h-11 rounded-xl bg-blue-600 px-4 text-sm font-bold text-white disabled:opacity-40";
const ghost = "h-11 rounded-xl border border-slate-300 bg-white px-4 text-sm font-semibold text-slate-800 disabled:opacity-40";

function problemText(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === "LOGIN_FAILED") return "Wrong username or password.";
    if (error.code === "USERNAME_TAKEN") return "That username is taken.";
    if (error.code === "TOO_MANY_ATTEMPTS") return "Too many attempts. Try again in a few minutes.";
    if (error.code === "SIGN_IN_UNAVAILABLE") return "Signing in is unavailable for a moment. Try again shortly.";
    if (error.code === "NO_ROADS") return "There are no mapped roads there, so there is nothing to follow.";
    if (error.code === "TOO_MANY_SUBSCRIPTIONS") return "Stop following an area before adding another.";
    if (error.status === 422) return "Check the details. The password needs at least 10 characters.";
  }
  return "Something went wrong. Try again.";
}

function SignInPanel({ onDone }: { onDone: () => void }) {
  const [mode, setMode] = useState<"in" | "up">("in");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [municipality, setMunicipality] = useState(process.env.NEXT_PUBLIC_CIVIX_MUNICIPALITY ?? "");
  const [problem, setProblem] = useState<string>();
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    setBusy(true); setProblem(undefined);
    try {
      if (mode === "in") await signIn(username, password); else await signUp({ username, password, municipalityCode: municipality });
      onDone();
    } catch (error) { setProblem(problemText(error)); } finally { setBusy(false); }
  };
  return <section className={`${card} flex max-w-md flex-col gap-3`} aria-label={mode === "in" ? "Sign in" : "Create an account"}>
    <h2 className="text-lg font-bold">{mode === "in" ? "Sign in to get alerts" : "Create an account"}</h2>
    <p className="text-sm text-slate-600">Alerts are for people who are signed in. A new account here is always a citizen account.</p>
    <label className="text-sm font-semibold">Username<input className={input} value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" /></label>
    <label className="text-sm font-semibold">Password<input className={input} type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete={mode === "in" ? "current-password" : "new-password"} /></label>
    {mode === "up" && <label className="text-sm font-semibold">Municipality code<input className={input} value={municipality} onChange={(e) => setMunicipality(e.target.value)} /></label>}
    {problem && <p role="alert" className="text-sm font-semibold text-rose-700">{problem}</p>}
    <button className={button} disabled={busy || username.trim().length < 3 || !password} onClick={submit}>{mode === "in" ? "Sign in" : "Create account"}</button>
    <button className="text-sm font-semibold text-blue-700" onClick={() => { setMode(mode === "in" ? "up" : "in"); setProblem(undefined); }}>{mode === "in" ? "Create a new account" : "I already have an account"}</button>
  </section>;
}

function FollowPanel({ onChanged, count }: { onChanged: () => void; count: number }) {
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
  return <section className={`${card} flex flex-col gap-3`} aria-label="Follow an area">
    <h2 className="flex items-center gap-2 text-lg font-bold"><MapPin size={18} />Follow an area</h2>
    <p className="text-sm text-slate-600">You get an alert when a road in the area is closed by an official or reported blocked by several people, or when heavy rain is recorded there. You can follow up to 20 areas.</p>
    <div className="flex gap-2">
      <label className="relative min-w-0 flex-1"><Search size={16} className="absolute left-3 top-3.5 text-slate-500" />
        <input className={`${input} pl-9`} aria-label="Search for a place" placeholder="Search for a place" value={picked ? picked.name : query} onChange={(e) => { setPicked(null); setHere(null); setQuery(e.target.value); }} /></label>
      <button className={ghost} onClick={useMyLocation} aria-label="Use my location"><LocateFixed size={18} /></button>
    </div>
    {!picked && !here && found.data && found.data.length > 0 && <ul aria-label="Search results" className="flex flex-col rounded-xl border border-slate-200">
      {found.data.map((p) => <li key={p.id}><button className="flex min-h-11 w-full flex-col px-3 py-2 text-left text-sm hover:bg-slate-50" onClick={() => setPicked(p)}><b>{p.name}</b><span className="text-xs text-slate-500">{p.label}</span></button></li>)}
    </ul>}
    {here && <p className="text-sm text-slate-700">Using your position ({here.lat.toFixed(4)}, {here.lon.toFixed(4)}).</p>}
    <label className="text-sm font-semibold">Radius<select className={input} value={radius} onChange={(e) => setRadius(Number(e.target.value))}>{RADII.map((r) => <option key={r} value={r}>{r / 1000} km</option>)}</select></label>
    {problem && <p role="alert" className="text-sm font-semibold text-rose-700">{problem}</p>}
    <button className={button} disabled={!target || busy || count >= 20} onClick={follow}>Follow this area</button>
  </section>;
}

function AlertCard({ alert, lang, onRead }: { alert: UserAlert; lang: "en" | "ne"; onRead: () => void }) {
  const unread = !alert.read_at;
  return <li><button onClick={onRead} aria-label={`${unread ? "Unread: " : ""}${alert.title[lang]}`} className={`w-full rounded-2xl border p-4 text-left ${unread ? "border-blue-300 bg-blue-50" : "border-slate-200 bg-white"}`}>
    <span className="flex items-center gap-2 text-xs text-slate-500">{unread && <b className="rounded-full bg-blue-600 px-2 py-0.5 text-white">New</b>}{SOURCE[alert.source] ?? alert.source}<time className="ml-auto" dateTime={alert.created_at}>{new Date(alert.created_at).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kathmandu" })}</time></span>
    <span className="mt-1 block text-base font-bold text-slate-900">{alert.title[lang]}</span>
    <span className="block text-sm text-slate-700">{alert.body[lang]}</span>
  </button></li>;
}

export function AlertsPage() {
  const feed = useAlertsFeed();
  const [lang, setLang] = useState<"en" | "ne">("en");
  const [problem, setProblem] = useState<string>();
  const act = async (action: () => Promise<unknown>) => { setProblem(undefined); try { await action(); await feed.refresh(); } catch (error) { setProblem(problemText(error)); } };

  if (isDemoData) return <div className="mx-auto max-w-2xl p-6"><h1 className="text-2xl font-bold">Your alerts</h1><p className="mt-2 text-slate-600">Alerts need the live Civix API. This copy of the app is showing sample data.</p></div>;

  return <div className="h-full overflow-y-auto bg-slate-100 text-slate-900"><div className="mx-auto flex max-w-2xl flex-col gap-4 p-4 md:p-6">
    <header className="flex flex-wrap items-center gap-3">
      <h1 className="flex items-center gap-2 text-2xl font-bold"><Bell />Your alerts</h1>
      {feed.signedIn && <span className="flex items-center gap-1 text-xs font-semibold text-slate-600" role="status"><Radio size={14} className={feed.live === "live" ? "text-emerald-600" : "text-amber-600"} />{feed.live === "live" ? "Live" : "Reconnecting…"}</span>}
      <div className="ml-auto flex gap-1" role="group" aria-label="Language">{(["en", "ne"] as const).map((l) => <button key={l} aria-pressed={lang === l} onClick={() => setLang(l)} className={`h-9 rounded-lg px-3 text-sm font-semibold ${lang === l ? "bg-blue-600 text-white" : "bg-white text-slate-800 ring-1 ring-slate-300"}`}>{l === "en" ? "English" : "नेपाली"}</button>)}</div>
    </header>

    {feed.signedIn === null && <p className="text-sm text-slate-600">Checking your sign-in…</p>}
    {feed.signedIn === false && <SignInPanel onDone={feed.signedInNow} />}
    {feed.signedIn && <>
      <div className="flex items-center gap-3 text-sm"><span>Signed in as <b>{feed.account?.display_name ?? feed.account?.username}</b></span><button className={`${ghost} ml-auto`} onClick={async () => { await signOut(); feed.signedOut(); }}>Sign out</button></div>
      {problem && <p role="alert" className="text-sm font-semibold text-rose-700">{problem}</p>}
      <FollowPanel count={feed.areas?.length ?? 0} onChanged={() => void feed.refresh()} />
      <section aria-label="Followed areas" className="flex flex-col gap-2">
        <h2 className="text-lg font-bold">Areas you follow</h2>
        {feed.areas?.length === 0 && <p className="text-sm text-slate-600">You are not following any area yet.</p>}
        {feed.areas?.map((a) => <div key={a.id} className={`${card} flex items-center gap-3`}><MapPin size={18} className="shrink-0 text-blue-600" /><div className="min-w-0 flex-1"><b className="block truncate">{a.name}</b><span className="text-xs text-slate-500">{a.kind === "AREA" ? `${(a.radius_m ?? 0) / 1000} km · ${a.stretches} road stretches` : "Planned trip"}</span></div>
          <button className={ghost} aria-label={`Stop following ${a.name}`} onClick={() => act(() => unfollowArea(a.id))}><Trash2 size={16} /></button></div>)}
      </section>
      <section aria-label="Alerts" className="flex flex-col gap-2">
        <div className="flex items-center gap-2"><h2 className="flex items-center gap-2 text-lg font-bold"><BellRing size={18} />Alerts{feed.alerts && feed.alerts.unread > 0 ? ` (${feed.alerts.unread} unread)` : ""}</h2>
          {!!feed.alerts?.unread && <button className={`${ghost} ml-auto h-9`} onClick={() => act(markAllAlertsRead)}>Mark all read</button>}</div>
        {feed.error && <p role="alert" className="text-sm font-semibold text-rose-700">Your alerts could not be loaded. Check your connection.</p>}
        {feed.alerts?.alerts.length === 0 && <p className="text-sm text-slate-600">No alerts yet. You get one when a road in an area you follow changes, or heavy rain is recorded there.</p>}
        <ul className="flex flex-col gap-2">{feed.alerts?.alerts.map((a) => <AlertCard key={a.id} alert={a} lang={lang} onRead={() => !a.read_at && void act(() => markAlertRead(a.id))} />)}</ul>
      </section>
    </>}
  </div></div>;
}
