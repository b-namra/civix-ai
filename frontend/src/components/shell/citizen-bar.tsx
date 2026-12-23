"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Bell, ClipboardList, Globe2, MapPinned, Route, UserRound } from "lucide-react";
import { LangToggle } from "@/components/ui/lang-toggle";
import { ThemeToggle } from "@/components/ui/theme-toggle";
import { useT } from "@/lib/i18n";

/** The top bar of the public screens (map, alerts): brand, where you are, language. */
export function CitizenBar() {
  const { t } = useT();
  const path = usePathname();
  const item = (href: string, label: string, Icon: typeof Bell) => <Link href={href} aria-current={(href === "/overview" ? path === "/" || path.startsWith("/overview") : path.startsWith(href)) ? "page" : undefined}
    className={`flex h-10 items-center gap-1.5 rounded-full px-3 text-sm font-semibold ${(href === "/overview" ? path === "/" || path.startsWith("/overview") : path.startsWith(href)) ? "bg-brand-50 text-brand-700" : "text-ink-muted hover:bg-slate-100"}`}><Icon size={17} className="deco-wide" aria-hidden /><span className="hidden sm:inline">{label}</span></Link>;
  return <header className="app-header flex h-14 shrink-0 items-center gap-2 border-b border-line bg-white px-3 md:px-5">
    <Link href="/" className="app-brand mr-1 flex items-center gap-2 text-brand-700"><span className="app-logo flex h-8 w-8 items-center justify-center rounded-lg bg-brand-600 text-white"><MapPinned size={18} /></span><strong className="text-lg tracking-tight">Civix</strong></Link>
    <nav aria-label="Citizen navigation" className="flex gap-1">{item("/overview", t("overview"), Globe2)}{item("/route", t("map"), Route)}{item("/my-reports", t("myReports"), ClipboardList)}{item("/alerts", t("alerts"), Bell)}{item("/profile", t("profile"), UserRound)}</nav>
    <span className="ml-auto" />
    <ThemeToggle className="hidden sm:inline-block" />
    <LangToggle />
  </header>;
}
