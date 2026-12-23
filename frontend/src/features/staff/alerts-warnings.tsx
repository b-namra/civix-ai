"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { BellRing, Construction } from "lucide-react";
import { Card, EmptyState, ErrorState } from "@/components/ui/kit";
import { API_URL } from "@/lib/api/http";
import { isDemoData } from "@/lib/api/client";
import { listRoadUpdates } from "@/lib/api/road-updates";
import { CAUSE_LABELS, KIND_LABELS } from "@/types/road-updates";

interface CapEntry { id: string; title: string; updated: string }
/** The official alerts feed (CAP 1.2 in Atom) is public; this lists what citizens can see. */
async function publishedAlerts(): Promise<CapEntry[]> {
  const response = await fetch(`${API_URL}/alerts/cap.xml`);
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  const doc = new DOMParser().parseFromString(await response.text(), "application/xml");
  return [...doc.getElementsByTagName("entry")].map((e) => ({ id: e.getElementsByTagName("id")[0]?.textContent ?? "", title: e.getElementsByTagName("title")[0]?.textContent ?? "Alert", updated: e.getElementsByTagName("updated")[0]?.textContent ?? "" }));
}
const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "Asia/Kathmandu" }) : "—");

export function AlertsWarnings() {
  const roads = useQuery({ queryKey: ["official-road-updates"], queryFn: listRoadUpdates, enabled: !isDemoData, refetchInterval: 15_000, retry: false });
  const alerts = useQuery({ queryKey: ["published-alerts"], queryFn: publishedAlerts, enabled: !isDemoData, refetchInterval: 15_000, retry: false });
  const active = (roads.data ?? []).filter((r) => r.status !== "ENDED");
  return <div className="h-full overflow-y-auto bg-canvas p-4 text-ink md:p-6"><div className="mx-auto flex max-w-4xl flex-col gap-5">
    <div><h1 className="flex items-center gap-2 text-xl font-bold"><BellRing size={20} className="text-brand-600" />Alerts &amp; warnings</h1>
      <p className="mt-1 text-sm text-ink-muted">What citizens are being told. A closure you post under Road control alerts the people who follow that area or are travelling on it, with no extra step.</p></div>
    <Card className="flex flex-col gap-3">
      <h2 className="flex items-center gap-2 text-base font-bold"><Construction size={18} aria-hidden />Road warnings now and coming up</h2>
      {isDemoData ? <EmptyState title="Sample data">Live warnings need the real server.</EmptyState>
        : roads.isError ? <ErrorState title="Could not load road warnings" onRetry={() => void roads.refetch()} />
        : roads.isPending ? <p className="text-sm text-ink-muted">Loading…</p>
        : active.length === 0 ? <EmptyState title="No road warnings">Nothing is closed or scheduled right now.</EmptyState>
        : <ul className="flex flex-col gap-2">{active.map((r) => <li key={r.id} className="rounded-xl bg-canvas p-3 text-sm ring-1 ring-line"><strong>{r.road_names.join(", ") || "Unnamed road"}</strong> · {KIND_LABELS[r.kind]} · {CAUSE_LABELS[r.cause]}<span className="mt-0.5 block text-xs text-ink-muted">{r.status === "PLANNED" ? "Starts" : "Since"} {when(r.starts_at ?? r.created_at)} · expected end {when(r.expected_end_at)}</span></li>)}</ul>}
      <Link href="/staff/roads" className="text-sm font-semibold text-brand-700 underline">Open Road control</Link>
    </Card>
    <Card className="flex flex-col gap-3">
      <h2 className="flex items-center gap-2 text-base font-bold"><BellRing size={18} aria-hidden />Published official alerts</h2>
      {isDemoData ? <EmptyState title="Sample data">Live alerts need the real server.</EmptyState>
        : alerts.isError ? <ErrorState title="Could not load the alerts feed" onRetry={() => void alerts.refetch()} />
        : alerts.isPending ? <p className="text-sm text-ink-muted">Loading…</p>
        : (alerts.data ?? []).length === 0 ? <EmptyState title="No published alerts">Alerts are drafted from an incident, approved, then published.</EmptyState>
        : <ul className="flex flex-col gap-2">{(alerts.data ?? []).map((a) => <li key={a.id} className="rounded-xl bg-canvas p-3 text-sm ring-1 ring-line"><strong>{a.title}</strong><span className="block text-xs text-ink-muted">{when(a.updated)}</span></li>)}</ul>}
      <p className="text-xs text-ink-muted">To draft an alert, open an incident and use its alert action. Drafts need approval before they are published.</p>
    </Card>
  </div></div>;
}
