"use client";

import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";

export type SnapName = "peek" | "half" | "full";
const FRACTIONS: Record<SnapName, number> = { peek: 0.3, half: 0.55, full: 0.92 };
const ORDER: SnapName[] = ["peek", "half", "full"];

interface SheetProps {
  desktop: boolean;
  dark: boolean;
  label: string;
  snap: SnapName;
  onSnapChange: (snap: SnapName) => void;
  /** Reports how much of the map the sheet or panel covers. */
  onInset: (inset: { bottom: number; left: number }) => void;
  header?: ReactNode;
  children: ReactNode;
}

/**
 * On a phone, a bottom sheet you can drag between three heights. On a desktop
 * it becomes a fixed side panel on the left, and the drag handle goes away.
 */
export function Sheet({ desktop, dark, label, snap, onSnapChange, onInset, header, children }: SheetProps) {
  const ref = useRef<HTMLElement>(null);
  const [viewport, setViewport] = useState(800);
  const [drag, setDrag] = useState<number | null>(null);
  const start = useRef<{ y: number; height: number; t: number } | null>(null);

  useLayoutEffect(() => {
    const measure = () => setViewport(ref.current?.parentElement?.clientHeight || window.innerHeight);
    measure();
    window.addEventListener("resize", measure);
    return () => window.removeEventListener("resize", measure);
  }, []);

  const height = drag ?? Math.round(viewport * FRACTIONS[snap]);
  useEffect(() => {
    if (desktop) onInset({ bottom: 0, left: (ref.current?.offsetWidth ?? 400) + 16 });
    else if (drag === null) onInset({ bottom: height, left: 0 });
  }, [desktop, height, drag, onInset]);

  const onDown = useCallback((event: React.PointerEvent) => {
    start.current = { y: event.clientY, height, t: event.timeStamp };
    (event.target as HTMLElement).setPointerCapture?.(event.pointerId);
  }, [height]);
  const onMove = useCallback((event: React.PointerEvent) => {
    if (!start.current) return;
    const next = start.current.height + (start.current.y - event.clientY);
    setDrag(Math.max(viewport * 0.18, Math.min(viewport * 0.95, next)));
  }, [viewport]);
  const onUp = useCallback((event: React.PointerEvent) => {
    const from = start.current;
    start.current = null;
    if (!from) return;
    const moved = from.y - event.clientY;
    const speed = moved / Math.max(1, event.timeStamp - from.t);
    const current = drag ?? from.height;
    setDrag(null);
    if (Math.abs(moved) < 6) return;
    // A quick flick moves one step; a slow drag goes to the nearest height.
    let target: SnapName;
    if (Math.abs(speed) > 0.5) {
      const i = ORDER.indexOf(snap) + (speed > 0 ? 1 : -1);
      target = ORDER[Math.max(0, Math.min(ORDER.length - 1, i))];
    } else {
      target = ORDER.reduce((best, name) => (Math.abs(viewport * FRACTIONS[name] - current) < Math.abs(viewport * FRACTIONS[best] - current) ? name : best), snap);
    }
    onSnapChange(target);
  }, [drag, onSnapChange, snap, viewport]);

  const surface = dark ? "bg-slate-900 text-slate-100" : "bg-white text-slate-900";
  if (desktop) {
    return <aside ref={ref} aria-label={label} className={`absolute left-4 top-4 z-20 flex max-h-[calc(100%-2rem)] w-[400px] flex-col overflow-hidden rounded-2xl shadow-2xl ${surface}`}>
      {header && <div className="shrink-0 px-5 pt-5">{header}</div>}
      <div className="min-h-0 flex-1 overflow-y-auto px-5 pb-5 pt-3">{children}</div>
    </aside>;
  }
  const next = ORDER[(ORDER.indexOf(snap) + 1) % ORDER.length];
  return <section ref={ref} aria-label={label} style={{ height }} className={`absolute inset-x-0 bottom-0 z-20 flex flex-col rounded-t-3xl shadow-[0_-8px_30px_rgba(0,0,0,0.18)] ${drag === null ? "transition-[height] duration-300 ease-out" : ""} ${surface}`}>
    <div className="shrink-0 touch-none select-none px-4 pt-2" onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={onUp}>
      <button type="button" aria-label={snap === "full" ? "Make the panel smaller" : "Make the panel bigger"} onClick={() => onSnapChange(next)} className="mx-auto flex h-6 w-16 items-center justify-center">
        <span className={`block h-1.5 w-10 rounded-full ${dark ? "bg-slate-600" : "bg-slate-300"}`} />
      </button>
      {header}
    </div>
    <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 pb-[max(1rem,env(safe-area-inset-bottom))] pt-2">{children}</div>
  </section>;
}
