"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, Camera, Check, Construction, Droplets, ImageIcon, LocateFixed, MapPin, Recycle, Trash2, TriangleAlert, Waves, X } from "lucide-react";
import { Button } from "@/components/ui/kit";
import { inputClass, SignInPanel } from "@/features/account/sign-in-panel";
import { nearestPlace } from "@/lib/api/places";
import { whoAmI } from "@/lib/api/alerts";
import { outsideServiceArea, photoProblem, REPORT_CATEGORIES, ReportError, submitReport, uploadReportPhoto, type ReportCategoryId, type ReportResult } from "@/lib/api/report";
import { officialToken } from "@/lib/api/road-updates";
import { captureWord, stampLines, usablePosition, type PhotoCapture } from "@/lib/api/capture";
import { CameraCapture } from "./camera-capture";
import { useWhere } from "@/hooks/use-where";
import { destinationText } from "@/lib/where";
import { useT } from "@/lib/i18n";
import type { GpsStatus } from "@/features/ride/use-geolocation";
import type { Coordinate } from "@/types/routing";

const ICONS: Record<ReportCategoryId, typeof Construction> = {
  road_damage: Construction, garbage: Trash2, illegal_dumping: Recycle, waterlogging: Waves, obstruction: TriangleAlert, other: Droplets,
};

export interface ReportPanelProps {
  dark: boolean;
  /** Where the report goes: the GPS fix or a point picked on the map. */
  at?: Coordinate;
  /** The browser's location state, so a refused or failed location is explained. */
  gpsStatus?: GpsStatus;
  onUseMyLocation: () => void;
  onPickOnMap: () => void;
  onClose: () => void;
  /** The in-app photo recorded where it was taken: put the report pin there (the person can still move it). */
  onPhotoLocation?: (at: Coordinate) => void;
  /** Called after a report is sent, so the map can show it. */
  onSent?: (result: ReportResult) => void;
}

/** The report form: category, photo, where, a few words. Needs a signed-in account. */
const PHOTO_WORDS = {
  takePhoto: { en: "Take photo", ne: "फोटो खिच्नुहोस्" },
  gallery: { en: "Choose from gallery", ne: "ग्यालरीबाट छान्नुहोस्" },
  pinFromPhoto: { en: "The pin is where the photo was taken. Move it if needed.", ne: "पिन फोटो खिचेको ठाउँमा छ। चाहिए सार्नुहोस्।" },
} as const;

