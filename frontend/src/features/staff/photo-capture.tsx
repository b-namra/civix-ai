"use client";

import { useState } from "react";
import { Download } from "lucide-react";
import { captureWord, stampedCopy, stampFromView, stampLines, type CaptureView } from "@/lib/api/capture";
import type { Lang } from "@/lib/i18n";

/** The stamp lines for a staff photo: only for photos taken in the app (an upload's details are unknown). */
export const staffStamp = (capture: CaptureView | null | undefined, lang: Lang): string[] | undefined =>
  capture?.source === "in_app" ? stampLines(stampFromView(capture), lang) : undefined;

/** How the photo was taken, the checks worth a second look, and a stamped copy to download. */
export function PhotoCaptureMeta({ capture, url, lang, name }: { capture: CaptureView | null | undefined; url: string | null; lang: Lang; name: string }) {
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const inApp = capture?.source === "in_app";
  const checks = capture?.checks;
  const download = async () => {
    if (!url) return;
    setBusy(true); setFailed(false);
    try {
      const lines = [...(staffStamp(capture, lang) ?? []), inApp ? captureWord("recorded", lang) : captureWord("uploaded", lang)];
      const blob = await stampedCopy(url, lines);
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = `${name}-stamped.jpg`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
    } catch { setFailed(true); } finally { setBusy(false); }
  };
  return <div className="photo-capture-meta" data-testid="photo-capture-meta" data-source={capture?.source ?? "upload"}>
    <span className={`photo-capture-badge ${inApp ? "is-app" : "is-upload"}`} data-testid="photo-capture-badge">{captureWord(inApp ? "takenInApp" : "uploaded", lang)}</span>
    {inApp && <small>{captureWord("recorded", lang)}</small>}
    {checks?.far_from_pin && <span role="alert" className="photo-capture-warn" data-testid="photo-far-warning">{captureWord("far", lang, { m: Math.round(checks.distance_m ?? 0) })}</span>}
    {checks?.time_check === "mismatch" && <span className="photo-capture-warn" data-testid="photo-time-warning">{captureWord("timeOff", lang)}</span>}
    {checks?.time_check === "sent_later" && <small data-testid="photo-sent-later">{captureWord("sentLater", lang)}</small>}
    {url && <button type="button" className="photo-capture-download" onClick={() => void download()} disabled={busy} data-testid="photo-download-stamped"><Download size={14} aria-hidden /> {captureWord("download", lang)}</button>}
    {failed && <small role="alert">{lang === "ne" ? "डाउनलोड हुन सकेन।" : "The copy could not be made."}</small>}
  </div>;
}
