"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Briefcase, Home, MapPin, Search, Trash2 } from "lucide-react";
import { Button, Card, ErrorState } from "@/components/ui/kit";
import { inputClass } from "@/features/account/sign-in-panel";
import { usePlaceSearch } from "@/features/ride/use-place-search";
import { addSavedPlace, listSavedPlaces, removeSavedPlace, type PlaceKind } from "@/lib/api/account";
import { ApiError } from "@/lib/api/http";
import { useT, type WordKey } from "@/lib/i18n";
import type { Place } from "@/types/places";

const KIND_WORD: Record<PlaceKind, WordKey> = { HOME: "placeHome", WORK: "placeWork", OTHER: "placeOther" };
const KIND_ICON = { HOME: Home, WORK: Briefcase, OTHER: MapPin } as const;

/** Home, work and other places (GET/POST/DELETE /me/places). */
export function SavedPlaces() {
  const { t } = useT();
  const client = useQueryClient();
  const places = useQuery({ queryKey: ["me-places"], queryFn: listSavedPlaces, retry: false });
  const [kind, setKind] = useState<PlaceKind>("HOME");
  const [name, setName] = useState("");
  const [query, setQuery] = useState("");
  const [picked, setPicked] = useState<Place | null>(null);
  const [problem, setProblem] = useState<string>();
  const found = usePlaceSearch(picked ? "" : query);
  const refresh = () => client.invalidateQueries({ queryKey: ["me-places"] });
  const add = useMutation({
    mutationFn: () => addSavedPlace({ name: name.trim() || (kind === "OTHER" ? picked!.name : t(KIND_WORD[kind])), kind, lat: picked!.lat, lon: picked!.lon, address: picked!.label }),
    onSuccess: () => { setPicked(null); setQuery(""); setName(""); setProblem(undefined); void refresh(); },
    onError: (error) => setProblem(error instanceof ApiError && error.status === 409 ? t("placeTooMany") : t("placeFailed")),
  });
  const remove = useMutation({ mutationFn: removeSavedPlace, onSuccess: () => void refresh() });
  const list = places.data ?? [];
  return <Card className="flex flex-col gap-3">
    <section aria-label={t("placesTitle")} className="flex flex-col gap-3">
      <h2 className="flex items-center gap-2 text-lg font-bold"><Home size={18} className="text-brand-600" aria-hidden />{t("placesTitle")}</h2>
      <p className="text-sm text-ink-muted">{t("placesHelp")}</p>
      {places.isError ? <ErrorState title={t("placesLoadFailed")} onRetry={() => void places.refetch()} />
        : list.length === 0 ? <p className="text-sm text-ink-muted">{t("placesNone")}</p>
        : <ul className="flex flex-col divide-y divide-line rounded-xl ring-1 ring-line">{list.map((p) => { const Icon = KIND_ICON[p.kind] ?? MapPin; return <li key={p.id} className="flex items-center gap-3 px-3 py-2">
          <Icon size={18} className="shrink-0 text-brand-600" aria-hidden />
          <span className="min-w-0 flex-1 text-sm"><b className="block truncate">{p.name}</b><span className="block truncate text-xs text-ink-muted">{t(KIND_WORD[p.kind])}{p.address ? ` · ${p.address}` : ""}</span></span>
          <Button variant="ghost" aria-label={`${t("placeRemove")} ${p.name}`} onClick={() => remove.mutate(p.id)}><Trash2 size={16} aria-hidden /></Button>
        </li>; })}</ul>}
      <div className="flex flex-wrap gap-2" role="group" aria-label={t("placeKind")}>
        {(["HOME", "WORK", "OTHER"] as const).map((k) => <button key={k} type="button" aria-pressed={kind === k} onClick={() => setKind(k)} className={`h-9 rounded-full px-3 text-xs font-semibold ${kind === k ? "bg-brand-600 text-white" : "bg-white ring-1 ring-line"}`}>{t(KIND_WORD[k])}</button>)}
      </div>
      {kind === "OTHER" && <label className="text-sm font-semibold">{t("placeName")}<input className={`${inputClass} mt-1`} value={name} maxLength={60} onChange={(e) => setName(e.target.value)} /></label>}
      <label className="relative block"><Search size={16} className="absolute left-3 top-3.5 text-ink-muted" aria-hidden />
        <input className={`${inputClass} pl-9`} aria-label={t("placeFind")} placeholder={t("placeFind")} value={picked ? picked.name : query} onChange={(e) => { setPicked(null); setQuery(e.target.value); }} /></label>
      {!picked && found.data && found.data.length > 0 && <ul aria-label="Search results" className="flex flex-col divide-y divide-line rounded-xl ring-1 ring-line">
        {found.data.map((p) => <li key={p.id}><button type="button" className="flex min-h-11 w-full flex-col px-3 py-2 text-left text-sm hover:bg-slate-50" onClick={() => setPicked(p)}><b>{p.name}</b><span className="text-xs text-ink-muted">{p.label}</span></button></li>)}
      </ul>}
      {problem && <p role="alert" className="text-sm font-semibold text-status-closed">{problem}</p>}
      {!picked && <p className="text-xs text-ink-muted">{t("placeNeedSpot")}</p>}
      <Button disabled={!picked || (kind === "OTHER" && !name.trim())} busy={add.isPending} onClick={() => add.mutate()}>{t("placeSave")}</Button>
    </section>
  </Card>;
}
