"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { Activity, AlertTriangle, BarChart3, Bell, Building2, ChevronDown, CloudRain, Database, Droplets, Gauge, LayoutDashboard, Map, Menu, Navigation, RadioTower, Search, Settings, ShieldAlert, TrafficCone, X } from "lucide-react";
import { useWorkspace } from "@/app/providers";
import { CommandPalette } from "@/components/shell/command-palette";
import { FreshnessBadge } from "@/components/ui/badges";

const primary = [
  ["Command Center", "/", LayoutDashboard], ["Live Map", "/map", Map], ["Safe Route", "/route", Navigation], ["Incidents", "/incidents", AlertTriangle], ["Observations", "/observations", RadioTower], ["Infrastructure", "/infrastructure", Building2], ["Weather", "/weather", CloudRain], ["Hydrology", "/hydrology", Droplets], ["Hazards", "/hazards", ShieldAlert], ["Traffic", "/traffic", TrafficCone], ["Analytics", "/analytics", BarChart3],
] as const;
const secondary = [["Data Sources", "/data-sources", Database], ["System Health", "/system-health", Activity], ["Settings", "/settings", Settings]] as const;

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { setCommandOpen } = useWorkspace();
  const [collapsed, setCollapsed] = useState(false);
  useEffect(() => {
    const handler = (event: KeyboardEvent) => { if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") { event.preventDefault(); setCommandOpen(true); } };
    window.addEventListener("keydown", handler); return () => window.removeEventListener("keydown", handler);
  }, [setCommandOpen]);
  const nav = (items: typeof primary | typeof secondary) => items.map(([label, href, Icon]) => {
    const active = href === "/" ? pathname === "/" : pathname.startsWith(href);
    return <Link key={href} href={href} title={collapsed ? label : undefined} className={`group flex h-9 items-center gap-3 border-l-2 px-3 text-[11px] font-semibold uppercase tracking-[.05em] transition ${active ? "border-cyan-400 bg-cyan-400/[.08] text-cyan-100" : "border-transparent text-slate-500 hover:bg-white/[.03] hover:text-slate-200"}`}><Icon size={15} className="shrink-0" /><span className={collapsed ? "hidden" : "truncate"}>{label}</span></Link>;
  });
  return <div className="flex h-dvh min-h-[640px] flex-col bg-[#070a0d]">
    <header className="z-40 flex h-12 shrink-0 items-center border-b border-slate-800 bg-[#090d11]">
      <div className={`flex h-full items-center border-r border-slate-800 px-3 transition-all ${collapsed ? "w-[58px] justify-center" : "w-[206px]"}`}>
        <div className="relative flex size-7 items-center justify-center border border-cyan-400/40 bg-cyan-400/10 text-cyan-300"><Gauge size={16} /><span className="absolute -right-0.5 -top-0.5 size-1.5 bg-cyan-300" /></div>
        {!collapsed && <div className="ml-2.5 leading-none"><div className="text-[13px] font-black tracking-[.16em]">CIVIX AI</div><div className="mt-1 text-[8px] uppercase tracking-[.17em] text-slate-600">Urban intelligence</div></div>}
      </div>
      <button className="ml-3 flex h-8 items-center gap-2 border border-slate-800 bg-slate-900/50 px-2.5 text-[11px] text-slate-300 hover:border-slate-700" aria-label="Change workspace"><span className="size-1.5 bg-emerald-400" />Kathmandu Valley <ChevronDown size={12} /></button>
      <nav className="ml-5 hidden h-full items-center gap-5 text-[10px] font-semibold uppercase tracking-[.1em] text-slate-500 xl:flex">
        {[["Overview", "/"], ["Incidents", "/incidents"], ["Map", "/map"], ["Infrastructure", "/infrastructure"], ["Intelligence", "/hazards"], ["Analytics", "/analytics"]].map(([label, href]) => <Link key={href} href={href} className={pathname === href ? "text-cyan-300" : "hover:text-slate-200"}>{label}</Link>)}
      </nav>
      <div className="ml-auto flex h-full items-center gap-3 px-3">
        <button onClick={() => setCommandOpen(true)} className="hidden h-8 w-48 items-center gap-2 border border-slate-800 bg-black/30 px-2.5 text-left text-[11px] text-slate-600 hover:border-slate-700 md:flex"><Search size={13} />Search command…<kbd className="ml-auto text-[9px]">⌘K</kbd></button>
        <FreshnessBadge state="live" label="Updated 47s ago" />
        <span className="hidden items-center gap-1.5 text-[10px] font-bold uppercase tracking-wider text-emerald-300 lg:flex"><span className="size-1.5 rounded-full bg-emerald-400" />Systems nominal</span>
        <button className="relative text-slate-500 hover:text-slate-200" aria-label="Notifications"><Bell size={16} /><span className="absolute -right-1 -top-1 size-1.5 bg-amber-400" /></button>
        <button className="flex size-7 items-center justify-center border border-slate-700 bg-slate-800 text-[9px] font-bold text-slate-300" aria-label="User profile">OP</button>
      </div>
    </header>
    <div className="flex min-h-0 flex-1">
      <aside className={`hidden shrink-0 flex-col border-r border-slate-800 bg-[#090d11] transition-all md:flex ${collapsed ? "w-[58px]" : "w-[206px]"}`}>
        <button onClick={() => setCollapsed(!collapsed)} className="flex h-10 items-center gap-3 border-b border-slate-800 px-4 text-slate-500 hover:text-slate-200" aria-label={collapsed ? "Expand navigation" : "Collapse navigation"}>{collapsed ? <Menu size={15} /> : <><X size={14} /><span className="text-[9px] font-bold uppercase tracking-widest">Collapse</span></>}</button>
        <div className="py-2">{nav(primary)}</div>
        <div className="mt-auto border-t border-slate-800 py-2">{nav(secondary)}</div>
        {!collapsed && <div className="border-t border-slate-800 px-3 py-3 text-[9px] uppercase tracking-wider text-slate-700">Node KTM-OPS-01 · v0.1</div>}
      </aside>
      <main className="min-w-0 flex-1 overflow-hidden">{children}</main>
    </div>
    <CommandPalette />
  </div>;
}
