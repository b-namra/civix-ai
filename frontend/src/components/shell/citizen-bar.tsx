"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Bell, Globe2, MapPinned, Route } from "lucide-react";
import { LangToggle } from "@/components/ui/lang-toggle";
import { useT } from "@/lib/i18n";

/** The top bar of the public screens (map, alerts): brand, where you are, language. */
export function CitizenBar() {
  const { t } = useT();
  const path = usePathname();
  const item = (href: string, label: string, Icon: typeof Bell) => <Link href={href} aria-current={(href === "/overview" ? path === "/" || path.startsWith("/overview") : path.startsWith(href)) ? "page" : undefined}
    className={`flex h-10 items-center gap-1.5 rounded-full px-3 text-sm font-semibold ${(href === "/overview" ? path === "/" || path.startsWith("/overview") : path.startsWith(href)) ? "bg-brand-50 text-brand-700" : "text-ink-muted hover:bg-slate-100"}`}><Icon size={17} /><span className="hidden sm:inline">{label}</span></Link>;
  return <header className="flex h-14 shrink-0 items-center gap-2 border-b border-line bg-white px-3 md:px-5">
    <Link href="/" className="mr-1 flex items-center gap-2 text-brand-700"><span className="flex h-8 w-8 items-center justify-center rounded-lg bg-brand-600 text-white"><MapPinned size={18} /></span><strong className="text-lg tracking-tight">Civix</strong></Link>
    <nav aria-label="Citizen navigation" className="flex gap-1">{item("/overview", t("overview"), Globe2)}{item("/route", t("map"), Route)}{item("/alerts", t("alerts"), Bell)}</nav>
    <Link href="/command" className="ml-auto hidden h-10 items-center rounded-full px-3 text-xs font-semibold text-ink-muted hover:bg-slate-100 md:flex">Staff</Link>
    <LangToggle />
  </header>;
}
