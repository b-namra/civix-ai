"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { ArrowLeft, History, LogOut, MapPinned, MousePointerClick, Moon, Route, Sun, Trash2 } from "lucide-react";
import { useTheme } from "@/features/map/theme";
import { RoutingMap } from "@/features/routing/routing-map";
import { ApiError } from "@/lib/api/http";
import {
  createRoadUpdate, editRoadUpdate, endRoadUpdate, extendRoadUpdate, getOfficial, listRoadUpdates,
  officialLogin, officialLogout, officialToken, roadUpdateHistory, selectStretches,
} from "@/lib/api/road-updates";
import {
  CAUSE_LABELS, KIND_LABELS, type Official, type RoadUpdate, type RoadUpdateCause, type RoadUpdateDirection,
  type RoadUpdateEvent, type RoadUpdateKind, type SelectedStretch,
} from "@/types/road-updates";
import type { Coordinate, Vehicle } from "@/types/routing";
import { formatWhen, isoToLocalInput, localInputToIso, selectionToFeatures, updatesToFeatures } from "./geo";

const input = "ui-input";
const message = (exc: unknown) => (exc instanceof Error ? exc.message : "Something went wrong.");
const VEHICLES: Array<[Vehicle, string]> = [["CAR", "Cars"], ["MOTORCYCLE", "Motorbikes"], ["FOOT", "People on foot"]];

/** The official road-updates screen. There is no sign-up here: accounts are made by an administrator. */
export function OfficialWorkspace() {
  const [official, setOfficial] = useState<Official | null>();
  useEffect(() => {
    let alive = true;
    const check = async () => {
      let found: Official | null = null;
      if (officialToken.get()) {
        try { found = await getOfficial(); } catch { officialToken.clear(); }
      }
      if (alive) setOfficial(found);
    };
    void check();
    return () => { alive = false; };
  }, []);
  if (official === undefined) return <main className="ui-page ui-center"><p className="ui-muted">Checking your sign-in…</p></main>;
  if (official === null) return <LoginForm onSignedIn={setOfficial} />;
  return <RoadUpdatesScreen official={official} onSignedOut={() => setOfficial(null)} />;
}

function LoginForm({ onSignedIn }: { onSignedIn: (official: Official) => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);
  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true); setError(undefined);
    try { onSignedIn((await officialLogin(username, password)).official); }
    catch (exc) { setError(message(exc)); }
    finally { setBusy(false); setPassword(""); }
  };
  return <main className="ui-page ui-center">
    <form onSubmit={submit} aria-label="Official sign-in" className="ui-card w-[min(400px,100%)] space-y-4 p-6">
      <Link href="/route" className="ui-link inline-flex items-center gap-1 text-sm"><ArrowLeft size={16} />Back to the map</Link>
      <div className="flex items-center gap-3">
        <span className="ui-logo"><MapPinned size={22} /></span>
        <div><h1 className="text-xl font-extrabold tracking-tight">Civix staff</h1><p className="ui-muted text-sm">Road updates for municipal staff</p></div>
      </div>
      <p className="ui-muted text-sm">Travellers can plan routes without signing in. Staff accounts are created by an administrator.</p>
      <label className="ui-label">Username<input className={input} autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required /></label>
      <label className="ui-label">Password<input className={input} type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required /></label>
      {error && <p role="alert" className="ui-error">{error}</p>}
      <button type="submit" disabled={busy} className="ui-btn ui-btn-primary w-full">{busy ? "Signing in…" : "Sign in"}</button>
    </form>
  </main>;
}

type Pick = SelectedStretch & { chosen: RoadUpdateDirection };

