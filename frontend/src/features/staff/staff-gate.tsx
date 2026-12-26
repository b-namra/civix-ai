"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState, useSyncExternalStore, type ReactNode } from "react";
import { ShieldCheck } from "lucide-react";
import { SignInPanel } from "@/features/account/sign-in-panel";
import { isDemoData } from "@/lib/api/client";
import { officialToken } from "@/lib/api/road-updates";

const subscribe = (l: () => void) => { window.addEventListener("storage", l); window.addEventListener("civix-auth", l); return () => { window.removeEventListener("storage", l); window.removeEventListener("civix-auth", l); }; };

/**
 * Staff screens need a staff sign-in. Without one the API refuses every request, so
 * show a sign-in form instead of an error that says nothing useful. Demo data needs none.
 */
export function StaffGate({ children }: { children: ReactNode }) {
  const queries = useQueryClient();
  const token = useSyncExternalStore(subscribe, () => officialToken.get() ?? "", () => "");
  const [, bump] = useState(0);
  if (isDemoData || token) return <>{children}</>;
  return <div className="flex h-full flex-col items-center justify-center gap-4 overflow-y-auto bg-canvas p-6">
    <div className="flex max-w-md flex-col items-center gap-2 text-center"><span className="flex h-12 w-12 items-center justify-center rounded-full bg-brand-50 text-brand-600"><ShieldCheck /></span>
      <h1 className="text-xl font-bold">Municipal staff sign-in</h1>
      <p className="text-sm text-ink-muted">Incidents, observations and review tools are for signed-in municipal staff. Sign in with your staff account.</p></div>
    <SignInPanel title="Staff sign in" reason="Use your municipal staff username and password." onDone={() => { bump((n) => n + 1); void queries.invalidateQueries(); }} />
  </div>;
}
