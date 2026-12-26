"use client";

import { useState } from "react";
import { BellPlus } from "lucide-react";
import { followPlannedTrip } from "@/lib/api/account";
import { ApiError } from "@/lib/api/http";
import { officialToken } from "@/lib/api/road-updates";
import { useT, type WordKey } from "@/lib/i18n";
import type { Stop } from "@/types/places";
import type { Vehicle } from "@/types/routing";

const DAYS: WordKey[] = ["dayMon", "dayTue", "dayWed", "dayThu", "dayFri", "daySat", "daySun"];

/** "Alert me about this trip": days and the usual time (POST /alerts/subscriptions, kind PLANNED). */
export function TripAlert({ from, to, vehicle, safer }: { from?: Stop; to?: Stop; vehicle: Vehicle; safer: boolean }) {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  const [time, setTime] = useState("08:00");
  const [days, setDays] = useState<number[]>([0, 1, 2, 3, 4]);
  const [state, setState] = useState<"idle" | "busy" | "saved" | "failed" | "no-route" | "sign-in">("idle");
  if (!from || !to) return null;
  const save = async () => {
    if (!officialToken.get()) { setState("sign-in"); return; }
    setState("busy");
    try {
      await followPlannedTrip({ name: `${from.name} → ${to.name}`.slice(0, 80), origin: { lat: from.lat, lon: from.lon }, destination: { lat: to.lat, lon: to.lon }, vehicle, mode: safer ? "SAFEST" : "FASTEST", departs_at: time, days });
      setState("saved");
    } catch (error) { setState(error instanceof ApiError && error.status === 422 ? "no-route" : "failed"); }
  };
  if (!open) return <button type="button" onClick={() => setOpen(true)} className="flex h-11 items-center justify-center gap-2 rounded-2xl bg-slate-100 text-sm font-bold text-slate-800"><BellPlus size={18} aria-hidden />{t("tripAlertButton")}</button>;
  return <section aria-label={t("tripAlertTitle")} className="flex flex-col gap-2 rounded-2xl bg-slate-100 p-3 text-slate-900">
    <h3 className="text-sm font-bold">{t("tripAlertTitle")}</h3>
    <p className="text-xs text-slate-600">{t("tripAlertHelp")}</p>
    <label className="text-sm font-semibold">{t("tripAlertTime")}<input type="time" value={time} onChange={(e) => { setTime(e.target.value); setState("idle"); }} className="mt-1 block h-11 rounded-xl border border-slate-300 bg-white px-3" /></label>
    <div role="group" aria-label={t("tripAlertDays")} className="flex flex-wrap gap-1.5">
      {DAYS.map((d, i) => <button key={d} type="button" aria-pressed={days.includes(i)} onClick={() => { setDays((cur) => (cur.includes(i) ? cur.filter((x) => x !== i) : [...cur, i].sort())); setState("idle"); }} className={`h-9 rounded-full px-3 text-xs font-semibold ${days.includes(i) ? "bg-brand-600 text-white" : "bg-white ring-1 ring-slate-300"}`}>{t(d)}</button>)}
    </div>
    {state === "saved" && <p role="status" className="text-sm font-semibold text-emerald-700">{t("tripAlertSaved")}</p>}
    {state === "failed" && <p role="alert" className="text-sm font-semibold text-rose-700">{t("tripAlertFailed")}</p>}
    {state === "no-route" && <p role="alert" className="text-sm font-semibold text-rose-700">{t("tripAlertNoRoute")}</p>}
    {state === "sign-in" && <p role="alert" className="text-sm font-semibold text-rose-700">{t("tripAlertSignIn")}</p>}
    <button type="button" onClick={() => void save()} disabled={state === "busy" || state === "saved" || days.length === 0} className="h-11 rounded-xl bg-brand-600 text-sm font-bold text-white disabled:opacity-50">{t("tripAlertSave")}</button>
  </section>;
}
