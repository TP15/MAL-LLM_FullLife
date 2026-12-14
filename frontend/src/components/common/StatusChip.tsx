import { AlertTriangle, Check, CircleDashed, CircleDot, Clock, Lock, Pause, RotateCcw, XCircle, type LucideIcon } from "lucide-react";
import { cn } from "@/lib/utils";
import type { EvalExperiment, StageStatus, ValidationResult } from "@/lib/types";

// Status is never shown by colour alone: every chip has an icon and a word (UI spec §3).
const STAGE: Record<StageStatus | "locked", { label: string; icon: LucideIcon; tone: string }> = {
  not_started: { label: "Not started", icon: CircleDashed, tone: "text-muted-foreground bg-muted" },
  in_progress: { label: "In progress", icon: CircleDot, tone: "text-foreground/80 bg-muted" },
  ready_for_gate: { label: "Ready for gate", icon: Clock, tone: "text-link bg-primary/15" },
  approved: { label: "Approved", icon: Check, tone: "text-ok border-ok/40 bg-ok/10" },
  stale: { label: "Stale", icon: RotateCcw, tone: "text-stale border-stale/40 bg-stale/10" },
  locked: { label: "Locked", icon: Lock, tone: "text-locked bg-muted" },
};

const chip = "inline-flex items-center gap-1 rounded px-1.5 py-px text-xs font-medium leading-5 whitespace-nowrap";

export function StageStatusChip({ status, className }: { status: StageStatus | "locked"; className?: string }) {
  const s = STAGE[status];
  return (
    <span className={cn(chip, s.tone, className)}>
      <s.icon className="h-3 w-3" aria-hidden />
      {s.label}
    </span>
  );
}

export function DecisionStatusChip({ status }: { status: "active" | "invalidated" | "superseded" }) {
  if (status === "superseded")
    return (
      <span className={cn(chip, "text-stale border-stale/40 bg-stale/10")} title="An earlier stage was reopened: the decision describes outdated work (D-039)">
        <CircleDashed className="h-3 w-3" aria-hidden /> Superseded
      </span>
    );
  return status === "active" ? (
    <span className={cn(chip, "text-ok border-ok/40 bg-ok/10")}>
      <Check className="h-3 w-3" aria-hidden /> Active
    </span>
  ) : (
    <span className={cn(chip, "text-error border-error/40 bg-error/10")}>
      <XCircle className="h-3 w-3" aria-hidden /> Invalidated
    </span>
  );
}

export function ValidationChip({ result }: { result: ValidationResult | null | undefined }) {
  if (!result) {
    return (
      <span className={cn(chip, "text-muted-foreground bg-muted")}>
        <CircleDashed className="h-3 w-3" aria-hidden /> Not validated
      </span>
    );
  }
  const errors = result.diagnostics.filter((d) => d.severity === "error").length;
  const warnings = result.diagnostics.filter((d) => d.severity === "warning").length;
  if (!result.passed) {
    return (
      <span className={cn(chip, "text-error border-error/40 bg-error/10")}>
        <XCircle className="h-3 w-3" aria-hidden /> Failed ({errors} {errors === 1 ? "error" : "errors"})
      </span>
    );
  }
  if (warnings) {
    return (
      <span className={cn(chip, "text-warn border-warn/40 bg-warn/10")}>
        <AlertTriangle className="h-3 w-3" aria-hidden /> Passed · warnings ({warnings})
      </span>
    );
  }
  return (
    <span className={cn(chip, "text-ok border-ok/40 bg-ok/10")}>
      <Check className="h-3 w-3" aria-hidden /> Passed
    </span>
  );
}

export function Pill({ children, className }: { children: React.ReactNode; className?: string }) {
  return <span className={cn(chip, "border-border text-muted-foreground", className)}>{children}</span>;
}

const EXPERIMENT: Record<EvalExperiment["status"] | "pilot", { label: string; icon: LucideIcon; tone: string }> = {
  created: { label: "Draft", icon: CircleDashed, tone: "text-muted-foreground bg-muted" },
  pilot: { label: "Pilot done", icon: CircleDashed, tone: "text-link bg-primary/10" },
  running: { label: "Running", icon: CircleDot, tone: "text-link bg-primary/15" },
  paused: { label: "Paused", icon: Pause, tone: "text-warn border-warn/40 bg-warn/10" },
  interrupted: { label: "Interrupted", icon: AlertTriangle, tone: "text-warn border-warn/40 bg-warn/10" },
  cancelled: { label: "Cancelled", icon: XCircle, tone: "text-muted-foreground bg-muted" },
  finished: { label: "Done", icon: Check, tone: "text-ok border-ok/40 bg-ok/10" },
};

/** Status of an evaluation experiment (D-075); a draft whose pilot has run says so. */
export function ExperimentStatusChip({ exp, className }: { exp: Pick<EvalExperiment, "status" | "last_start_pilot" | "pilot_units">; className?: string }) {
  const piloted = exp.status === "created" && !!exp.last_start_pilot && Object.keys(exp.pilot_units ?? {}).length > 0;
  const s = EXPERIMENT[piloted ? "pilot" : exp.status] ?? EXPERIMENT.created;
  return (
    <span className={cn(chip, s.tone, className)}>
      <s.icon className="h-3 w-3" aria-hidden />
      {s.label}
    </span>
  );
}
