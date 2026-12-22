"use client";

import { useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";
import { ROAD_STATUS, type RoadStatusKey } from "@/components/ui/kit";
import { getStretchAssessment } from "@/lib/api/road-status";
import { useT } from "@/lib/i18n";
import { CAUSE_LABELS, KIND_LABELS, type PublicRoadUpdate } from "@/types/road-updates";
import { formatWhen } from "@/features/road-updates/geo";
import { updateTone, type SegmentSpan } from "./road-tone";

const LEGEND: Array<{ key: RoadStatusKey; word: "closed" | "likelyBlocked" | "caution" | "flood" }> = [
  { key: "CLOSED", word: "closed" }, { key: "LIKELY_BLOCKED", word: "likelyBlocked" }, { key: "CAUTION", word: "caution" }, { key: "FLOOD", word: "flood" },
];

/** Small key to the road colours, with a hint on how to read the map. */
export function RoadLegend({ dark, count }: { dark: boolean; count: number }) {
  const { t } = useT();
  return <section aria-label={t("legendTitle")} className={`w-60 rounded-2xl p-3 shadow-lg ${dark ? "bg-slate-900 text-slate-100" : "bg-white text-ink ring-1 ring-line"}`}>
    <h2 className="mb-2 text-xs font-bold uppercase tracking-wide opacity-70">{t("legendTitle")}</h2>
    <ul className="flex flex-col gap-1.5">
      {LEGEND.map(({ key, word }) => <li key={key} className="flex items-center gap-2 text-sm"><span className="h-1.5 w-7 rounded-full" style={{ background: ROAD_STATUS[key].color }} aria-hidden />{t(word)}</li>)}
    </ul>
    <p className="mt-2 text-xs opacity-70">{count === 0 ? t("noneShown") : t("tapRoad")}</p>
  </section>;
}

export type RoadPick =
  | { kind: "update"; update: PublicRoadUpdate }
  | { kind: "segment"; segment: SegmentSpan };

/** What a tapped road says: its status, how sure we are, and why. */
export function RoadStatusCard({ pick, dark, onClose }: { pick: RoadPick; dark: boolean; onClose: () => void }) {
  const { t } = useT();
  const segment = pick.kind === "segment" ? pick.segment : null;
  const assessment = useQuery({
    queryKey: ["stretch-assessment", segment?.physical_segment_id],
    queryFn: ({ signal }) => getStretchAssessment(segment!.physical_segment_id, signal),
    enabled: !!segment, retry: false, staleTime: 30_000,
  });
  const tone: RoadStatusKey | null = pick.kind === "update" ? updateTone(pick.update)
    : assessment.data ? assessment.data.status : null;
  const name = pick.kind === "update" ? pick.update.road_names.join(", ") || "Unnamed road" : pick.segment.name || "Unnamed road";
  const shade = dark ? "bg-slate-900 text-slate-100" : "bg-white text-ink ring-1 ring-line";

  return <aside aria-label="Road details" className={`w-[min(92vw,22rem)] rounded-2xl p-4 shadow-xl ${shade}`}>
    <div className="flex items-start gap-2">
      <div className="min-w-0 flex-1">
        <h2 className="truncate text-base font-black">{name}</h2>
        {tone && <p className="mt-1 inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-bold text-white" style={{ background: ROAD_STATUS[tone].color }}>{ROAD_STATUS[tone].label}</p>}
        {!tone && assessment.isPending && <p role="status" className="mt-1 text-xs opacity-70">Checking this road…</p>}
      </div>
      <button type="button" onClick={onClose} aria-label={t("close")} className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full hover:bg-black/5"><X size={18} /></button>
    </div>

    {pick.kind === "update" && <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1.5 text-sm">
      <dt className="opacity-70">{t("why")}</dt><dd>{KIND_LABELS[pick.update.kind]}, {CAUSE_LABELS[pick.update.cause].toLowerCase()}.</dd>
      <dt className="opacity-70">{t("confidence")}</dt><dd>Official, set by the municipality.</dd>
      {pick.update.status === "PLANNED" && <><dt className="opacity-70">Starts</dt><dd>{formatWhen(pick.update.starts_at)}</dd></>}
      <dt className="opacity-70">{t("until")}</dt><dd>{formatWhen(pick.update.expected_end_at)}</dd>
    </dl>}

    {pick.kind === "segment" && assessment.isError && <p role="alert" className="mt-3 text-sm opacity-80">This road&apos;s status can&apos;t be loaded right now.</p>}
    {pick.kind === "segment" && assessment.data && <div className="mt-3 flex flex-col gap-2 text-sm">
      <div><div className="flex justify-between text-xs opacity-70"><span>{t("confidence")}</span><span>{Math.round(assessment.data.confidence * 100)}%</span></div>
        <div className="mt-1 h-1.5 rounded-full bg-black/10" role="img" aria-label={`${t("confidence")} ${Math.round(assessment.data.confidence * 100)}%`}><div className="h-full rounded-full bg-brand-600" style={{ width: `${Math.round(assessment.data.confidence * 100)}%` }} /></div></div>
      <div><p className="text-xs font-bold uppercase tracking-wide opacity-70">{t("why")}</p>
        <ul className="mt-1 list-disc pl-5">{assessment.data.reasons.length === 0 ? <li>No reports about this road.</li> : assessment.data.reasons.map((r) => <li key={r.code + r.text}>{r.text}</li>)}</ul></div>
    </div>}
  </aside>;
}
