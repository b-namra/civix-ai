"use client";

import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { whoAmI } from "@/lib/api/alerts";
import { isDemoData } from "@/lib/api/client";
import { EmptyState } from "@/components/ui/kit";
import { useT } from "@/lib/i18n";

export const field = "w-full min-h-10 rounded-lg border border-line bg-white px-3 py-2 text-sm text-ink";

/** Admin pages are for system administrators only; the server refuses everyone else too. */
export function AdminPage({ title, help, children }: { title: string; help?: string; children: ReactNode }) {
  const { t } = useT();
  const me = useQuery({ queryKey: ["staff-me-admin"], queryFn: whoAmI, enabled: !isDemoData, retry: false, staleTime: 60_000 });
  const allowed = isDemoData || me.data?.role === "SYSTEM_ADMIN";
  return <div className="h-full overflow-y-auto bg-canvas p-4 text-ink md:p-6"><div className="mx-auto flex max-w-5xl flex-col gap-4">
    <div><h1 className="text-xl font-bold">{title}</h1>{help && <p className="mt-1 text-sm text-ink-muted">{help}</p>}</div>
    {me.isPending && !isDemoData ? <p className="text-sm text-ink-muted">{t("loadingDots")}</p> : allowed ? children : <EmptyState title={t("admOnly")} />}
  </div></div>;
}
