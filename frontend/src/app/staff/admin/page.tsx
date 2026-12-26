"use client";

import Link from "next/link";
import { Activity, Database, Eye, Landmark, ScrollText, Settings, SlidersHorizontal, UsersRound, Building2 } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { whoAmI } from "@/lib/api/alerts";
import { isDemoData } from "@/lib/api/client";
import { useT, type WordKey } from "@/lib/i18n";

const ADMIN_ITEMS: Array<{ href: string; title: WordKey; text: WordKey; icon: typeof Activity }> = [
  { href: "/staff/admin/staff", title: "admStaff", text: "admStaffText", icon: UsersRound },
  { href: "/staff/admin/offices", title: "admOffices", text: "admOfficesText", icon: Building2 },
  { href: "/staff/admin/rules", title: "admRules", text: "admRulesText", icon: SlidersHorizontal },
  { href: "/staff/admin/audit", title: "admAudit", text: "admAuditText", icon: ScrollText },
];
const ITEMS: Array<{ href: string; title: WordKey; text: WordKey; icon: typeof Activity }> = [
  { href: "/staff/admin/system-health", title: "adminHealth", text: "adminHealthText", icon: Activity },
  { href: "/staff/admin/data-sources", title: "adminSources", text: "adminSourcesText", icon: Database },
  { href: "/staff/admin/settings", title: "adminSettings", text: "adminSettingsText", icon: Settings },
  { href: "/staff/observations", title: "adminObservations", text: "adminObservationsText", icon: Eye },
  { href: "/staff/infrastructure", title: "adminInfra", text: "adminInfraText", icon: Landmark },
];

export default function AdminPage() {
  const { t } = useT();
  const me = useQuery({ queryKey: ["staff-me-admin"], queryFn: whoAmI, enabled: !isDemoData, retry: false, staleTime: 60_000 });
  const items = me.data?.role === "SYSTEM_ADMIN" || isDemoData ? [...ADMIN_ITEMS, ...ITEMS] : ITEMS;
  return <div className="h-full overflow-y-auto bg-canvas p-4 text-ink md:p-6"><div className="mx-auto flex max-w-4xl flex-col gap-4">
    <div><h1 className="text-xl font-bold">{t("adminTitle")}</h1><p className="mt-1 text-sm text-ink-muted">{t("adminHelp")}</p></div>
    <ul className="grid gap-3 sm:grid-cols-2">{items.map(({ href, title, text, icon: Icon }) => <li key={href}><Link href={href} className="flex h-full items-start gap-3 rounded-2xl bg-white p-4 ring-1 ring-line hover:ring-brand-500"><span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand-600"><Icon size={20} aria-hidden /></span><span><strong className="block text-sm">{t(title)}</strong><span className="text-sm text-ink-muted">{t(text)}</span></span></Link></li>)}</ul>
  </div></div>;
}
