import { useLang } from "@/lib/i18n";
import { lt } from "@/lib/legacy-words";
import { AlertTriangle, CheckCircle2, Circle, Radio, WifiOff } from "lucide-react";
import type { FreshnessState, Severity } from "@/types";

const severityStyle: Record<Severity, string> = {
  critical: "border-red-400/40 bg-red-500/10 text-red-300",
  high: "border-orange-400/40 bg-orange-500/10 text-orange-300",
  moderate: "border-amber-400/40 bg-amber-500/10 text-amber-200",
  low: "border-cyan-400/30 bg-cyan-500/10 text-cyan-200",
  informational: "border-slate-500/40 bg-slate-500/10 text-slate-300",
};

export function SeverityBadge({ severity, compact = false }: { severity: Severity; compact?: boolean }) { const lang = useLang();
  return <span className={`inline-flex items-center gap-1 border font-bold uppercase tracking-[.08em] ${compact ? "px-1.5 py-0.5 text-xs" : "px-2 py-1 text-xs"} ${severityStyle[severity]}`}><AlertTriangle size={compact ? 9 : 11} aria-hidden />{lt(lang, severity)}</span>;
}

export function StatusBadge({ status }: { status: string }) { const lang = useLang();
  return <span className="inline-flex items-center gap-1 text-xs font-semibold uppercase tracking-wider text-slate-400"><Circle size={7} fill="currentColor" />{status.replaceAll("_", " ")}</span>;
}

const freshnessStyle: Record<FreshnessState, string> = { live: "text-emerald-300", fresh: "text-cyan-300", stale: "text-amber-300", unavailable: "text-slate-500" };
export function FreshnessBadge({ state, label }: { state: FreshnessState; label?: string }) { const lang = useLang();
  const Icon = state === "unavailable" ? WifiOff : state === "live" ? Radio : CheckCircle2;
  return <span className={`inline-flex items-center gap-1.5 text-xs font-bold uppercase tracking-[.12em] ${freshnessStyle[state]}`}><span className={`relative ${state === "live" ? "live-pulse" : ""}`}><Icon size={11} /></span>{label ?? lt(lang, state)}</span>;
}

export function DataKindBadge({ kind }: { kind: "observed" | "derived" | "prediction" | "ai-summary" }) { const lang = useLang();
  return <span className="border border-slate-700 bg-slate-800/50 px-1.5 py-0.5 text-xs font-bold uppercase tracking-wider text-slate-400">{lt(lang, kind)}</span>;
}
