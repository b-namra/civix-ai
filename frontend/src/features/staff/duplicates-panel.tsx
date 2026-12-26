"use client";

import { PlaceText } from "@/components/ui/place-text";
import { pollUnlessLive, useStreamState } from "@/lib/api/staff-events";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { GitMerge, Undo2 } from "lucide-react";
import { Button, Card, EmptyState, ErrorState, LoadingRows } from "@/components/ui/kit";
import { inputClass } from "@/features/account/sign-in-panel";
import { isDemoData } from "@/lib/api/client";
import { keepSeparate, listDuplicates, mergeIncident, reasonOk, undoMerge, type DuplicateCandidate, type DuplicateItem, type MergeResult } from "@/lib/api/duplicates";

const kathmandu = (iso: string | null) => (iso ? new Date(iso).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kathmandu" }) : "unknown");
const name = (category: string) => category.replaceAll("_", " ").toLowerCase().replace(/^./, (c) => c.toUpperCase());
const reasonsOf = (c: DuplicateCandidate) => c.reasons.map((r) => (typeof r === "string" ? r.replaceAll("_", " ") : JSON.stringify(r)));

function problem(error: unknown) { return error instanceof Error ? error.message : "That did not work. Try again."; }

function DuplicateCard({ item, onMerged }: { item: DuplicateItem; onMerged: (result: MergeResult) => void }) {
  const queries = useQueryClient();
  const [reason, setReason] = useState("");
  const done = () => { void queries.invalidateQueries({ queryKey: ["duplicates"] }); void queries.invalidateQueries({ queryKey: ["civix"] }); };
  const merge = useMutation({ mutationFn: (target: string) => mergeIncident(item.id, target, reason.trim()), onSuccess: (r) => { onMerged(r); done(); } });
  const separate = useMutation({ mutationFn: () => keepSeparate(item.id, reason.trim()), onSuccess: done });
  const busy = merge.isPending || separate.isPending;
  const error = merge.error ?? separate.error;
  return <Card><div role="group" aria-label="Possible duplicate" className="flex flex-col gap-3">
    <div>
      <p className="text-xs font-bold uppercase tracking-wide text-ink-muted">Flagged as a possible duplicate</p>
      <h3 className="text-base font-bold">{name(item.category)} · {item.observation_count} {item.observation_count === 1 ? "report" : "reports"}</h3>
      <p className="text-xs text-ink-muted">First seen {kathmandu(item.first_seen_at)} · {item.latitude != null && item.longitude != null ? <PlaceText lat={item.latitude} lon={item.longitude} line /> : null}</p>
    </div>
    {item.candidates.length === 0 && <p className="text-sm text-ink-muted">The incidents it might duplicate are already closed.</p>}
    <ul className="flex flex-col gap-2">{item.candidates.map((c) => <li key={c.id} className="rounded-xl bg-canvas p-3">
      <div className="flex flex-wrap items-center gap-2"><b className="text-sm">{name(c.category)} · {c.observation_count} {c.observation_count === 1 ? "report" : "reports"}</b>
        <span className="rounded-full bg-brand-50 px-2 py-0.5 text-xs font-bold text-brand-700">{Math.round(c.score * 100)}% alike</span>
        {c.distance_m !== null && <span className="text-xs text-ink-muted">{Math.round(c.distance_m)} m apart</span>}
        <Button className="ml-auto h-9 !px-3 text-xs" disabled={!reasonOk(reason)} busy={merge.isPending && merge.variables === c.id} onClick={() => merge.mutate(c.id)}><GitMerge size={14} aria-hidden />Merge into this</Button></div>
      {reasonsOf(c).length > 0 && <p className="mt-1 text-xs text-ink-muted">{reasonsOf(c).join(" · ")}</p>}
    </li>)}</ul>
    <label className="flex flex-col gap-1 text-sm font-semibold">Reason (kept in the audit log)
      <input className={inputClass} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="For example: same pothole, same street" /></label>
    {error && <p role="alert" className="text-sm font-semibold text-status-closed">{problem(error)}</p>}
    <div className="flex justify-end"><Button variant="secondary" disabled={!reasonOk(reason)} busy={separate.isPending} onClick={() => separate.mutate()}>Keep separate</Button></div>
    {busy && <span className="sr-only" role="status">Working…</span>}
  </div></Card>;
}

/** Possible duplicates: merge, keep apart, and undo a merge made in this session. */
export function DuplicatesPanel() {
  const queries = useQueryClient();
  const stream = useStreamState();
  const list = useQuery({ queryKey: ["duplicates"], queryFn: listDuplicates, enabled: !isDemoData, refetchInterval: pollUnlessLive(stream), retry: false });
  const [merges, setMerges] = useState<MergeResult[]>([]);
  const [undoReason, setUndoReason] = useState("");
  const undo = useMutation({
    mutationFn: (id: string) => undoMerge(id, undoReason.trim()),
    onSuccess: (_r, id) => { setMerges((m) => m.filter((x) => x.merge_id !== id)); void queries.invalidateQueries({ queryKey: ["duplicates"] }); void queries.invalidateQueries({ queryKey: ["civix"] }); },
  });

  if (isDemoData) return <EmptyState icon={<GitMerge />} title="Duplicate review needs the live API">The sample data has no flagged duplicates.</EmptyState>;
  if (list.isPending) return <LoadingRows label="Loading possible duplicates" />;
  if (list.isError) return <ErrorState title="Possible duplicates could not be loaded" onRetry={() => void list.refetch()}>{problem(list.error)}</ErrorState>;
  return <div className="flex flex-col gap-3">
    {merges.map((m) => <Card key={m.merge_id} className="flex flex-col gap-2 !bg-brand-50">
      <p role="status" className="text-sm font-semibold">Merged: {m.observations_moved} {m.observations_moved === 1 ? "report" : "reports"} moved onto the other incident.</p>
      <div className="flex flex-wrap gap-2"><input className={`${inputClass} min-w-0 flex-1`} aria-label="Reason for undoing" placeholder="Reason for undoing" value={undoReason} onChange={(e) => setUndoReason(e.target.value)} />
        <Button variant="secondary" disabled={!reasonOk(undoReason)} busy={undo.isPending} onClick={() => undo.mutate(m.merge_id)}><Undo2 size={14} aria-hidden />Undo merge</Button></div>
      {undo.error && <p role="alert" className="text-sm font-semibold text-status-closed">{problem(undo.error)}</p>}
    </Card>)}
    {list.data.length === 0 && <EmptyState icon={<GitMerge />} title="No possible duplicates">When two reports look like the same problem but the system is not sure, they wait here for a person to decide.</EmptyState>}
    {list.data.map((item) => <DuplicateCard key={item.id} item={item} onMerged={(r) => setMerges((m) => [r, ...m])} />)}
  </div>;
}
