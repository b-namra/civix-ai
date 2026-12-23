import { useLang } from "@/lib/i18n";
import { lt } from "@/lib/legacy-words";
import type { LucideIcon } from "lucide-react";

export function PageHeader({ eyebrow, title, description, icon: Icon, actions }: { eyebrow: string; title: string; description: string; icon: LucideIcon; actions?: React.ReactNode }) { const lang = useLang();
  return <div className="flex min-h-20 items-center border-b border-slate-800 bg-[#0a0f13] px-5 py-3"><div className="mr-3 grid size-9 place-items-center border border-cyan-500/30 bg-cyan-500/[.07] text-cyan-300"><Icon size={17} /></div><div><div className="eyebrow">{lt(lang, eyebrow)}</div><h1 className="mt-1 text-lg font-semibold tracking-tight text-slate-100">{lt(lang, title)}</h1><p className="mt-0.5 text-[11px] text-slate-600">{lt(lang, description)}</p></div>{actions && <div className="ml-auto">{actions}</div>}</div>;
}
