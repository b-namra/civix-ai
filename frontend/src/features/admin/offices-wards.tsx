"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Card, ErrorState } from "@/components/ui/kit";
import { getOffices, listAdminMunicipalities, listAdminWards, putOffices, type OfficeConfig } from "@/lib/api/official";
import { useT } from "@/lib/i18n";
import { why } from "@/features/staff/alert-form";
import { AdminPage, field } from "./admin-gate";

export function OfficesAndWards() {
  const { t, lang } = useT();
  const munis = useQuery({ queryKey: ["admin-municipalities"], queryFn: listAdminMunicipalities, retry: false });
  const [code, setCode] = useState("KMC");
  const wards = useQuery({ queryKey: ["admin-wards", code], queryFn: () => listAdminWards(code), retry: false });
  const offices = useQuery({ queryKey: ["admin-offices", code], queryFn: () => getOffices(code), retry: false });
  return <AdminPage title={t("admOffices")} help={t("admOfficesText")}>
    <label className="max-w-sm text-sm font-semibold">{t("admMunicipality")}<select className={`${field} mt-1`} value={code} onChange={(e) => setCode(e.target.value)}>{(munis.data ?? []).map((m) => <option key={m.code} value={m.code}>{lang === "ne" && m.name_ne ? m.name_ne : m.name}</option>)}</select></label>
    {offices.isError ? <ErrorState title={t("admLoadFailed")} onRetry={() => void offices.refetch()} /> : offices.data && <OfficeEditor key={code} code={code} config={offices.data} />}
    <Card className="flex flex-col gap-2"><h2 className="text-base font-bold">{t("admWardList")} ({wards.data?.length ?? 0})</h2>
      {wards.data?.length === 0 && <p className="text-sm text-ink-muted">{t("admBoundaries")}</p>}
      <ul className="grid gap-1 text-sm sm:grid-cols-2 lg:grid-cols-3">{(wards.data ?? []).map((w) => <li key={w.id} className="rounded-lg bg-canvas px-2 py-1 ring-1 ring-line"><b>{w.code}</b> · {lang === "ne" && w.name_ne ? w.name_ne : w.name}{w.area_km2 ? <span className="text-xs text-ink-muted"> · {w.area_km2.toFixed(1)} km²</span> : null}</li>)}</ul></Card>
  </AdminPage>;
}

function OfficeEditor({ code, config }: { code: string; config: OfficeConfig }) {
  const { t } = useT();
  const client = useQueryClient();
  const [names, setNames] = useState(() => Object.fromEntries(config.offices.map((o) => [o.key, { name_en: o.name_en, name_ne: o.name_ne }])));
  const [categories, setCategories] = useState<Record<string, string>>(config.categories);
  const [reason, setReason] = useState("");
  const [message, setMessage] = useState<{ ok: boolean; text: string }>();
  const save = useMutation({
    mutationFn: () => putOffices(code, { offices: names, categories, road_classes: config.road_classes, reason: reason.trim() || undefined }),
    onSuccess: () => { setMessage({ ok: true, text: t("admSaved") }); void client.invalidateQueries({ queryKey: ["admin-offices", code] }); },
    onError: (e) => setMessage({ ok: false, text: t("admFailed", { why: why(e) }) }),
  });
  const keys = config.offices.map((o) => o.key);
  return <Card className="flex flex-col gap-3"><h2 className="text-base font-bold">{t("admOffices")}</h2>
    <ul className="flex flex-col gap-2">{keys.map((k) => <li key={k} className="grid gap-2 sm:grid-cols-[10rem_1fr_1fr] sm:items-end"><code className="text-xs">{k}</code>
      <label className="text-xs font-semibold">{t("admOfficeName")}<input className={`${field} mt-1`} value={names[k]?.name_en ?? ""} onChange={(e) => { setNames({ ...names, [k]: { name_en: e.target.value, name_ne: names[k]?.name_ne ?? "" } }); setMessage(undefined); }} /></label>
      <label className="text-xs font-semibold">{t("admOfficeNameNe")}<input lang="ne" className={`${field} mt-1`} value={names[k]?.name_ne ?? ""} onChange={(e) => { setNames({ ...names, [k]: { name_en: names[k]?.name_en ?? "", name_ne: e.target.value } }); setMessage(undefined); }} /></label></li>)}</ul>
    <h3 className="text-sm font-bold">{t("admCategoryOffice")}</h3>
    <ul className="grid gap-2 sm:grid-cols-2">{Object.entries(categories).map(([cat, office]) => <li key={cat} className="flex items-center gap-2 text-sm"><code className="w-44 shrink-0 text-xs">{cat}</code>
      <select aria-label={cat} className={field} value={office} onChange={(e) => { setCategories({ ...categories, [cat]: e.target.value }); setMessage(undefined); }}>{keys.map((k) => <option key={k}>{k}</option>)}</select></li>)}</ul>
    <label className="text-sm font-semibold">{t("rcReason")}<input className={`${field} mt-1`} value={reason} onChange={(e) => setReason(e.target.value)} /></label>
    {message && <p role={message.ok ? "status" : "alert"} className={`text-sm font-semibold ${message.ok ? "text-status-open" : "text-status-closed"}`}>{message.text}</p>}
    <Button className="self-start" busy={save.isPending} onClick={() => save.mutate()}>{t("admSave")}</Button></Card>;
}
