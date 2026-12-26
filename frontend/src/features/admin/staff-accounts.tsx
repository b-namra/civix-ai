"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Card, ErrorState } from "@/components/ui/kit";
import { whoAmI } from "@/lib/api/alerts";
import { createStaff, listAdminMunicipalities, listStaff, resetStaffPassword, STAFF_ROLES, updateStaff, type AdminStaff } from "@/lib/api/official";
import { useT } from "@/lib/i18n";
import { why } from "@/features/staff/alert-form";
import { AdminPage, field } from "./admin-gate";

const parseWards = (text: string) => text.split(/[,\s]+/).map((w) => w.trim()).filter(Boolean);
const roleWord = (role: string) => role.replace("MUNICIPAL_", "").replace("_", " ").toLowerCase();

export function StaffAccounts() {
  const { t } = useT();
  const client = useQueryClient();
  const me = useQuery({ queryKey: ["staff-me-admin"], queryFn: whoAmI, retry: false });
  const staff = useQuery({ queryKey: ["admin-staff"], queryFn: listStaff, retry: false });
  const munis = useQuery({ queryKey: ["admin-municipalities"], queryFn: listAdminMunicipalities, retry: false });
  const [notice, setNotice] = useState<{ ok: boolean; text: string }>();
  const [secret, setSecret] = useState<{ name: string; password: string }>();
  const refresh = () => client.invalidateQueries({ queryKey: ["admin-staff"] });
  const fail = (e: unknown) => setNotice({ ok: false, text: t("admFailed", { why: why(e) }) });
  return <AdminPage title={t("admStaff")} help={t("admStaffText")}>
    {notice && <p role={notice.ok ? "status" : "alert"} className={`text-sm font-semibold ${notice.ok ? "text-status-open" : "text-status-closed"}`}>{notice.text}</p>}
    {secret && <p role="status" className="rounded-xl bg-amber-50 p-3 text-sm text-amber-900">{t("admTempPassword", { name: secret.name })} <code className="ml-1 rounded bg-white px-2 py-1 font-mono font-bold">{secret.password}</code></p>}
    <NewStaff municipalities={munis.data ?? []} onCreated={(row) => { setSecret({ name: row.username, password: row.temporary_password }); setNotice({ ok: true, text: t("admSaved") }); void refresh(); }} onError={fail} />
    {staff.isError ? <ErrorState title={t("admLoadFailed")} onRetry={() => void staff.refetch()} /> : <ul className="flex flex-col gap-2">{(staff.data ?? []).map((row) => <StaffRow key={row.id} row={row} self={row.username === me.data?.username} municipalities={munis.data ?? []}
      onSaved={() => { setNotice({ ok: true, text: t("admSaved") }); void refresh(); }} onError={fail} onReset={(r) => setSecret({ name: r.username, password: r.temporary_password })} />)}</ul>}
  </AdminPage>;
}

type Munis = Array<{ code: string; name: string }>;

function NewStaff({ municipalities, onCreated, onError }: { municipalities: Munis; onCreated: (row: AdminStaff & { temporary_password: string }) => void; onError: (e: unknown) => void }) {
  const { t } = useT();
  const [username, setUsername] = useState("");
  const [role, setRole] = useState<string>("MUNICIPAL_OPERATOR");
  const [muni, setMuni] = useState("KMC");
  const [wards, setWards] = useState("");
  const create = useMutation({ mutationFn: () => createStaff({ username: username.trim(), role, municipality_code: role === "SYSTEM_ADMIN" ? undefined : muni, ward_codes: role === "SYSTEM_ADMIN" ? undefined : parseWards(wards) }), onSuccess: (row) => { setUsername(""); setWards(""); onCreated(row); }, onError });
  return <Card className="grid gap-2 sm:grid-cols-5"><h2 className="sm:col-span-5 text-base font-bold">{t("admCreate")}</h2>
    <label className="text-sm font-semibold">{t("admUsername")}<input className={`${field} mt-1`} value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="off" /></label>
    <label className="text-sm font-semibold">{t("admRole")}<select className={`${field} mt-1`} value={role} onChange={(e) => setRole(e.target.value)}>{STAFF_ROLES.map((r) => <option key={r} value={r}>{roleWord(r)}</option>)}</select></label>
    <label className="text-sm font-semibold">{t("admMunicipality")}<select className={`${field} mt-1`} value={muni} disabled={role === "SYSTEM_ADMIN"} onChange={(e) => setMuni(e.target.value)}>{municipalities.map((m) => <option key={m.code} value={m.code}>{m.name}</option>)}</select></label>
    <label className="text-sm font-semibold sm:col-span-2">{t("admWards")}<input className={`${field} mt-1`} value={wards} disabled={role === "SYSTEM_ADMIN"} placeholder={t("admWardsHelp")} onChange={(e) => setWards(e.target.value)} /></label>
    <div className="sm:col-span-5"><Button disabled={username.trim().length < 3} busy={create.isPending} onClick={() => create.mutate()}>{t("admCreate")}</Button></div></Card>;
}

