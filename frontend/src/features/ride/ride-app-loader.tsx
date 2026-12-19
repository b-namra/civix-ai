"use client";

import dynamic from "next/dynamic";

/** The ride map needs the browser (WebGL, GPS, local storage), so it is never rendered on the server. */
export const RideAppLoader = dynamic(() => import("./ride-app").then((m) => m.RideApp), {
  ssr: false,
  loading: () => <div className="fixed inset-0 flex items-center justify-center bg-slate-100 text-sm text-slate-500">Loading the map…</div>,
});
