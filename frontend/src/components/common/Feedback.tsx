import { AlertTriangle, Info, Loader2, RotateCcw, Square, XCircle, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { formatElapsed } from "@/lib/format";
import { cn } from "@/lib/utils";

const TONES: Record<string, { icon: LucideIcon; cls: string }> = {
  error: { icon: XCircle, cls: "border-error/30 bg-error/[0.07] [&>svg]:text-error" },
  warn: { icon: AlertTriangle, cls: "border-warn/30 bg-warn/[0.07] [&>svg]:text-warn" },
  info: { icon: Info, cls: "border-border bg-card [&>svg]:text-info" },
  stale: { icon: RotateCcw, cls: "border-stale/30 bg-stale/[0.07] [&>svg]:text-stale" },
};

export function Banner({ tone, title, children, actions }: { tone: keyof typeof TONES; title: string; children?: ReactNode; actions?: ReactNode }) {
  const t = TONES[tone];
  return (
    <div role={tone === "error" ? "alert" : "status"} className={cn("flex flex-wrap items-start gap-3 rounded-lg border px-4 py-3", t.cls)}>
      <t.icon className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
      <div className="flex-1 min-w-[12rem] text-sm">
        <p className="font-medium">{title}</p>
        {children && <div className="mt-1 text-muted-foreground">{children}</div>}
      </div>
      {actions && <div className="flex gap-2">{actions}</div>}
    </div>
  );
}

export function EmptyState({ children }: { children: ReactNode }) {
  return <p className="rounded-lg border border-dashed border-border px-4 py-6 text-center text-sm text-muted-foreground">{children}</p>;
}

/** Progress state for long synchronous requests: step, elapsed time, cancel (UI spec §9, §11). */
export function ProgressState({ label, elapsed, onCancel }: { label: string; elapsed: number; onCancel?: () => void }) {
  return (
    <div role="status" aria-live="polite" className="flex items-center gap-3 rounded-lg border border-border bg-card px-4 py-3 text-sm">
      <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" aria-hidden />
      <span className="flex-1">
        {label} <span className="text-muted-foreground">· {formatElapsed(elapsed)}</span>
        <span className="block text-xs text-muted-foreground">Generation can take minutes; validation and repair attempts run on the server.</span>
      </span>
      {onCancel && (
        <Button variant="outline" size="sm" onClick={onCancel}>
          <Square className="mr-1 h-3 w-3" /> Cancel
        </Button>
      )}
    </div>
  );
}

export function SectionTitle({ children, actions }: { children: ReactNode; actions?: ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-2">
      <h3 className="text-[15px] font-semibold">{children}</h3>
      {actions}
    </div>
  );
}