function StaffRow({ row, self, municipalities, onSaved, onError, onReset }: { row: AdminStaff; self: boolean; municipalities: Munis; onSaved: () => void; onError: (e: unknown) => void; onReset: (r: { username: string; temporary_password: string }) => void }) {
  const { t } = useT();
  const [role, setRole] = useState(row.role);
  const [muni, setMuni] = useState(row.municipality?.code ?? "");
  const [wards, setWards] = useState(row.wards.map((w) => w.code).join(", "));
  const save = useMutation({ mutationFn: () => updateStaff(row.id, { role, municipality_code: role === "SYSTEM_ADMIN" ? undefined : muni || undefined, ward_codes: role === "SYSTEM_ADMIN" ? undefined : parseWards(wards) }), onSuccess: onSaved, onError });
  const toggle = useMutation({ mutationFn: () => updateStaff(row.id, { active: !row.active }), onSuccess: onSaved, onError });
  const reset = useMutation({ mutationFn: () => resetStaffPassword(row.id), onSuccess: onReset, onError });
  const dirty = role !== row.role || muni !== (row.municipality?.code ?? "") || wards.trim() !== row.wards.map((w) => w.code).join(", ");
  return <li className={`rounded-xl bg-white p-3 text-sm ring-1 ring-line ${row.active ? "" : "opacity-60"}`} aria-label={row.username}>
    <div className="flex flex-wrap items-center gap-2"><b>{row.username}</b><span className="text-xs text-ink-muted">{row.active ? t("admActive") : t("admInactive")} · {t("admLastSignIn")}: {row.last_sign_in_at ? new Date(row.last_sign_in_at).toLocaleString("en-GB", { timeZone: "Asia/Kathmandu" }) : t("admNever")}</span></div>
    {self ? <p className="mt-1 text-xs text-ink-muted">{t("admMe")}</p> : <div className="mt-2 grid gap-2 sm:grid-cols-4">
      <select aria-label={t("admRole")} className={field} value={role} onChange={(e) => setRole(e.target.value)}>{STAFF_ROLES.map((r) => <option key={r} value={r}>{roleWord(r)}</option>)}</select>
      <select aria-label={t("admMunicipality")} className={field} value={muni} disabled={role === "SYSTEM_ADMIN"} onChange={(e) => setMuni(e.target.value)}><option value="" />{municipalities.map((m) => <option key={m.code} value={m.code}>{m.name}</option>)}</select>
      <input aria-label={t("admWards")} className={`${field} sm:col-span-2`} value={wards} disabled={role === "SYSTEM_ADMIN"} placeholder={t("admWardsHelp")} onChange={(e) => setWards(e.target.value)} />
      <div className="flex flex-wrap gap-2 sm:col-span-4">
        <Button disabled={!dirty} busy={save.isPending} onClick={() => save.mutate()}>{t("admSave")}</Button>
        <Button variant="secondary" busy={toggle.isPending} onClick={() => toggle.mutate()}>{row.active ? t("admDeactivate") : t("admActivate")}</Button>
        <Button variant="secondary" busy={reset.isPending} onClick={() => reset.mutate()}>{t("admReset")}</Button></div></div>}
  </li>;
}
