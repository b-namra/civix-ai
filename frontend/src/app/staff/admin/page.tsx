import Link from "next/link";
import { Activity, Database, Eye, Landmark, Settings } from "lucide-react";

const ITEMS = [
  { href: "/staff/admin/system-health", title: "System health", text: "Is the data flowing? Sources, freshness and failures.", icon: Activity },
  { href: "/staff/admin/data-sources", title: "Data sources", text: "Where each layer of data comes from.", icon: Database },
  { href: "/staff/admin/settings", title: "Settings", text: "How this dashboard behaves.", icon: Settings },
  { href: "/staff/observations", title: "Observations", text: "Every report and sensor reading that came in.", icon: Eye },
  { href: "/staff/infrastructure", title: "Infrastructure", text: "Facilities the map knows about.", icon: Landmark },
];

export default function AdminPage() {
  return <div className="h-full overflow-y-auto bg-canvas p-4 text-ink md:p-6"><div className="mx-auto flex max-w-4xl flex-col gap-4">
    <div><h1 className="text-xl font-bold">Admin</h1><p className="mt-1 text-sm text-ink-muted">System and data pages for administrators.</p></div>
    <ul className="grid gap-3 sm:grid-cols-2">{ITEMS.map(({ href, title, text, icon: Icon }) => <li key={href}><Link href={href} className="flex h-full items-start gap-3 rounded-2xl bg-white p-4 ring-1 ring-line hover:ring-brand-500"><span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand-600"><Icon size={20} aria-hidden /></span><span><strong className="block text-sm">{title}</strong><span className="text-sm text-ink-muted">{text}</span></span></Link></li>)}</ul>
  </div></div>;
}
