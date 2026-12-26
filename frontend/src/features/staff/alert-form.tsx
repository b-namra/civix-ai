"use client";

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Button } from "@/components/ui/kit";
import { whoAmI } from "@/lib/api/alerts";
import { ApiError } from "@/lib/api/http";
import { listMunicipalities } from "@/lib/api/municipalities";
import {
  createAreaAlert, editAreaAlert, endAreaAlert, previewAreaAlert, previewAreaAlertBody, sendAreaAlert,
  type AlertArea, type AlertPreview, type AreaAlert, type AreaAlertInput, type CapCategory, type CapSeverity, type CapUrgency,
} from "@/lib/api/official";
import { useT } from "@/lib/i18n";
import { AreaPicker, type LonLat } from "./area-picker";

const field = "w-full min-h-10 rounded-lg border border-line bg-white px-3 py-2 text-sm text-ink";
const CATEGORIES: CapCategory[] = ["Safety", "Met", "Transport", "Health", "Env", "Infra", "Other"];
const SEVERITIES: CapSeverity[] = ["Minor", "Moderate", "Severe", "Extreme"];
const URGENCIES: CapUrgency[] = ["Immediate", "Expected", "Future"];
export const why = (error: unknown) => (error instanceof ApiError ? (typeof error.details?.message === "string" ? error.details.message : error.message) : error instanceof Error ? error.message : "Something went wrong.");

const toLocal = (iso: string | null | undefined) => {
  if (!iso) return "";
  const d = new Date(iso);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
};
const toIso = (local: string) => (local ? new Date(local).toISOString() : null);
const inHours = (h: number) => toLocal(new Date(Date.now() + h * 3_600_000).toISOString());

/** Parse "lon, lat" lines into polygon points; null when a line is not a pair. */
export const parsePolygon = (text: string): Array<[number, number]> | null => {
  const points: Array<[number, number]> = [];
  for (const line of text.split("\n").map((l) => l.trim()).filter(Boolean)) {
    const [lon, lat] = line.split(/[,\s]+/).map(Number);
    if (!Number.isFinite(lon) || !Number.isFinite(lat)) return null;
    points.push([lon!, lat!]);
  }
  return points;
};

/** The corners of a saved polygon area (GeoJSON, ring closed) as "lon, lat" lines. */
const ringText = (geometry: unknown): string => {
  const ring = (geometry as { type?: string; coordinates?: number[][][] } | null | undefined)?.coordinates?.[0];
  if (!Array.isArray(ring)) return "";
  const open = ring.length > 1 && ring[0]?.join() === ring[ring.length - 1]?.join() ? ring.slice(0, -1) : ring;
  return open.map((p) => `${p[0]}, ${p[1]}`).join("\n");
};

