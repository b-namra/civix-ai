"use client";

import { AlertTriangle, ArrowLeft, Bike, Car, Clock, Footprints, ShieldCheck, Zap } from "lucide-react";
import { ApiError } from "@/lib/api/http";
import type { Stop } from "@/types/places";
import type { LiveRoute, Vehicle } from "@/types/routing";
import { formatClock, isoToLocalInput } from "@/features/road-updates/geo";
import { formatKm, formatMin, sameRoute, saferReason } from "./route-options";
import { VEHICLES } from "./use-route-options";

export type RouteKind = "fastest" | "safer";
interface PlanState { data?: LiveRoute; isPending?: boolean; isLoading?: boolean; isFetching?: boolean; error: Error | null }

const VEHICLE_INFO: Record<Vehicle, { label: string; icon: typeof Car }> = {
  MOTORCYCLE: { label: "Motorbike", icon: Bike },
  CAR: { label: "Car", icon: Car },
  FOOT: { label: "Walk", icon: Footprints },
};

interface RouteChoiceProps {
  dark: boolean;
  from?: Stop;
  to?: Stop;
  vehicle: Vehicle;
  fastest: Record<Vehicle, PlanState>;
  safer: PlanState;
  kind: RouteKind;
  departInput: string;
  onVehicle: (v: Vehicle) => void;
  onKind: (k: RouteKind) => void;
  onDepart: (value: string) => void;
  onContinue: () => void;
  onBack: () => void;
  onEditStops: () => void;
}

const retryAfterOf = (error: Error | null) => (error instanceof ApiError && typeof error.details.retry_after === "string" ? error.details.retry_after : undefined);
const loading = (p: PlanState) => !p.data && !p.error && (p.isLoading || p.isFetching || p.isPending);