function RoadUpdatesScreen({ official, onSignedOut }: { official: Official; onSignedOut: () => void }) {
  const [mode, setMode] = useState<"road" | "between">("road");
  const [pins, setPins] = useState<Coordinate[]>([]);
  const [picked, setPicked] = useState<Pick[]>([]);
  const [error, setError] = useState<string>();
  const [notice, setNotice] = useState<string>();

  const signOut = useCallback(async () => { await officialLogout().catch(() => undefined); onSignedOut(); }, [onSignedOut]);
  const list = useQuery({ queryKey: ["official-road-updates"], queryFn: listRoadUpdates, refetchInterval: 60_000, retry: false });
  const updates = useMemo(() => list.data ?? [], [list.data]);
  const refresh = useCallback(async () => { await list.refetch(); }, [list]);
  useEffect(() => {
    if (list.error instanceof ApiError && list.error.status === 401) { officialToken.clear(); onSignedOut(); }
  }, [list.error, onSignedOut]);

  const add = (stretches: SelectedStretch[]) => setPicked((current) => {
    const known = new Set(current.map((p) => p.stretch_id));
    return [...current, ...stretches.filter((s) => !known.has(s.stretch_id)).map((s) => ({ ...s, chosen: "BOTH" as RoadUpdateDirection }))];
  });
  const onPick = async (point: Coordinate) => {
    setError(undefined); setNotice(undefined);
    try {
      if (mode === "road") { add((await selectStretches({ point })).stretches); return; }
      if (pins.length === 0) { setPins([point]); return; }
      const result = await selectStretches({ start: pins[0], end: point });
      setPins([]);
      add(result.stretches);
    } catch (exc) { setPins([]); setError(message(exc)); }
  };

  const groups = useMemo(() => ({
    ACTIVE: updates.filter((u) => u.status === "ACTIVE"),
    PLANNED: updates.filter((u) => u.status === "PLANNED"),
    ENDED: updates.filter((u) => u.status === "ENDED"),
  }), [updates]);
  const closures = useMemo(() => updatesToFeatures(updates.filter((u) => u.status !== "ENDED")), [updates]);
  const selection = useMemo(() => selectionToFeatures(picked), [picked]);

  const [theme, setTheme] = useTheme();
  return <main className="ui-page relative overflow-hidden">
    <RoutingMap key={theme} vectorTiles theme={theme} ariaLabel="Road updates map" showGrid={false} showRoads={false} onPick={onPick} closures={closures} selection={selection} pins={pins} />
    <aside aria-label="Road updates panel" className="ui-card ui-sidepanel">
      <header className="flex items-start justify-between gap-2 border-b border-[var(--ui-border)] px-4 py-3">
        <div className="min-w-0">
          <h1 className="flex items-center gap-2 text-lg font-extrabold tracking-tight"><span className="ui-logo ui-logo-sm"><MapPinned size={16} /></span>Road updates</h1>
          <p className="ui-muted mt-0.5 truncate text-xs">{official.display_name ?? official.username} · {official.municipality_name ?? "All municipalities"}</p>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          <Link href="/route" className="ui-btn ui-btn-quiet" aria-label="Back to the map"><ArrowLeft size={16} />Map</Link>
          <button type="button" className="ui-btn ui-btn-quiet ui-icon" onClick={() => setTheme(theme === "dark" ? "light" : "dark")} aria-label={theme === "dark" ? "Use the light map" : "Use the dark map"}>{theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}</button>
          <button type="button" onClick={signOut} className="ui-btn ui-btn-quiet" aria-label="Sign out"><LogOut size={16} /></button>
        </div>
      </header>
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto overscroll-contain p-4">
        <div role="radiogroup" aria-label="How to select" className="ui-segment">
          <button type="button" role="radio" aria-checked={mode === "road"} onClick={() => { setMode("road"); setPins([]); }}><MousePointerClick size={15} />Click a road</button>
          <button type="button" role="radio" aria-checked={mode === "between"} onClick={() => setMode("between")}><Route size={15} />Two points</button>
        </div>
        <p className="ui-muted text-sm">{mode === "road" ? "Click a road on the map to add the stretch between its two junctions." : pins.length === 0 ? "Click on the map where the affected part starts." : "Now click where it ends. Every stretch on the road path between is added."}</p>
        {error && <p role="alert" className="ui-error">{error}</p>}
        {list.error && !(list.error instanceof ApiError && list.error.status === 401) && <p role="alert" className="ui-error">{list.error.message}</p>}
        {notice && <p role="status" className="ui-ok">{notice}</p>}

        {picked.length > 0 && <NewUpdateForm picked={picked} setPicked={setPicked} onSaved={async (saved) => { setPicked([]); setNotice(`Saved: ${saved.road_names.join(", ")}. Open trips are checked now.`); await refresh(); }} />}

        {(["ACTIVE", "PLANNED", "ENDED"] as const).map((key) => <section key={key} aria-label={`${key.toLowerCase()} updates`} className="space-y-2">
          <h2 className="ui-eyebrow">{{ ACTIVE: "Active now", PLANNED: "Planned", ENDED: "Ended" }[key]} ({groups[key].length})</h2>
          {groups[key].length === 0 && <p className="ui-muted text-sm">{{ ACTIVE: "No road is closed or restricted right now.", PLANNED: "Nothing planned.", ENDED: "Nothing has ended yet." }[key]}</p>}
          {groups[key].map((u) => <UpdateRow key={u.id} update={u} onChanged={refresh} />)}
        </section>)}
      </div>
    </aside>
  </main>;
}

