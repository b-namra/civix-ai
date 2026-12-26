"use client";

import { ThemeChoiceGroup } from "@/components/ui/theme-toggle";

import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { AlertTriangle, Building2, Command, CornerDownLeft, Layers3, MapPin, Search } from "lucide-react";
import { useWorkspace, type MapLayer } from "@/app/providers";
import { useCivixDataset } from "@/hooks/use-civix";

export function CommandPalette() {
  const router = useRouter();
  const { commandOpen, setCommandOpen, setSelectedIncidentId, toggleLayer } = useWorkspace();
  const { data } = useCivixDataset();
  const [query, setQuery] = useState("");
  const closePalette = () => { setCommandOpen(false); setQuery(""); };
  const actions = useMemo(() => [
    ...(data?.incidents ?? []).map((incident) => ({ label: incident.title, meta: incident.locationName, icon: AlertTriangle, run: () => { setSelectedIncidentId(incident.id); router.push("/staff/incidents"); } })),
    ...(data?.facilities ?? []).map((facility) => ({ label: facility.name, meta: facility.type, icon: Building2, run: () => router.push("/staff/infrastructure") })),
    ...[["Open observations", "/staff/observations"], ["Open live map", "/staff/map"], ["Open incidents", "/staff/incidents"], ["Open road control", "/staff/roads"]].map(([label, href]) => ({ label, meta: "Navigation", icon: MapPin, run: () => router.push(href) })),
    ...(["weather", "flood", "traffic", "boundaries"] as MapLayer[]).map((layer) => ({ label: `Toggle ${layer} layer`, meta: "Map layer", icon: Layers3, run: () => { toggleLayer(layer); router.push("/staff/map"); } })),
  ], [data, router, setSelectedIncidentId, toggleLayer]);
  const filtered = actions.filter((item) => `${item.label} ${item.meta}`.toLowerCase().includes(query.toLowerCase())).slice(0, 9);
  if (!commandOpen) return null;
  return <div className="legacy fixed inset-0 z-[100] flex justify-center bg-black/70 pt-[12vh] backdrop-blur-sm" role="dialog" aria-modal="true" aria-label="Command palette" onMouseDown={closePalette}>
    <div className="h-fit w-[min(620px,92vw)] border border-slate-700 bg-[#0c1217] shadow-2xl" onMouseDown={(e) => e.stopPropagation()}>
      <div className="flex h-12 items-center gap-3 border-b border-slate-700 px-4"><Search size={17} className="text-cyan-300" /><input autoFocus value={query} onChange={(e) => setQuery(e.target.value)} onKeyDown={(e) => { if (e.key === "Escape") closePalette(); if (e.key === "Enter" && filtered[0]) { filtered[0].run(); closePalette(); } }} className="min-w-0 flex-1 bg-transparent text-sm text-slate-100 outline-none placeholder:text-slate-600" placeholder="Search incidents, locations, infrastructure, commands…" /></div>
      <div className="max-h-[420px] overflow-y-auto p-2">
        <div className="eyebrow px-2 py-2">Suggested actions</div>
        {filtered.map((item, index) => <button key={`${item.label}-${index}`} onClick={() => { item.run(); closePalette(); }} className="flex w-full items-center gap-3 px-3 py-2.5 text-left hover:bg-cyan-400/[.07]"><item.icon size={15} className="text-slate-500" /><span className="flex-1 text-xs text-slate-200">{item.label}</span><span className="text-[10px] uppercase text-slate-600">{item.meta}</span>{index === 0 && <CornerDownLeft size={12} className="text-slate-600" />}</button>)}
        {!filtered.length && <div className="px-3 py-8 text-center text-slate-600">No matching command</div>}
      </div>
      <div className="flex flex-wrap items-center gap-3 border-t border-slate-800 px-4 py-2"><span className="eyebrow">Theme</span><ThemeChoiceGroup /></div>
      <div className="flex items-center gap-4 border-t border-slate-800 px-4 py-2 text-[9px] uppercase tracking-wider text-slate-600"><span className="flex items-center gap-1"><Command size={10} />K</span> to open <span>↑↓ navigate</span><span>esc close</span></div>
    </div>
  </div>;
}