/** Pick how to travel, then the fastest or the safer route. */
export function RouteChoice({ dark, from, to, vehicle, fastest, safer, kind, departInput, onVehicle, onKind, onDepart, onContinue, onBack, onEditStops }: RouteChoiceProps) {
  const muted = dark ? "text-slate-400" : "text-slate-500";
  const card = dark ? "bg-slate-800" : "bg-slate-100";
  const fast = fastest[vehicle];
  const safe = safer.data;
  const distinct = !!fast.data && !!safe && !sameRoute(fast.data, safe);
  const chosen = kind === "safer" && distinct ? safe : fast.data;
  const reason = distinct && fast.data && safe ? saferReason(safe, fast.data) : null;
  const retryAfter = retryAfterOf(fast.error);

  return <div className="flex flex-col gap-3">
    <div className="flex items-center gap-2">
      <button type="button" onClick={onBack} aria-label="Back" className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full"><ArrowLeft size={22} /></button>
      <button type="button" onClick={onEditStops} className="min-w-0 flex-1 text-left">
        <span className={`block truncate text-xs ${muted}`}>From {from?.name ?? "—"}</span>
        <span className="block truncate text-base font-bold">{to?.name ?? "—"}</span>
      </button>
    </div>

    <div role="radiogroup" aria-label="How are you travelling?" className="flex flex-col gap-2">
      {VEHICLES.map((v) => {
        const { label, icon: Icon } = VEHICLE_INFO[v];
        const plan = fastest[v];
        const on = v === vehicle;
        return <button key={v} type="button" role="radio" aria-checked={on} onClick={() => onVehicle(v)}
          className={`flex min-h-16 items-center gap-3 rounded-2xl px-3 text-left ${on ? "bg-brand-600 text-white" : card}`}>
          <Icon size={24} className="shrink-0" />
          <span className="min-w-0 flex-1"><span className="block text-sm font-bold">{label}</span>
            <span className={`block truncate text-xs ${on ? "text-brand-100" : muted}`}>
              {plan.data ? `${formatKm(plan.data.distance_m)}${plan.data.arrive_at ? ` · arrive ${formatClock(plan.data.arrive_at)}` : ""}` : loading(plan) ? "Finding a route…" : plan.error ? "No route" : ""}
            </span></span>
          <span className="shrink-0 text-lg font-black">{plan.data ? formatMin(plan.data.duration_seconds) : ""}</span>
        </button>;
      })}
    </div>

    {fast.error && <div role="alert" className="flex flex-col gap-2 rounded-2xl bg-rose-50 p-3 text-sm text-rose-900">
      <p className="flex gap-2"><AlertTriangle size={16} className="mt-0.5 shrink-0" />{fast.error.message}</p>
      {retryAfter && <button type="button" onClick={() => onDepart(isoToLocalInput(retryAfter))} className="h-11 rounded-xl bg-rose-600 px-3 font-semibold text-white">Plan for {formatClock(retryAfter)} instead</button>}
    </div>}

    {fast.data && <section aria-label="Route choice" className="flex flex-col gap-2">
      {distinct
        ? <div role="radiogroup" aria-label="Which route?" className="grid grid-cols-2 gap-2">
            <button type="button" role="radio" aria-checked={kind === "fastest"} onClick={() => onKind("fastest")} className={`min-h-16 rounded-2xl p-3 text-left ${kind === "fastest" ? "ring-2 ring-brand-500" : ""} ${card}`}>
              <span className="flex items-center gap-1 text-sm font-bold"><Zap size={15} />Fastest</span>
              <span className={`block text-xs ${muted}`}>{formatMin(fast.data.duration_seconds)} · {formatKm(fast.data.distance_m)}</span>
            </button>
            <button type="button" role="radio" aria-checked={kind === "safer"} onClick={() => onKind("safer")} className={`min-h-16 rounded-2xl p-3 text-left ${kind === "safer" ? "ring-2 ring-emerald-500" : ""} ${card}`}>
              <span className="flex items-center gap-1 text-sm font-bold"><ShieldCheck size={15} />Safer</span>
              <span className={`block text-xs ${muted}`}>{formatMin(safe!.duration_seconds)} · {formatKm(safe!.distance_m)}</span>
            </button>
          </div>
        : null}
      {reason
        ? <p className={`rounded-xl p-3 text-xs ${dark ? "bg-emerald-950 text-emerald-100" : "bg-emerald-50 text-emerald-900"}`}>
            <b>Why the safer route is safer:</b> {reason.summary} It takes {formatMin(Math.abs(safe!.duration_seconds - fast.data.duration_seconds))} {safe!.duration_seconds >= fast.data.duration_seconds ? "longer" : "less"}.
            {reason.details.map((d) => <span key={d} className="mt-1 block">{d}</span>)}
          </p>
        : safe
          ? <p className={`flex gap-2 rounded-xl p-3 text-xs ${card}`}><ShieldCheck size={15} className="shrink-0" />The fastest route is also the safest we know of. Civix has no verified condition reports or flood risk on these roads. It only knows official road updates; there is no live traffic data.</p>
          : loading(safer) ? <p className={`text-xs ${muted}`}>Checking for a safer route…</p> : null}
      {chosen?.warnings.map((w) => <p key={w} className="rounded-xl bg-amber-50 p-3 text-xs text-amber-900">{w}</p>)}
      <p className={`text-xs ${muted}`}>Times are estimates from typical road speeds, not live traffic.</p>
    </section>}

    <label className={`flex min-h-11 items-center gap-2 text-sm ${muted}`}><Clock size={16} />Leave at
      <input type="datetime-local" aria-label="Departure time (Kathmandu time)" value={departInput} onChange={(e) => onDepart(e.target.value)} className={`h-10 min-w-0 flex-1 rounded-lg px-2 text-sm ${card} ${dark ? "text-slate-100" : "text-slate-900"}`} />
      {departInput ? <button type="button" onClick={() => onDepart("")} className="h-10 px-2 font-semibold text-brand-600">Now</button> : <span>now</span>}
    </label>

    <button type="button" disabled={!chosen} onClick={onContinue} className="h-14 rounded-2xl bg-brand-600 text-base font-bold text-white disabled:opacity-40">
      {chosen ? `Choose ${VEHICLE_INFO[vehicle].label.toLowerCase()} route` : "Choose a route"}
    </button>
  </div>;
}
