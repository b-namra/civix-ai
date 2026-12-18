"use client";

import { ArrowUp, CornerUpLeft, CornerUpRight, Flag, MoveUpLeft, MoveUpRight, Navigation, Undo2 } from "lucide-react";
import { formatDistance, type Maneuver } from "./turns";

export function ManeuverIcon({ step, size = 28 }: { step: Pick<Maneuver, "type" | "side">; size?: number }) {
  if (step.type === "arrive") return <Flag size={size} />;
  if (step.type === "depart") return <Navigation size={size} />;
  if (step.type === "uturn") return <Undo2 size={size} />;
  if (step.type === "slight") return step.side === "left" ? <MoveUpLeft size={size} /> : <MoveUpRight size={size} />;
  if (step.type === "turn" || step.type === "sharp") return step.side === "left" ? <CornerUpLeft size={size} /> : <CornerUpRight size={size} />;
  return <ArrowUp size={size} />;
}

/** The green banner at the top while driving: the next turn and how far away it is. */
export function TurnBanner({ step, metres, text }: { step: Maneuver; metres: number; text: string }) {
  return <section aria-label="Next turn" className="flex items-center gap-3 rounded-2xl bg-emerald-700 px-4 py-3 text-white shadow-xl">
    <ManeuverIcon step={step} size={34} />
    <div className="min-w-0">
      <p className="text-2xl font-black leading-tight">{step.type === "arrive" && metres < 30 ? "Arriving" : formatDistance(metres)}</p>
      <p className="truncate text-sm font-semibold text-emerald-50">{text}</p>
    </div>
  </section>;
}

export function TurnList({ steps, currentAt, dark }: { steps: Maneuver[]; currentAt: number; dark: boolean }) {
  return <ol aria-label="Turn list" className="flex flex-col">
    {steps.map((s, i) => {
      const done = s.at < currentAt - 10;
      const next = steps[i + 1];
      return <li key={`${s.at}-${i}`} className={`flex items-center gap-3 border-b py-3 ${dark ? "border-slate-800" : "border-slate-100"} ${done ? "opacity-40" : ""}`}>
        <span className="flex h-10 w-10 shrink-0 items-center justify-center"><ManeuverIcon step={s} size={22} /></span>
        <span className="min-w-0 flex-1 text-sm">{s.text}</span>
        {next && <span className="shrink-0 text-xs opacity-70">{formatDistance(next.at - s.at)}</span>}
      </li>;
    })}
  </ol>;
}
