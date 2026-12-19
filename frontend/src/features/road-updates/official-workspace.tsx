"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { History, LogOut, MousePointerClick, Route, Trash2 } from "lucide-react";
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

const input = "w-full border border-slate-700 bg-[#071016] px-2 py-1 text-xs text-slate-100";
const button = "border px-2 py-1 text-[11px] font-bold";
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
  if (official === undefined) return <p className="p-6 text-sm text-slate-400">Checking your sign-in…</p>;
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
  return <form onSubmit={submit} aria-label="Official sign-in" className="mx-auto mt-16 w-[min(360px,90%)] space-y-3 border border-slate-700 bg-[#0a1016] p-5 text-slate-100">
    <h1 className="text-sm font-black uppercase tracking-wide">Municipality road updates</h1>
    <p className="text-xs text-slate-400">For municipal staff only. Travellers can plan routes without signing in.</p>
    <label className="block text-[11px] text-slate-300">Username<input className={input} autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required /></label>
    <label className="block text-[11px] text-slate-300">Password<input className={input} type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required /></label>
    {error && <p role="alert" className="text-xs text-red-300">{error}</p>}
    <button type="submit" disabled={busy} className={`${button} border-cyan-400 text-cyan-200`}>{busy ? "Signing in…" : "Sign in"}</button>
  </form>;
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

  return <section className="relative h-full min-h-[640px] overflow-hidden bg-[#071016]">
    <RoutingMap vectorTiles ariaLabel="Road updates map" showGrid={false} showRoads={false} onPick={onPick} closures={closures} selection={selection} pins={pins} />
    <aside className="absolute left-3 top-3 z-10 max-h-[calc(100%-1.5rem)] w-[min(420px,calc(100%-1.5rem))] space-y-3 overflow-y-auto border border-slate-700 bg-[#0a1016]/95 p-4 text-slate-100">
      <header className="flex items-start justify-between gap-2">
        <div>
          <h1 className="text-sm font-black uppercase tracking-wide">Road updates</h1>
          <p className="text-[11px] text-slate-400">{official.display_name ?? official.username} · {official.municipality_name ?? "All municipalities"}</p>
        </div>
        <button type="button" onClick={signOut} className={`${button} flex items-center gap-1 border-slate-600 text-slate-300`}><LogOut size={12} />Sign out</button>
      </header>

      <div role="radiogroup" aria-label="How to select" className="grid grid-cols-2 gap-1">
        <button type="button" role="radio" aria-checked={mode === "road"} onClick={() => { setMode("road"); setPins([]); }} className={`${button} flex items-center justify-center gap-1 ${mode === "road" ? "border-fuchsia-400 text-fuchsia-200" : "border-slate-700 text-slate-400"}`}><MousePointerClick size={12} />Click a road</button>
        <button type="button" role="radio" aria-checked={mode === "between"} onClick={() => setMode("between")} className={`${button} flex items-center justify-center gap-1 ${mode === "between" ? "border-fuchsia-400 text-fuchsia-200" : "border-slate-700 text-slate-400"}`}><Route size={12} />Two points</button>
      </div>
      <p className="text-[11px] text-slate-400">{mode === "road" ? "Click a road to add the stretch between its two junctions." : pins.length === 0 ? "Click where the affected part starts." : "Now click where it ends. Every stretch on the road path between is added."}</p>
      {error && <p role="alert" className="text-xs text-red-300">{error}</p>}
      {list.error && !(list.error instanceof ApiError && list.error.status === 401) && <p role="alert" className="text-xs text-red-300">{list.error.message}</p>}
      {notice && <p role="status" className="text-xs text-emerald-300">{notice}</p>}

      {picked.length > 0 && <NewUpdateForm picked={picked} setPicked={setPicked} onSaved={async (saved) => { setPicked([]); setNotice(`Saved: ${saved.road_names.join(", ")}. Open trips are checked now.`); await refresh(); }} />}

      {(["ACTIVE", "PLANNED", "ENDED"] as const).map((key) => <section key={key} aria-label={`${key.toLowerCase()} updates`} className="space-y-2">
        <h2 className="text-[11px] font-black uppercase text-slate-400">{{ ACTIVE: "Active now", PLANNED: "Planned", ENDED: "Ended" }[key]} ({groups[key].length})</h2>
        {groups[key].map((u) => <UpdateRow key={u.id} update={u} onChanged={refresh} />)}
      </section>)}
    </aside>
  </section>;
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

  return <article aria-label="New road update" className="space-y-2 border border-fuchsia-500/50 p-3 text-xs">
    <h2 className="text-[11px] font-black uppercase text-fuchsia-200">Preview: {picked.length} stretch{picked.length === 1 ? "" : "es"}, {(total / 1000).toFixed(2)} km</h2>
    <ul className="space-y-1">
      {picked.map((p) => <li key={p.stretch_id} className="flex items-center gap-2">
        <span className="flex-1">{p.name} <span className="text-slate-500">{Math.round(p.length_m)} m{p.one_way_on_map ? ", one-way on the map" : ""}</span></span>
        <select aria-label={`Direction for ${p.name}`} className="border border-slate-700 bg-[#071016] text-[11px]" value={p.chosen} onChange={(e) => setDirection(p.stretch_id, e.target.value as RoadUpdateDirection)}>
          {!oneWay && <option value="BOTH">Both directions</option>}
          {oneWay && p.chosen === "BOTH" && <option value="BOTH" disabled>Pick the direction that stays open</option>}
          {(["FORWARD", "BACKWARD"] as const).filter((d) => p.mapped_directions.includes(d)).map((d) => <option key={d} value={d}>{d === p.direction ? "Direction of your clicks" : d === "FORWARD" ? "Along the drawn line" : "Against the drawn line"}</option>)}
        </select>
        <button type="button" aria-label={`Remove ${p.name}`} onClick={() => setPicked(picked.filter((x) => x.stretch_id !== p.stretch_id))} className="text-slate-500"><Trash2 size={12} /></button>
      </li>)}
    </ul>
    {oneWay && <p className="text-[11px] text-slate-400">For one-way, the direction you pick is the one that stays open to cars and motorbikes.</p>}
    <div className="grid grid-cols-2 gap-2">
      <label className="text-[11px]">Type<select className={input} value={kind} onChange={(e) => setKind(e.target.value as RoadUpdateKind)}>{Object.entries(KIND_LABELS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
      <label className="text-[11px]">Cause<select className={input} value={cause} onChange={(e) => setCause(e.target.value as RoadUpdateCause)}>{Object.entries(CAUSE_LABELS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
    </div>
    {kind === "VEHICLE_RESTRICTION" && <fieldset className="flex gap-3 text-[11px]"><legend className="mb-1">Still allowed</legend>
      {VEHICLES.map(([v, l]) => <label key={v} className="flex items-center gap-1"><input type="checkbox" checked={allowed.includes(v)} onChange={(e) => setAllowed(e.target.checked ? [...allowed, v] : allowed.filter((x) => x !== v))} />{l}</label>)}
    </fieldset>}
    {kind === "SLOW" && <label className="block text-[11px]">Takes this many times longer than normal<input className={input} type="number" min={1.1} max={10} step={0.1} value={factor} onChange={(e) => setFactor(Number(e.target.value))} /></label>}
    <div className="grid grid-cols-2 gap-2">
      <label className="text-[11px]">Starts (Kathmandu time, empty = now)<input aria-label="Starts" className={input} type="datetime-local" value={starts} onChange={(e) => setStarts(e.target.value)} /></label>
      <label className="text-[11px]">Expected to end<input aria-label="Expected to end" className={input} type="datetime-local" value={ends} onChange={(e) => setEnds(e.target.value)} /></label>
    </div>
    <label className="block text-[11px]">Note for staff (not shown to the public)<textarea className={input} maxLength={1000} rows={2} value={note} onChange={(e) => setNote(e.target.value)} /></label>
    {error && <p role="alert" className="text-red-300">{error}</p>}
    <div className="flex gap-2">
      <button type="button" disabled={busy || (oneWay && picked.some((p) => p.chosen === "BOTH" && !p.direction))} onClick={save} className={`${button} border-fuchsia-400 text-fuchsia-100`}>{busy ? "Saving…" : "Save road update"}</button>
      <button type="button" onClick={() => setPicked([])} className={`${button} border-slate-600 text-slate-300`}>Clear selection</button>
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

  return <article aria-label={`Road update ${update.road_names.join(", ")}`} className="space-y-1 border border-slate-700 p-2 text-[11px]">
    <p><b>{update.road_names.join(", ") || "Unnamed road"}</b>: {KIND_LABELS[update.kind]}, {CAUSE_LABELS[update.cause].toLowerCase()}{update.kind === "SLOW" && update.slowdown_factor ? ` (×${update.slowdown_factor})` : ""}</p>
    <p className="text-slate-400">{formatWhen(update.starts_at)} → {update.ended_at ? `ended ${formatWhen(update.ended_at)}` : formatWhen(update.expected_end_at)}. By {update.created_by ?? "unknown"}{update.updated_by && update.updated_by !== update.created_by ? `, last changed by ${update.updated_by}` : ""}.</p>
    {update.note && <p className="text-slate-300">Note: {update.note}</p>}
    {!update.on_current_map && <p className="text-amber-300">Some of these stretches are not on the current map version.</p>}
    <div className="flex flex-wrap gap-1">
      {live && <button type="button" className={`${button} border-red-500/70 text-red-200`} onClick={() => run(() => endRoadUpdate(update.id, update.version, reason || undefined))}>End now</button>}
      {live && <button type="button" className={`${button} border-slate-600`} onClick={() => setOpen(open === "extend" ? undefined : "extend")}>Extend</button>}
      {live && <button type="button" className={`${button} border-slate-600`} onClick={() => setOpen(open === "edit" ? undefined : "edit")}>Edit</button>}
      <button type="button" className={`${button} flex items-center gap-1 border-slate-600`} onClick={showHistory}><History size={11} />History</button>
    </div>
    {open === "extend" && <div className="flex gap-1">
      <input aria-label="New end time" type="datetime-local" className={input} value={newEnd} onChange={(e) => setNewEnd(e.target.value)} />
      <button type="button" className={`${button} border-cyan-500`} onClick={() => run(() => extendRoadUpdate(update.id, update.version, localInputToIso(newEnd) ?? "", reason || undefined))}>Save</button>
    </div>}
    {open === "edit" && <div className="space-y-1">
      <select aria-label="Cause" className={input} value={newCause} onChange={(e) => setNewCause(e.target.value as RoadUpdateCause)}>{Object.entries(CAUSE_LABELS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
      <textarea aria-label="Note" className={input} rows={2} maxLength={1000} value={newNote} onChange={(e) => setNewNote(e.target.value)} />
      <input aria-label="Reason for the change" placeholder="Reason for the change (kept in the history)" className={input} value={reason} onChange={(e) => setReason(e.target.value)} />
      <button type="button" className={`${button} border-cyan-500`} onClick={() => run(() => editRoadUpdate(update.id, update.version, { cause: newCause, note: newNote.trim() || null }, reason || undefined))}>Save changes</button>
    </div>}
    {open === "history" && history && <ol className="space-y-0.5 border-l border-slate-700 pl-2 text-slate-400">
      {history.map((e, i) => <li key={i}>{formatWhen(e.at)}: {e.action.replace("_", " ").toLowerCase()} by {e.by ?? "unknown"}{e.reason ? `: ${e.reason}` : ""}</li>)}
    </ol>}
    {error && <p role="alert" className="text-red-300">{error}</p>}
  </article>;
}
