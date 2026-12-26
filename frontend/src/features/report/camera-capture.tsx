"use client";

/* eslint-disable @next/next/no-img-element -- a local preview of the photo just taken */
import { useEffect, useRef, useState } from "react";
import { Camera, Check, ImageIcon, RotateCcw, X } from "lucide-react";
import { Button } from "@/components/ui/kit";
import { captureWord, freshFix, isoWithOffset, stampLines, type Fix, type PhotoCapture } from "@/lib/api/capture";
import type { Lang } from "@/lib/i18n";

const WORDS = {
  title: { en: "Take photo", ne: "फोटो खिच्नुहोस्" },
  starting: { en: "Starting the camera…", ne: "क्यामेरा खुल्दैछ…" },
  shutter: { en: "Take the photo", ne: "फोटो खिच्नुहोस्" },
  retake: { en: "Retake", ne: "फेरि खिच्नुहोस्" },
  use: { en: "Use photo", ne: "यो फोटो प्रयोग गर्नुहोस्" },
  locating: { en: "Recording the location…", ne: "स्थान रेकर्ड गर्दै…" },
  denied: { en: "Camera permission was refused. Allow the camera for this site in your browser settings, or choose a photo from your gallery.", ne: "क्यामेरा अनुमति दिइएन। ब्राउजर सेटिङमा यो साइटलाई क्यामेरा अनुमति दिनुहोस्, वा ग्यालरीबाट फोटो छान्नुहोस्।" },
  none: { en: "No camera was found on this device. Choose a photo from your gallery instead.", ne: "यो उपकरणमा क्यामेरा भेटिएन। बरु ग्यालरीबाट फोटो छान्नुहोस्।" },
  failed: { en: "The camera could not be started. Choose a photo from your gallery instead.", ne: "क्यामेरा सुरु हुन सकेन। बरु ग्यालरीबाट फोटो छान्नुहोस्।" },
  gallery: { en: "Choose from gallery", ne: "ग्यालरीबाट छान्नुहोस्" },
  close: { en: "Close the camera", ne: "क्यामेरा बन्द गर्नुहोस्" },
} as const;

type Problem = "denied" | "none" | "failed";
export function cameraProblem(error: unknown): Problem {
  const name = (error as { name?: string } | null)?.name;
  if (name === "NotAllowedError" || name === "SecurityError" || name === "PermissionDeniedError") return "denied";
  if (name === "NotFoundError" || name === "DevicesNotFoundError" || name === "OverconstrainedError") return "none";
  return "failed";
}

interface Shot { file: File; url: string; capturedAt: string; fix: Fix | null | "pending" }