export function ReportPanel({ dark, at, gpsStatus, onUseMyLocation, onPickOnMap, onClose, onPhotoLocation, onSent }: ReportPanelProps) {
  const { t, lang } = useT();
  const [stored, setToken] = useState(() => officialToken.get());
  const account = useQuery({ queryKey: ["account", stored], queryFn: whoAmI, enabled: !!stored, retry: false });
  // A token the server no longer accepts means "sign in again".
  const token = stored && !account.isError ? stored : null;
  const signedIn = !!token && account.isSuccess;
  const [category, setCategory] = useState<ReportCategoryId | null>(null);
  const [photo, setPhoto] = useState<File | null>(null);
  // The photo uploads as soon as it is chosen, so a problem shows now and Send does not wait on it.
  const [upload, setUpload] = useState<{ status: "idle" | "uploading" | "ready" | "failed"; id?: string; error?: string }>({ status: "idle" });
  const uploadRun = useRef(0);
  const [photoIssue, setPhotoIssue] = useState<string>();
  const [capture, setCapture] = useState<PhotoCapture>();
  const [cameraOpen, setCameraOpen] = useState(false);
  const gallery = useRef<HTMLInputElement>(null);
  const photoAt = capture && usablePosition(capture.latitude, capture.longitude) ? { lat: capture.latitude as number, lon: capture.longitude as number } : undefined;
  const [details, setDetails] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string>();
  const [sent, setSent] = useState<ReportResult>();
  // Where the sent report went, kept from the pin at the moment of sending.
  const [sentAt, setSentAt] = useState<Coordinate>();
  const whereNow = useWhere(at?.lat, at?.lon);
  const whereSent = useWhere(sentAt?.lat, sentAt?.lon);
  const goesTo = destinationText(whereNow.data, lang, "before");
  const wentTo = destinationText(whereSent.data, lang, "after");
  const preview = useMemo(() => (photo ? URL.createObjectURL(photo) : undefined), [photo]);
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview); }, [preview]);
  useEffect(() => { if (stored && account.isError) officialToken.clear(); }, [stored, account.isError]);

  const near = useQuery({
    queryKey: ["nearest-place", at ? `${at.lat.toFixed(4)},${at.lon.toFixed(4)}` : ""],
    queryFn: ({ signal }) => nearestPlace(at!, signal),
    enabled: !!at, retry: false, staleTime: 60_000,
  });

  const startUpload = useCallback(async (file: File) => {
    const run = ++uploadRun.current;
    setUpload({ status: "uploading" });
    try {
      const id = await uploadReportPhoto(file);
      if (run === uploadRun.current) setUpload({ status: "ready", id });
    } catch (error) {
      if (run === uploadRun.current) setUpload({ status: "failed", error: error instanceof Error ? error.message : "The photo could not be uploaded." });
    }
  }, []);
  const photoRoad = useQuery({
    queryKey: ["nearest-place", photoAt ? `${photoAt.lat.toFixed(4)},${photoAt.lon.toFixed(4)}` : ""],
    queryFn: ({ signal }) => nearestPlace(photoAt!, signal),
    enabled: !!photoAt, retry: false, staleTime: 60_000,
  });
  const choosePhoto = (file: File | null, how?: PhotoCapture) => {
    if (!file) return;
    setCapture(how ?? { source: "upload" });
    const pinAt = how && usablePosition(how.latitude, how.longitude) ? { lat: how.latitude as number, lon: how.longitude as number } : undefined;
    if (pinAt) onPhotoLocation?.(pinAt);
    const issue = photoProblem(file);
    setPhotoIssue(issue ?? undefined);
    setPhoto(issue ? null : file);
    if (issue) { uploadRun.current++; setUpload({ status: "idle" }); } else void startUpload(file);
  };
  const removePhoto = () => { uploadRun.current++; setPhoto(null); setCapture(undefined); setUpload({ status: "idle" }); };
  // What is still missing, in the order a person would fix it; null means Send is ready.
  const hint = busy ? null
    : !signedIn ? (account.isPending ? null : t("hintSignIn"))
    : !category ? t("hintChooseCategory")
    : !at ? (gpsStatus === "locating" ? t("locating") : t("hintSetLocation"))
    : upload.status === "uploading" ? t("hintPhotoUploading")
    : upload.status === "failed" ? t("hintPhotoFailed")
    : null;
  const ready = !busy && signedIn && hint === null;
  const areaWarning = !!at && outsideServiceArea(at.lat, at.lon);
  const send = async () => {
    if (!category || !at) return;
    setBusy(true); setProblem(undefined);
    try {
      const result = await submitReport({ category, latitude: at.lat, longitude: at.lon, description: details, photo, mediaAssetId: upload.id, capture });
      setSentAt(at); setSent(result); onSent?.(result);
    } catch (error) {
      if (error instanceof ReportError && error.kind === "sign_in") setToken(null);
      setProblem(error instanceof ReportError && error.code === "OUTSIDE_SERVICE_AREA" && lang === "ne" && error.messageNe ? error.messageNe : error instanceof Error ? error.message : "The report could not be sent.");
    } finally { setBusy(false); }
  };

  const muted = dark ? "text-slate-400" : "text-ink-muted";
  const header = <div className="flex items-center gap-2">
    <button type="button" onClick={onClose} aria-label={t("close")} className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full hover:bg-black/5"><ArrowLeft size={22} /></button>
    <h2 className="text-lg font-black">{t("reportTitle")}</h2>
  </div>;

  if (sent) return <div className="flex flex-col gap-3">
    {header}
    <div role="status" className="flex flex-col items-center gap-2 rounded-2xl bg-brand-50 p-6 text-center text-ink">
      <span className="flex h-12 w-12 items-center justify-center rounded-full bg-brand-600 text-white"><Check size={24} /></span>
      <p className="text-lg font-bold">{t("thanks")}</p>
      {wentTo && <p className="text-sm font-semibold" data-testid="report-sent-to">{wentTo}</p>}
      {sent.duplicate && <p className="text-sm">We already had this report.</p>}
      {sent.roadMessage && <p className="text-sm text-ink-muted">{sent.roadMessage}</p>}
      <p className="text-sm text-ink-muted">You can follow it under My reports in the Civix phone app.</p>
    </div>
    <Button size="lg" onClick={onClose}>{t("close")}</Button>
  </div>;

  if (!signedIn && !(token && account.isPending)) return <div className="flex flex-col gap-3">
    {header}
    <SignInPanel title={t("signInToReport")} reason="Reports are tied to an account so the municipality can ask you a question about it. A new account here is always a citizen account." onDone={() => setToken(officialToken.get())} />
  </div>;

  return <div className="flex flex-col gap-4">
    {header}
    <fieldset className="flex flex-col gap-2">
      <legend className="mb-2 text-sm font-bold">{t("whatHappened")}</legend>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
        {REPORT_CATEGORIES.map((c) => { const Icon = ICONS[c.id]; const on = category === c.id; return <button key={c.id} type="button" aria-pressed={on} onClick={() => setCategory(c.id)}
          className={`flex min-h-20 flex-col items-center justify-center gap-1.5 rounded-2xl p-2 text-center text-sm font-semibold ring-1 transition-colors ${on ? "bg-brand-600 text-white ring-brand-600" : dark ? "bg-slate-800 text-slate-100 ring-slate-700" : "bg-white text-ink ring-line hover:bg-slate-50"}`}>
          <Icon size={22} aria-hidden />{c[lang]}</button>; })}
      </div>
    </fieldset>

    <section aria-label={t("photo")} className="flex flex-col gap-2">
      <h3 className="text-sm font-bold">{t("photo")}</h3>
      {preview && <div className="relative overflow-hidden rounded-2xl" data-testid="report-photo">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={preview} alt="Your photo of the problem" className="max-h-56 w-full object-cover" />
        {capture?.source === "in_app" && <div className="photo-stamp" data-testid="photo-stamp">{stampLines({ capturedAt: capture.capturedAt, latitude: capture.latitude, longitude: capture.longitude, accuracyM: capture.accuracyM, roadName: photoRoad.data?.name }, lang).map((l, i) => <span key={i}>{l}</span>)}</div>}
        <button type="button" onClick={removePhoto} aria-label="Remove photo" className="absolute right-2 top-2 flex h-9 w-9 items-center justify-center rounded-full bg-black/60 text-white"><X size={18} /></button></div>}
      {capture?.source === "in_app" && !photoAt && photo && <p role="status" className="text-sm font-semibold text-amber-800">{captureWord("noLocation", lang)}</p>}
      {photoAt && at && Math.abs(at.lat - photoAt.lat) < 1e-7 && Math.abs(at.lon - photoAt.lon) < 1e-7 && <p role="status" className={`text-sm ${muted}`}>{PHOTO_WORDS.pinFromPhoto[lang]}</p>}
      <div className="grid grid-cols-2 gap-2">
        <button type="button" onClick={() => setCameraOpen(true)} className={`flex h-12 items-center justify-center gap-2 rounded-xl text-sm font-semibold ring-1 ${dark ? "bg-slate-800 ring-slate-700" : "bg-white text-ink ring-line hover:bg-slate-50"}`}>
          <Camera size={18} aria-hidden />{PHOTO_WORDS.takePhoto[lang]}</button>
        <label className={`flex h-12 cursor-pointer items-center justify-center gap-2 rounded-xl text-sm font-semibold ring-1 ${dark ? "bg-slate-800 ring-slate-700" : "bg-white text-ink ring-line hover:bg-slate-50"}`}>
          <ImageIcon size={18} aria-hidden />{PHOTO_WORDS.gallery[lang]}
          <input ref={gallery} type="file" accept="image/jpeg,image/png" className="sr-only" data-testid="gallery-input" onChange={(e) => { choosePhoto(e.target.files?.[0] ?? null); e.target.value = ""; }} />
        </label>
      </div>
      {cameraOpen && <CameraCapture lang={lang} onClose={() => setCameraOpen(false)}
        onGallery={() => { setCameraOpen(false); gallery.current?.click(); }}
        onUse={(file, how) => { setCameraOpen(false); choosePhoto(file, how); }} />}
      {upload.status === "uploading" && <p role="status" className={`text-sm font-semibold ${muted}`}>{t("photoUploading")}</p>}
      {upload.status === "ready" && <p role="status" className="text-sm font-semibold text-brand-700">{t("photoUploaded")}</p>}
      {upload.status === "failed" && <div role="alert" className="flex flex-col gap-2 rounded-xl bg-red-50 p-3 text-sm font-semibold text-status-closed">
        <p>{upload.error}</p>
        {photo && <Button variant="secondary" onClick={() => void startUpload(photo)}>{t("photoRetry")}</Button>}
      </div>}
      {photoIssue && <p role="alert" className="text-sm font-semibold text-status-closed">{photoIssue}</p>}
    </section>

    <section aria-label={t("location")} className="flex flex-col gap-2">
      <h3 className="text-sm font-bold">{t("location")}</h3>
      <p className={`flex items-center gap-1.5 text-sm ${at ? "" : muted}`}><MapPin size={16} className="shrink-0 text-brand-600" aria-hidden />
        {at ? (near.data ? `Near ${near.data.name}` : `${at.lat.toFixed(5)}, ${at.lon.toFixed(5)}`) : gpsStatus === "locating" ? t("locating") : t("movePin")}</p>
      {at && goesTo && <p role="status" data-testid="report-goes-to" className="rounded-xl bg-sky-50 px-3 py-2 text-sm font-semibold text-sky-900">{goesTo}</p>}
      {!at && (gpsStatus === "denied" || gpsStatus === "unavailable" || gpsStatus === "unsupported") && <p role="alert" className="text-sm font-semibold text-status-closed">{t(gpsStatus === "denied" ? "gpsDenied" : gpsStatus === "unsupported" ? "gpsUnsupported" : "gpsUnavailable")}</p>}
      <div className="grid grid-cols-2 gap-2">
        <Button variant="secondary" onClick={onUseMyLocation}><LocateFixed size={16} aria-hidden />{t("useMyLocation")}</Button>
        <Button variant="secondary" onClick={onPickOnMap}><MapPin size={16} aria-hidden />{t("pickOnMap")}</Button>
      </div>
    </section>

    <label className="flex flex-col gap-1 text-sm font-bold">{t("detailsOptional")}
      <textarea className={`${inputClass} min-h-20 py-2 font-normal`} maxLength={500} value={details} onChange={(e) => setDetails(e.target.value)} />
    </label>
    {areaWarning && <p role="status" id="area-warning" className="rounded-xl bg-amber-50 p-3 text-sm font-semibold text-amber-900">{t("outsideArea")}</p>}
    {problem && <p role="alert" className="rounded-xl bg-red-50 p-3 text-sm font-semibold text-status-closed">{problem}</p>}
    {hint && <p id="send-hint" role="status" className={`rounded-xl px-3 py-2 text-sm font-semibold ${dark ? "bg-slate-800 text-slate-200" : "bg-amber-50 text-amber-900"}`}>{hint}</p>}
    <Button size="lg" busy={busy} disabled={!ready} aria-describedby={hint ? "send-hint" : undefined} onClick={send}>{busy ? t("sending") : t("send")}</Button>
  </div>;
}