/** Create or edit an official area alert, preview it (CAP and reach), then save, send or schedule. */
export function AlertForm({ alert, draft, onChanged, onClose }: { alert?: AreaAlert; draft?: AreaAlert; onChanged: (alert: AreaAlert, message: string) => void; onClose?: () => void }) {
  const { t } = useT();
  const base = alert ?? draft;
  const sent = !!alert && alert.status !== "DRAFT" && alert.status !== "SCHEDULED";
  const me = useQuery({ queryKey: ["staff-me-wards"], queryFn: whoAmI, retry: false, staleTime: 60_000 });
  const munis = useQuery({ queryKey: ["municipalities"], queryFn: () => listMunicipalities(), retry: false, staleTime: 5 * 60_000 });
  const mine = munis.data?.find((m) => m.name === me.data?.municipality_name);
  const limited = me.data?.ward_codes ?? [];
  const wardOptions = limited.length > 0 ? limited : mine ? Array.from({ length: mine.wards ?? 0 }, (_, i) => String(i + 1)) : [];
  const [areaKind, setAreaKind] = useState<AlertArea["kind"]>(base?.area.kind === "WARD" ? "WARD" : base?.area.kind === "POLYGON" ? "POLYGON" : "RADIUS");
  const [lat, setLat] = useState(String(base?.area.lat ?? "27.7"));
  const [lon, setLon] = useState(String(base?.area.lon ?? "85.32"));
  const [radius, setRadius] = useState(String(base?.area.radius_m ?? 500));
  const [ward, setWard] = useState("");
  const [polygon, setPolygon] = useState(base?.area.kind === "POLYGON" ? ringText(base.area.geometry) : "");
  const [en, setEn] = useState(base?.text.en ?? { headline: "", body: "" });
  const [ne, setNe] = useState(base?.text.ne ?? { headline: "", body: "" });
  const [category, setCategory] = useState<CapCategory>(base?.category ?? "Transport");
  const [severity, setSeverity] = useState<CapSeverity>(base?.severity ?? "Moderate");
  const [urgency, setUrgency] = useState<CapUrgency>(base?.urgency ?? "Expected");
  const [expires, setExpires] = useState(toLocal(base?.expires_at) || inHours(24));
  const [sendAt, setSendAt] = useState(toLocal(base?.send_at));
  const [notifyAgain, setNotifyAgain] = useState(false);
  const [endReason, setEndReason] = useState("");
  const [preview, setPreview] = useState<AlertPreview>();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string }>();
  const [current, setCurrent] = useState<AreaAlert | undefined>(alert);

  const corners = useMemo<LonLat[]>(() => parsePolygon(polygon) ?? [], [polygon]);
  const centre = useMemo<LonLat[]>(() => { const [la, lo] = [Number(lat), Number(lon)]; return Number.isFinite(la) && Number.isFinite(lo) ? [[lo, la]] : []; }, [lat, lon]);
  const area = (): AlertArea | null => {
    if (areaKind === "WARD") return ward ? { kind: "WARD", ward } : null;
    if (areaKind === "POLYGON") { const pts = parsePolygon(polygon); return pts && pts.length >= 3 ? { kind: "POLYGON", coordinates: pts } : null; }
    const [la, lo, r] = [Number(lat), Number(lon), Number(radius)];
    return Number.isFinite(la) && Number.isFinite(lo) && r >= 50 && r <= 20000 ? { kind: "RADIUS", lat: la, lon: lo, radius_m: r } : null;
  };
  const body = (): AreaAlertInput | null => {
    const a = area(); const exp = toIso(expires);
    if (!exp || en.headline.trim().length < 3 || en.body.trim().length < 3 || ne.headline.trim().length < 3 || ne.body.trim().length < 3) return null;
    if (!a && !sent) return null;
    return { area: (a ?? { kind: "RADIUS", lat: 0, lon: 0, radius_m: 50 }) as AlertArea, text: { en: { headline: en.headline.trim(), body: en.body.trim() }, ne: { headline: ne.headline.trim(), body: ne.body.trim() } }, category, severity, urgency, expires_at: exp, send_at: toIso(sendAt), incident_id: base?.incident_id ?? null };
  };
  const input = body();
  const ready = input !== null;
  const run = async (action: () => Promise<{ alert: AreaAlert; text: string } | void>) => {
    setBusy(true); setMessage(undefined);
    try { const result = await action(); if (result) { setCurrent(result.alert); setMessage({ ok: true, text: result.text }); onChanged(result.alert, result.text); } }
    catch (error) { setMessage({ ok: false, text: t("aaFailed", { why: why(error) }) }); } finally { setBusy(false); }
  };
  const save = () => run(async () => {
    if (!input) return;
    const saved = current ? await editAreaAlert(current.id, sent ? { text: input.text, category, severity, urgency, expires_at: input.expires_at, notify_again: notifyAgain } : { ...input, send_at: input.send_at ?? null }) : await createAreaAlert(input);
    return { alert: saved, text: t("aaSaved") };
  });
  const showPreview = async () => {
    setBusy(true); setMessage(undefined);
    try { setPreview(current ? await previewAreaAlert(current.id) : await previewAreaAlertBody(input!)); }
    catch (error) { setMessage({ ok: false, text: t("aaFailed", { why: why(error) }) }); } finally { setBusy(false); }
  };
  const send = () => run(async () => {
    if (!input) return;
    let target = current;
    target = target ? await editAreaAlert(target.id, input) : await createAreaAlert(input);
    const sentAlert = await sendAreaAlert(target.id, input.send_at ?? undefined);
    return { alert: sentAlert, text: sentAlert.status === "SCHEDULED" ? t("aaScheduled") : (sentAlert.delivery?.people === 1 ? t("aaSentOne") : t("aaSent", { n: sentAlert.delivery?.people ?? 0 })) };
  });
  const end = () => run(async () => ({ alert: await endAreaAlert(current!.id, endReason.trim()), text: t("aaEnded") }));

  return <form onSubmit={(e) => e.preventDefault()} className="flex flex-col gap-3 text-sm" aria-label={current ? t("aaEdit") : t("aaNew")}>
    {sent ? <p className="rounded-lg bg-amber-50 p-2 text-amber-900">{t("aaOnlyDraftArea")}</p> : <>
      <label className="font-semibold">{t("aaArea")}
        <select className={`${field} mt-1`} value={areaKind} onChange={(e) => setAreaKind(e.target.value as AlertArea["kind"])}>
          <option value="RADIUS">{t("aaRadius")}</option><option value="WARD">{t("aaWard")}</option><option value="POLYGON">{t("aaPolygon")}</option></select></label>
      {areaKind === "RADIUS" && <>
        <AreaPicker mode="point" points={centre} radiusM={Number(radius) || undefined} onChange={(pts) => { const at = pts[0]; if (at) { setLon(String(at[0])); setLat(String(at[1])); } }} />
        <div className="grid grid-cols-3 gap-2">
          <label className="font-semibold">{t("aaLat")}<input className={`${field} mt-1`} inputMode="decimal" value={lat} onChange={(e) => setLat(e.target.value)} /></label>
          <label className="font-semibold">{t("aaLon")}<input className={`${field} mt-1`} inputMode="decimal" value={lon} onChange={(e) => setLon(e.target.value)} /></label>
          <label className="font-semibold">{t("aaRadiusM")}<input className={`${field} mt-1`} inputMode="numeric" value={radius} onChange={(e) => setRadius(e.target.value)} /></label></div></>}
      {areaKind === "WARD" && <label className="font-semibold">{t("aaWardCode")}
        {wardOptions.length > 0 ? <select className={`${field} mt-1`} value={ward} onChange={(e) => setWard(e.target.value)}><option value="" />{wardOptions.map((w) => <option key={w}>{w}</option>)}</select> : <input className={`${field} mt-1`} value={ward} onChange={(e) => setWard(e.target.value)} />}
        {limited.length > 0 && <span className="mt-1 block text-xs font-normal text-ink-muted">{t("aaLimitedWards", { wards: limited.join(", ") })}</span>}</label>}
      {areaKind === "POLYGON" && <>
        <AreaPicker mode="polygon" points={corners} onChange={(pts) => setPolygon(pts.map((p) => `${p[0]}, ${p[1]}`).join("\n"))} />
        <details className="text-xs"><summary className="cursor-pointer font-semibold text-brand-700">{t("aaTypeCoords")}</summary>
          <label className="mt-1 block font-semibold">{t("aaPolygonHelp")}<textarea className={`${field} mt-1 font-mono`} rows={4} value={polygon} onChange={(e) => setPolygon(e.target.value)} placeholder={"85.31, 27.70\n85.33, 27.70\n85.32, 27.72"} /></label></details></>}
    </>}
    <div className="grid gap-2 sm:grid-cols-2">
      <label className="font-semibold">{t("aaHeadlineEn")}<input className={`${field} mt-1`} maxLength={160} value={en.headline} onChange={(e) => setEn({ ...en, headline: e.target.value })} /></label>
      <label className="font-semibold">{t("aaHeadlineNe")}<input lang="ne" className={`${field} mt-1`} maxLength={160} value={ne.headline} onChange={(e) => setNe({ ...ne, headline: e.target.value })} /></label>
      <label className="font-semibold">{t("aaBodyEn")}<textarea className={`${field} mt-1`} rows={3} maxLength={1000} value={en.body} onChange={(e) => setEn({ ...en, body: e.target.value })} /></label>
      <label className="font-semibold">{t("aaBodyNe")}<textarea lang="ne" className={`${field} mt-1`} rows={3} maxLength={1000} value={ne.body} onChange={(e) => setNe({ ...ne, body: e.target.value })} /></label>
    </div>
    <div className="grid grid-cols-3 gap-2">
      <label className="font-semibold">{t("aaCategory")}<select className={`${field} mt-1`} value={category} onChange={(e) => setCategory(e.target.value as CapCategory)}>{CATEGORIES.map((c) => <option key={c}>{c}</option>)}</select></label>
      <label className="font-semibold">{t("aaSeverity")}<select className={`${field} mt-1`} value={severity} onChange={(e) => setSeverity(e.target.value as CapSeverity)}>{SEVERITIES.map((c) => <option key={c}>{c}</option>)}</select></label>
      <label className="font-semibold">{t("aaUrgency")}<select className={`${field} mt-1`} value={urgency} onChange={(e) => setUrgency(e.target.value as CapUrgency)}>{URGENCIES.map((c) => <option key={c}>{c}</option>)}</select></label>
    </div>
    <div className="grid gap-2 sm:grid-cols-2">
      <label className="font-semibold">{t("aaExpires")}<input type="datetime-local" className={`${field} mt-1`} value={expires} onChange={(e) => setExpires(e.target.value)} /></label>
      {!sent && <label className="font-semibold">{t("aaSendAt")}<input type="datetime-local" className={`${field} mt-1`} value={sendAt} onChange={(e) => setSendAt(e.target.value)} /></label>}
    </div>
    {sent && <label className="flex items-center gap-2 font-semibold"><input type="checkbox" checked={notifyAgain} onChange={(e) => setNotifyAgain(e.target.checked)} />{t("aaNotifyAgain")}</label>}
    {preview && <div role="region" aria-label={t("aaPreview")} className="rounded-lg bg-slate-50 p-3 ring-1 ring-line">
      <p className="font-semibold">{t("aaReach", { n: preview.reach.people, p: preview.reach.people_with_push, o: preview.reach.official_alerts_off })}</p>
      <details className="mt-1"><summary className="cursor-pointer text-xs font-semibold text-brand-700">{t("aaCapXml")} · {preview.identifier}</summary><pre className="mt-1 max-h-48 overflow-auto whitespace-pre-wrap break-all text-[11px]">{preview.cap_xml}</pre></details>
    </div>}
    {message && <p role={message.ok ? "status" : "alert"} className={`font-semibold ${message.ok ? "text-status-open" : "text-status-closed"}`}>{message.text}</p>}
    <div className="flex flex-wrap gap-2">
      <Button variant="secondary" disabled={!ready} busy={busy} onClick={() => void showPreview()}>{t("aaPreview")}</Button>
      <Button variant="secondary" disabled={!ready} busy={busy} onClick={() => void save()}>{sent ? t("aaSaveChanges") : t("aaSaveDraft")}</Button>
      {!sent && <Button disabled={!ready} busy={busy} onClick={() => void send()}>{sendAt ? t("aaSchedule") : t("aaSendNow")}</Button>}
      {onClose && <Button variant="ghost" onClick={onClose}>×</Button>}
    </div>
    {current && (current.status === "SENT" || current.status === "SCHEDULED") && <div className="flex flex-wrap items-end gap-2 border-t border-line pt-3">
      <label className="min-w-48 flex-1 font-semibold">{t("aaEndReason")}<input className={`${field} mt-1`} value={endReason} onChange={(e) => setEndReason(e.target.value)} /></label>
      <Button variant="danger" disabled={endReason.trim().length < 3} busy={busy} onClick={() => void end()}>{t("aaEnd")}</Button>
    </div>}
  </form>;
}