/** A live camera inside the page: shutter, then retake or use. Time and a fresh GPS reading are taken at the shutter. */
export function CameraCapture({ lang, onUse, onGallery, onClose }: { lang: Lang; onUse: (file: File, capture: PhotoCapture) => void; onGallery: () => void; onClose: () => void }) {
  const say = (k: keyof typeof WORDS) => WORDS[k][lang];
  const video = useRef<HTMLVideoElement>(null);
  const stream = useRef<MediaStream | null>(null);
  const [state, setState] = useState<"starting" | "live" | Problem>("starting");
  const [shot, setShot] = useState<Shot>();
  const fixPromise = useRef<Promise<Fix | null> | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        if (!navigator.mediaDevices?.getUserMedia) throw Object.assign(new Error("no camera api"), { name: "NotFoundError" });
        const s = await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: "environment" }, width: { ideal: 1920 }, height: { ideal: 1080 } }, audio: false });
        if (cancelled) { s.getTracks().forEach((t) => t.stop()); return; }
        stream.current = s;
        if (video.current) { video.current.srcObject = s; await video.current.play().catch(() => undefined); }
        setState("live");
      } catch (error) { if (!cancelled) setState(cameraProblem(error)); }
    })();
    return () => { cancelled = true; stream.current?.getTracks().forEach((t) => t.stop()); stream.current = null; };
  }, []);
  useEffect(() => () => { if (shot) URL.revokeObjectURL(shot.url); }, [shot]);

  const shutter = async () => {
    const v = video.current;
    if (!v || !v.videoWidth) return;
    // The moment of the shutter: its time, and a fresh location started now (the photo never waits for it).
    const capturedAt = isoWithOffset(new Date());
    const pending = freshFix();
    fixPromise.current = pending;
    const canvas = document.createElement("canvas");
    canvas.width = v.videoWidth; canvas.height = v.videoHeight;
    canvas.getContext("2d")?.drawImage(v, 0, 0);
    const blob = await new Promise<Blob | null>((r) => canvas.toBlob(r, "image/jpeg", 0.92));
    if (!blob) return;
    const file = new File([blob], `civix-${Date.now()}.jpg`, { type: "image/jpeg" });
    setShot({ file, url: URL.createObjectURL(blob), capturedAt, fix: "pending" });
    const fix = await pending;
    setShot((s) => (s && s.capturedAt === capturedAt ? { ...s, fix } : s));
  };
  const use = async () => {
    if (!shot) return;
    const fix = shot.fix === "pending" ? await (fixPromise.current ?? Promise.resolve(null)) : shot.fix;
    onUse(shot.file, { source: "in_app", capturedAt: shot.capturedAt, ...(fix ? { latitude: fix.latitude, longitude: fix.longitude, accuracyM: fix.accuracyM ?? undefined } : {}) });
  };

  const problem = state === "denied" || state === "none" || state === "failed" ? state : null;
  const fix = shot?.fix;
  return <div role="dialog" aria-modal="true" aria-label={say("title")} className="fixed inset-0 z-50 flex flex-col bg-black text-white">
    <div className="flex items-center justify-between p-3">
      <h2 className="text-base font-bold">{say("title")}</h2>
      <button type="button" onClick={onClose} aria-label={say("close")} className="flex h-11 w-11 items-center justify-center rounded-full bg-white/10"><X size={22} /></button>
    </div>
    <div className="relative flex min-h-0 flex-1 items-center justify-center">
      <video ref={video} playsInline muted data-testid="camera-video" className={`max-h-full max-w-full ${shot || problem ? "hidden" : ""}`} />
      {shot && <div className="relative max-h-full" data-testid="camera-preview">
        <img src={shot.url} alt="" className="max-h-[70vh] max-w-full" />
        <div className="photo-stamp" data-testid="photo-stamp">
          {fix === "pending"
            ? <><span>{stampLines({ capturedAt: shot.capturedAt }, lang)[0]}</span><span>{say("locating")}</span></>
            : stampLines({ capturedAt: shot.capturedAt, latitude: fix?.latitude, longitude: fix?.longitude, accuracyM: fix?.accuracyM }, lang).map((l, i) => <span key={i}>{l}</span>)}
        </div>
      </div>}
      {state === "starting" && !shot && <p role="status" className="absolute text-sm">{say("starting")}</p>}
      {problem && <div role="alert" data-testid="camera-problem" data-problem={problem} className="m-4 flex max-w-sm flex-col gap-3 rounded-2xl bg-white p-4 text-ink">
        <p className="text-sm font-semibold">{say(problem)}</p>
        <Button onClick={onGallery}><ImageIcon size={18} aria-hidden />{say("gallery")}</Button>
      </div>}
    </div>
    {!problem && <div className="flex items-center justify-center gap-4 p-4 pb-[max(1rem,env(safe-area-inset-bottom))]">
      {shot ? <>
        <Button variant="secondary" onClick={() => setShot(undefined)}><RotateCcw size={18} aria-hidden />{say("retake")}</Button>
        <Button onClick={() => void use()}><Check size={18} aria-hidden />{say("use")}</Button>
      </> : <button type="button" onClick={() => void shutter()} disabled={state !== "live"} aria-label={say("shutter")} className="flex h-18 w-18 items-center justify-center rounded-full border-4 border-white bg-white/20 disabled:opacity-40" style={{ width: 72, height: 72 }}><Camera size={28} /></button>}
    </div>}
    {fix === null && <p role="status" className="pb-3 text-center text-sm font-semibold text-amber-300">{captureWord("noLocation", lang)}</p>}
  </div>;
}
