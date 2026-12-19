"use client";

import { useState } from "react";
import { AlertTriangle } from "lucide-react";
import { CAUSE_LABELS, type Proposal, type RoadUpdateCause } from "@/types/road-updates";
import { formatClock, formatWhen } from "@/features/road-updates/geo";
import { formatMin } from "./route-options";

const TITLES: Record<Proposal["kind"], string> = {
  BLOCKED_AHEAD: "A road ahead is closed",
  FASTER_ROUTE: "A faster route is available",
  NO_ROUTE: "No way through right now",
};
const causeLabel = (cause: string | null | undefined) => (cause && cause in CAUSE_LABELS ? CAUSE_LABELS[cause as RoadUpdateCause].toLowerCase() : null);

/** Shown when the server finds a problem on the road still ahead. Uses the same accept and keep calls as before. */
export function RerouteBanner({ proposal, onAccept, onKeep }: { proposal: Proposal; onAccept: (id: string) => Promise<void>; onKeep: (id: string) => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const act = async (fn: (id: string) => Promise<void>) => {
    setBusy(true); setError(undefined);
    try { await fn(proposal.id); } catch (exc) { setError(exc instanceof Error ? exc.message : "That didn't work. Try again."); } finally { setBusy(false); }
  };
  const b = proposal.blockage;
  const cause = causeLabel(b?.cause);
  const later = proposal.saving_s !== null && proposal.saving_s < 0;
  return <section role="alert" aria-label="Route warning" className="rounded-2xl bg-amber-50 p-4 text-amber-950 shadow-xl">
    <h2 className="flex items-center gap-2 text-base font-black"><AlertTriangle size={18} />{TITLES[proposal.kind]}</h2>
    <p className="mt-1 text-sm">{proposal.message}</p>
    {b && <p className="mt-1 text-xs">Road: <b>{b.road}</b>{cause ? `, ${cause}` : ""}{b.expected_end_at ? `, expected to reopen ${formatWhen(b.expected_end_at)}` : ""}.</p>}
    {proposal.new_eta && <p className="mt-2 text-sm" aria-label="Arrival time">
      Arrive <s className="text-amber-700">{formatClock(proposal.old_eta)}</s> → <b>{formatClock(proposal.new_eta)}</b>
      {proposal.saving_s !== null && proposal.saving_s > 0 ? ` (${formatMin(proposal.saving_s)} sooner)` : ""}
      {later ? ` (${formatMin(-proposal.saving_s!)} later, but your road is closed)` : ""}
    </p>}
    {proposal.retry_after && <p className="mt-1 text-xs">A way through should open around {formatClock(proposal.retry_after)}. Waiting may help.</p>}
    <div className="mt-3 flex gap-2">
      {proposal.route && <button type="button" disabled={busy} onClick={() => act(onAccept)} className="h-12 flex-1 rounded-xl bg-emerald-600 font-bold text-white disabled:opacity-50">Accept new route</button>}
      <button type="button" disabled={busy} onClick={() => act(onKeep)} className="h-12 flex-1 rounded-xl bg-white font-bold text-amber-950 ring-1 ring-amber-300 disabled:opacity-50">{proposal.kind === "FASTER_ROUTE" ? "Keep my route" : "Keep my route anyway"}</button>
    </div>
    {error && <p className="mt-2 text-xs text-rose-700">{error}</p>}
  </section>;
}
