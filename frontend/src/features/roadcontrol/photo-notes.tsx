"use client";

import { useEffect, useRef, useState } from "react";
import { useT } from "@/lib/i18n";

/**
 * Staff can draw on a COPY of the citizen's photo. The photo is drawn into a canvas; the
 * original file and its address are never changed or uploaded. The copy can be downloaded.
 */
export function PhotoNotes({ src }: { src: string }) {
  const { t } = useT();
  const canvas = useRef<HTMLCanvasElement>(null);
  const strokes = useRef<Array<Array<[number, number]>>>([]);
  const image = useRef<HTMLImageElement | null>(null);
  const drawing = useRef(false);
  const [failedSrc, setFailedSrc] = useState<string | null>(null);
  const failed = failedSrc === src;
  const [version, setVersion] = useState(0);

  const paint = () => {
    const c = canvas.current, img = image.current; if (!c || !img) return;
    const ctx = c.getContext("2d"); if (!ctx) return;
    ctx.drawImage(img, 0, 0, c.width, c.height);
    ctx.strokeStyle = "#ff2d2d"; ctx.lineWidth = Math.max(3, c.width / 120); ctx.lineCap = "round"; ctx.lineJoin = "round";
    for (const stroke of strokes.current) { ctx.beginPath(); stroke.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y))); ctx.stroke(); }
  };
  useEffect(() => {
    strokes.current = [];
    const img = new Image(); img.crossOrigin = "anonymous";
    img.onload = () => { image.current = img; const c = canvas.current; if (!c) return; const scale = Math.min(1, 900 / img.naturalWidth); c.width = Math.round(img.naturalWidth * scale); c.height = Math.round(img.naturalHeight * scale); paint(); };
    img.onerror = () => setFailedSrc(src);
    img.src = src;
  }, [src]);
  const at = (event: React.PointerEvent<HTMLCanvasElement>): [number, number] => { const r = event.currentTarget.getBoundingClientRect(); return [((event.clientX - r.left) / r.width) * event.currentTarget.width, ((event.clientY - r.top) / r.height) * event.currentTarget.height]; };
  const download = () => canvas.current?.toBlob((blob) => { if (!blob) { setFailedSrc(src); return; } const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = "photo-marked-copy.png"; a.click(); URL.revokeObjectURL(a.href); }, "image/png");

  return <div className="space-y-2">
    <p className="text-xs text-ink-muted">{t("rcPhotoHelp")}</p>
    {failed ? <p role="alert" className="text-xs text-status-closed">{t("rcPhotoFailed")}</p> : null}
    <canvas ref={canvas} aria-label={t("rcPhotoTitle")} className="max-h-64 w-full touch-none rounded border border-line bg-slate-100 object-contain"
      onPointerDown={(e) => { drawing.current = true; e.currentTarget.setPointerCapture(e.pointerId); strokes.current.push([at(e)]); paint(); }}
      onPointerMove={(e) => { if (!drawing.current) return; strokes.current[strokes.current.length - 1]?.push(at(e)); paint(); }}
      onPointerUp={() => { drawing.current = false; setVersion(version + 1); }} />
    <div className="flex gap-2">
      <button type="button" className="min-h-10 rounded-lg border border-line px-3 text-sm" onClick={() => { strokes.current.pop(); paint(); setVersion(version + 1); }}>{t("rcUndo")}</button>
      <button type="button" className="min-h-10 rounded-lg border border-line px-3 text-sm" onClick={() => { strokes.current = []; paint(); setVersion(version + 1); }}>{t("rcClear")}</button>
      <button type="button" className="min-h-10 rounded-lg border border-line px-3 text-sm" onClick={download}>{t("rcPhotoDownload")}</button>
    </div>
  </div>;
}
