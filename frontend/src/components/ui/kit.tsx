import type { ButtonHTMLAttributes, ReactNode } from "react";
import { AlertCircle, Loader2 } from "lucide-react";

/**
 * Small building blocks shared by every Civix screen, so buttons, cards and the
 * empty / loading / error states look and behave the same everywhere.
 */

const cx = (...parts: Array<string | false | null | undefined>) => parts.filter(Boolean).join(" ");

type Variant = "primary" | "secondary" | "ghost" | "danger";
type Size = "md" | "lg";

const VARIANT: Record<Variant, string> = {
  primary: "bg-brand-600 text-white hover:bg-brand-700 disabled:bg-brand-600/40",
  secondary: "bg-white text-ink ring-1 ring-line hover:bg-slate-50 disabled:text-ink-muted/60",
  ghost: "bg-transparent text-brand-700 hover:bg-brand-50 disabled:text-ink-muted/60",
  danger: "bg-status-closed text-white hover:bg-red-700 disabled:bg-status-closed/40",
};
const SIZE: Record<Size, string> = { md: "h-11 px-4 text-sm", lg: "h-14 px-5 text-base" };

export function Button({ variant = "primary", size = "md", busy, className, children, disabled, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: Size; busy?: boolean }) {
  return <button type="button" {...rest} disabled={disabled || busy}
    className={cx("inline-flex items-center justify-center gap-2 rounded-xl font-semibold transition-colors disabled:cursor-not-allowed", VARIANT[variant], SIZE[size], className)}>
    {busy && <Loader2 size={16} className="animate-spin" aria-hidden />}{children}
  </button>;
}

export function Chip({ active, children, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { active?: boolean }) {
  return <button type="button" aria-pressed={active} {...rest}
    className={cx("inline-flex h-9 shrink-0 items-center gap-1.5 rounded-full px-3 text-xs font-semibold transition-colors", active ? "bg-brand-600 text-white" : "bg-white text-ink ring-1 ring-line hover:bg-slate-50", rest.className)}>{children}</button>;
}

export function Card({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cx("rounded-card bg-white p-4 shadow-sm ring-1 ring-line", className)}>{children}</div>;
}

export function EmptyState({ icon, title, children }: { icon?: ReactNode; title: string; children?: ReactNode }) {
  return <div className="flex flex-col items-center gap-2 px-6 py-10 text-center">
    {icon && <div className="deco flex h-12 w-12 items-center justify-center rounded-full bg-brand-50 text-brand-600" aria-hidden>{icon}</div>}
    <p className="text-base font-semibold text-ink">{title}</p>
    {children && <p className="max-w-sm text-sm text-ink-muted">{children}</p>}
  </div>;
}

export function ErrorState({ title, children, onRetry }: { title: string; children?: ReactNode; onRetry?: () => void }) {
  return <div role="alert" className="flex flex-col items-center gap-2 px-6 py-8 text-center">
    <div className="flex h-12 w-12 items-center justify-center rounded-full bg-red-50 text-status-closed" aria-hidden><AlertCircle size={22} /></div>
    <p className="text-base font-semibold text-ink">{title}</p>
    {children && <p className="max-w-sm text-sm text-ink-muted">{children}</p>}
    {onRetry && <Button variant="secondary" onClick={onRetry}>Try again</Button>}
  </div>;
}

/** Placeholder rows while a list loads. */
export function LoadingRows({ rows = 4, label = "Loading" }: { rows?: number; label?: string }) {
  return <div role="status" aria-label={label} className="flex flex-col gap-2">
    {Array.from({ length: rows }, (_, i) => <div key={i} className="skeleton h-16" />)}
  </div>;
}

/** The colour of each road status, in one place for the map layer, legend and detail card. */
export const ROAD_STATUS = {
  CLOSED: { label: "Closed", color: "#d92d3a" },
  LIKELY_BLOCKED: { label: "Likely blocked", color: "#e8590c" },
  CAUTION: { label: "Caution", color: "#d19a00" },
  FLOOD: { label: "Flood-prone", color: "#1c7ed6" },
  OPEN: { label: "Open", color: "#737373" },
  UNKNOWN: { label: "No recent reports", color: "#6b7b83" },
} as const;
export type RoadStatusKey = keyof typeof ROAD_STATUS;

export { cx };