function NewUpdateForm({ picked, setPicked, onSaved }: { picked: Pick[]; setPicked: (p: Pick[]) => void; onSaved: (saved: RoadUpdate) => Promise<void> }) {
  const [kind, setKind] = useState<RoadUpdateKind>("CLOSED");
  const [cause, setCause] = useState<RoadUpdateCause>("CONSTRUCTION");
  const [allowed, setAllowed] = useState<Vehicle[]>(["MOTORCYCLE", "FOOT"]);
  const [factor, setFactor] = useState(2);
  const [starts, setStarts] = useState("");
  const [ends, setEnds] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);
  const total = picked.reduce((sum, p) => sum + p.length_m, 0);
  const oneWay = kind === "ONE_WAY";

  const setDirection = (id: string, chosen: RoadUpdateDirection) => setPicked(picked.map((p) => (p.stretch_id === id ? { ...p, chosen } : p)));
  const save = async () => {
    setBusy(true); setError(undefined);
    try {
      const saved = await createRoadUpdate({
        kind, cause,
        segments: picked.map((p) => ({ stretch_id: p.stretch_id, direction: oneWay && p.chosen === "BOTH" ? (p.direction ?? "FORWARD") : p.chosen })),
        allowed_vehicles: kind === "VEHICLE_RESTRICTION" ? allowed : [],
        slowdown_factor: kind === "SLOW" ? factor : null,
        starts_at: localInputToIso(starts), expected_end_at: localInputToIso(ends), note: note.trim() || null,
      });
      await onSaved(saved);
    } catch (exc) { setError(message(exc)); } finally { setBusy(false); }
  };

  return <article aria-label="New road update" className="ui-sub space-y-3 p-3 text-sm">
    <h2 className="ui-eyebrow ui-eyebrow-accent">Preview: {picked.length} stretch{picked.length === 1 ? "" : "es"}, {(total / 1000).toFixed(2)} km</h2>
    <ul className="space-y-2">
      {picked.map((p) => <li key={p.stretch_id} className="flex flex-wrap items-center gap-2">
        <span className="min-w-0 flex-1 font-medium">{p.name} <span className="ui-muted font-normal">{Math.round(p.length_m)} m{p.one_way_on_map ? ", one-way on the map" : ""}</span></span>
        <select aria-label={`Direction for ${p.name}`} className="ui-input !w-auto max-w-[11rem] !py-1 !text-xs" value={p.chosen} onChange={(e) => setDirection(p.stretch_id, e.target.value as RoadUpdateDirection)}>
          {!oneWay && <option value="BOTH">Both directions</option>}
          {oneWay && p.chosen === "BOTH" && <option value="BOTH" disabled>Pick the direction that stays open</option>}
          {(["FORWARD", "BACKWARD"] as const).filter((d) => p.mapped_directions.includes(d)).map((d) => <option key={d} value={d}>{d === p.direction ? "Direction of your clicks" : d === "FORWARD" ? "Along the drawn line" : "Against the drawn line"}</option>)}
        </select>
        <button type="button" aria-label={`Remove ${p.name}`} onClick={() => setPicked(picked.filter((x) => x.stretch_id !== p.stretch_id))} className="ui-btn ui-btn-quiet ui-icon" ><Trash2 size={15} /></button>
      </li>)}
    </ul>
    {oneWay && <p className="ui-muted text-xs">For one-way, the direction you pick is the one that stays open to cars and motorbikes.</p>}
    <div className="grid grid-cols-2 gap-2">
      <label className="ui-label">Type<select className={input} value={kind} onChange={(e) => setKind(e.target.value as RoadUpdateKind)}>{Object.entries(KIND_LABELS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
      <label className="ui-label">Cause<select className={input} value={cause} onChange={(e) => setCause(e.target.value as RoadUpdateCause)}>{Object.entries(CAUSE_LABELS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
    </div>
    {kind === "VEHICLE_RESTRICTION" && <fieldset className="flex flex-wrap gap-3 text-sm"><legend className="ui-label mb-1">Still allowed</legend>
      {VEHICLES.map(([v, l]) => <label key={v} className="flex items-center gap-1"><input type="checkbox" checked={allowed.includes(v)} onChange={(e) => setAllowed(e.target.checked ? [...allowed, v] : allowed.filter((x) => x !== v))} />{l}</label>)}
    </fieldset>}
    {kind === "SLOW" && <label className="ui-label">Takes this many times longer than normal<input className={input} type="number" min={1.1} max={10} step={0.1} value={factor} onChange={(e) => setFactor(Number(e.target.value))} /></label>}
    <div className="grid grid-cols-2 gap-2">
      <label className="ui-label">Starts (Kathmandu time, empty = now)<input aria-label="Starts" className={input} type="datetime-local" value={starts} onChange={(e) => setStarts(e.target.value)} /></label>
      <label className="ui-label">Expected to end<input aria-label="Expected to end" className={input} type="datetime-local" value={ends} onChange={(e) => setEnds(e.target.value)} /></label>
    </div>
    <label className="ui-label">Note for staff (not shown to the public)<textarea className={input} maxLength={1000} rows={2} value={note} onChange={(e) => setNote(e.target.value)} /></label>
    {error && <p role="alert" className="ui-error">{error}</p>}
    <div className="flex gap-2">
      <button type="button" disabled={busy || (oneWay && picked.some((p) => p.chosen === "BOTH" && !p.direction))} onClick={save} className="ui-btn ui-btn-primary">{busy ? "Saving…" : "Save road update"}</button>
      <button type="button" onClick={() => setPicked([])} className="ui-btn">Clear selection</button>
    </div>
  </article>;
}

function UpdateRow({ update, onChanged }: { update: RoadUpdate; onChanged: () => Promise<void> }) {
  const [open, setOpen] = useState<"edit" | "extend" | "history">();
  const [history, setHistory] = useState<RoadUpdateEvent[]>();
  const [newEnd, setNewEnd] = useState(isoToLocalInput(update.expected_end_at));
  const [newNote, setNewNote] = useState(update.note ?? "");
  const [newCause, setNewCause] = useState<RoadUpdateCause>(update.cause);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string>();
  const run = async (action: () => Promise<unknown>) => {
    setError(undefined);
    try { await action(); setOpen(undefined); setReason(""); await onChanged(); } catch (exc) { setError(message(exc)); }
  };
  const showHistory = async () => {
    if (open === "history") { setOpen(undefined); return; }
    try { setHistory(await roadUpdateHistory(update.id)); setOpen("history"); } catch (exc) { setError(message(exc)); }
  };
  const live = update.status !== "ENDED";

  return <article aria-label={`Road update ${update.road_names.join(", ")}`} className="ui-sub space-y-2 p-3 text-sm">
    <p><b>{update.road_names.join(", ") || "Unnamed road"}</b>: {KIND_LABELS[update.kind]}, {CAUSE_LABELS[update.cause].toLowerCase()}{update.kind === "SLOW" && update.slowdown_factor ? ` (×${update.slowdown_factor})` : ""}</p>
    <p className="ui-muted text-xs">{formatWhen(update.starts_at)} → {update.ended_at ? `ended ${formatWhen(update.ended_at)}` : formatWhen(update.expected_end_at)}. By {update.created_by ?? "unknown"}{update.updated_by && update.updated_by !== update.created_by ? `, last changed by ${update.updated_by}` : ""}.</p>
    {update.note && <p className="text-xs">Note: {update.note}</p>}
    {!update.on_current_map && <p className="ui-warn text-xs">Some of these stretches are not on the current map version.</p>}
    <div className="flex flex-wrap gap-2">
      {live && <button type="button" className="ui-btn ui-btn-danger" onClick={() => run(() => endRoadUpdate(update.id, update.version, reason || undefined))}>End now</button>}
      {live && <button type="button" className="ui-btn" onClick={() => setOpen(open === "extend" ? undefined : "extend")}>Extend</button>}
      {live && <button type="button" className="ui-btn" onClick={() => setOpen(open === "edit" ? undefined : "edit")}>Edit</button>}
      <button type="button" className="ui-btn" onClick={showHistory}><History size={14} />History</button>
    </div>
    {open === "extend" && <div className="flex gap-2">
      <input aria-label="New end time" type="datetime-local" className={input} value={newEnd} onChange={(e) => setNewEnd(e.target.value)} />
      <button type="button" className="ui-btn ui-btn-primary" onClick={() => run(() => extendRoadUpdate(update.id, update.version, localInputToIso(newEnd) ?? "", reason || undefined))}>Save</button>
    </div>}
    {open === "edit" && <div className="space-y-2">
      <select aria-label="Cause" className={input} value={newCause} onChange={(e) => setNewCause(e.target.value as RoadUpdateCause)}>{Object.entries(CAUSE_LABELS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
      <textarea aria-label="Note" className={input} rows={2} maxLength={1000} value={newNote} onChange={(e) => setNewNote(e.target.value)} />
      <input aria-label="Reason for the change" placeholder="Reason for the change (kept in the history)" className={input} value={reason} onChange={(e) => setReason(e.target.value)} />
      <button type="button" className="ui-btn ui-btn-primary" onClick={() => run(() => editRoadUpdate(update.id, update.version, { cause: newCause, note: newNote.trim() || null }, reason || undefined))}>Save changes</button>
    </div>}
    {open === "history" && history && <ol className="ui-muted space-y-1 border-l-2 border-[var(--ui-border)] pl-3 text-xs">
      {history.map((e, i) => <li key={i}>{formatWhen(e.at)}: {e.action.replace("_", " ").toLowerCase()} by {e.by ?? "unknown"}{e.reason ? `: ${e.reason}` : ""}</li>)}
    </ol>}
    {error && <p role="alert" className="ui-error">{error}</p>}
  </article>;
}
