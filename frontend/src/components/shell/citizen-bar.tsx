"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Bell, MapPinned, Route } from "lucide-react";
import { LangToggle } from "@/components/ui/lang-toggle";
import { useT } from "@/lib/i18n";

/** The top bar of the public screens (map, alerts): brand, where you are, language. */
export function CitizenBar() {
  const { t } = useT();
  const path = usePathname();
  const item = (href: string, label: string, Icon: typeof Bell) => <Link href={href} aria-current={path.startsWith(href) ? "page" : undefined}
    className={`flex h-10 items-center gap-1.5 rounded-full px-3 text-sm font-semibold ${path.startsWith(href) ? "bg-brand-50 text-brand-700" : "text-ink-muted hover:bg-slate-100"}`}><Icon size={17} /><span className="hidden sm:inline">{label}</span></Link>;
  return <header className="flex h-14 shrink-0 items-center gap-2 border-b border-line bg-white px-3 md:px-5">
    <Link href="/route" className="mr-1 flex items-center gap-2 text-brand-700"><span className="flex h-8 w-8 items-center justify-center rounded-lg bg-brand-600 text-white"><MapPinned size={18} /></span><strong className="text-lg tracking-tight">Civix</strong></Link>
    <nav aria-label="Citizen navigation" className="flex gap-1">{item("/route", t("map"), Route)}{item("/alerts", t("alerts"), Bell)}</nav>
    <LangToggle className="ml-auto" />
  </header>;
}
