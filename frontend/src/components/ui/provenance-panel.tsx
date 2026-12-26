import { useLang } from "@/lib/i18n";
import { lt } from "@/lib/legacy-words";
import { Database, ShieldCheck } from "lucide-react";
import { DataKindBadge, FreshnessBadge } from "@/components/ui/badges";
import type { DataKind, Provenance } from "@/types";

export function ProvenancePanel({ provenance, kind = "observed" }: { provenance: Provenance; kind?: DataKind }) { const lang = useLang();
  return <details className="border border-slate-800 bg-black/20 text-xs">
    <summary className="flex cursor-pointer list-none items-center justify-between px-3 py-2 text-slate-400 hover:text-slate-200"><span className="flex items-center gap-2"><ShieldCheck size={13} />{lt(lang, "Why am I seeing this?")}</span><DataKindBadge kind={kind} /></summary>
    <div className="grid gap-2 border-t border-slate-800 px-3 py-3 text-[11px] text-slate-400">
      <div className="flex justify-between gap-4"><span>{lt(lang, "Provider")}</span><strong className="text-right font-medium text-slate-200">{provenance.provider}</strong></div>
      {provenance.upstreamSource && <div className="flex justify-between gap-4"><span>{lt(lang, "Upstream")}</span><span className="text-slate-200">{provenance.upstreamSource}</span></div>}
      <div className="flex justify-between gap-4"><span>{lt(lang, "Observed")}</span><time className="text-slate-200">{new Date(provenance.observedAt).toLocaleString()}</time></div>
      <div className="flex justify-between gap-4"><span>{lt(lang, "Freshness")}</span><FreshnessBadge state={provenance.freshness} /></div>
      {provenance.confidence != null && <div className="flex justify-between gap-4"><span>{lt(lang, "Confidence")}</span><span className="text-slate-200">{Math.round(provenance.confidence * 100)}%</span></div>}
      {provenance.transformation && <p className="mt-1 flex gap-2 border-t border-slate-800 pt-2 leading-relaxed"><Database size={13} className="mt-0.5 shrink-0" />{provenance.transformation}</p>}
    </div>
  </details>;
}
