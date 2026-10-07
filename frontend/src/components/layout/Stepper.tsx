import { Link } from "react-router-dom";
import { Check, ChevronDown, Diamond, Lock } from "lucide-react";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { STAGE_LABEL, STAGE_NUMBER, STAGES, type LCO, type StageId } from "@/lib/types";
import { cn } from "@/lib/utils";
import { StageStatusChip } from "@/components/common/StatusChip";

export type StepKey = StageId | `gate-${StageId}` | "report";

interface Node {
  key: StepKey;
  label: string;
  route: string;
  reachable: boolean;
  reason: string;
  status: "done" | "current" | "open" | "stale";
  chip?: React.ReactNode;
}

/** Seven nodes: three stages, three gates, report (UI spec §4.2). */
export function stepperNodes(lco: LCO): Node[] {
  const nodes: Node[] = [];
  STAGES.forEach((stage, i) => {
    const status = lco.stage_status[stage];
    const previous = STAGES[i - 1];
    const reachable = !previous || lco.stage_status[previous] === "approved";
    const reason = reachable ? "" : `Gate ${i} not approved yet`;
    nodes.push({
      key: stage,
      label: `${STAGE_NUMBER[stage]} ${STAGE_LABEL[stage]}`,
      route: stage,
      reachable,
      reason: status === "stale" ? "Re-run needed: an upstream stage was reopened" : reason,
      status: status === "approved" ? "done" : status === "stale" ? "stale" : status === "not_started" ? "open" : "current",
      chip: <StageStatusChip status={reachable ? status : "locked"} />,
    });
    nodes.push({
      key: `gate-${stage}`,
      label: `Gate ${i + 1}`,
      route: `${stage}?tab=gate`,
      reachable,
      reason,
      status: status === "approved" ? "done" : status === "ready_for_gate" ? "current" : "open",
    });
  });
  const reportReachable = lco.stage_status.simulation === "approved";
  nodes.push({
    key: "report",
    label: "Report",
    route: "report",
    reachable: reportReachable,
    reason: reportReachable ? "" : "Gate 3 not approved yet",
    status: lco.artifacts.some((a) => a.kind === "analyst_report") ? "done" : "open",
  });
  return nodes;
}

export function Stepper({ lco, active }: { lco: LCO; active: StepKey }) {
  const nodes = stepperNodes(lco);
  return (
    <>
      {/* desktop */}
      <nav aria-label="Lifecycle stages" className="hidden lg:block">
        <ol className="flex items-center gap-1 overflow-x-auto py-1">
          {nodes.map((n, i) => (
            <li key={n.key} className="flex items-center gap-1">
              {i > 0 && <span className="h-px w-4 bg-border" aria-hidden />}
              <StepLink node={n} active={active === n.key} />
            </li>
          ))}
        </ol>
      </nav>
      {/* compact (< 1024 px) */}
      <div className="lg:hidden">
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="outline" size="sm" className="gap-2">
              {nodes.find((n) => n.key === active)?.label ?? "Stage"} <ChevronDown className="h-4 w-4" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent>
            {nodes.map((n) => (
              <DropdownMenuItem key={n.key} disabled={!n.reachable} asChild>
                <Link to={`../${n.route}`} relative="path">
                  {n.reachable ? null : <Lock className="mr-2 h-3 w-3" />} {n.label} {n.reason && <span className="ml-2 text-xs text-muted-foreground">{n.reason}</span>}
                </Link>
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    </>
  );
}

function StepLink({ node, active }: { node: Node; active: boolean }) {
  const isGate = node.key.startsWith("gate-");
  const content = (
    <span
      className={cn(
        "flex items-center gap-1.5 rounded-md border px-2 py-1 text-sm whitespace-nowrap",
        active ? "border-primary bg-primary/10" : "border-transparent",
        node.reachable ? "hover:bg-surface-hover" : "opacity-50 cursor-not-allowed",
        node.status === "stale" && "text-stale",
      )}
    >
      {!node.reachable ? (
        <Lock className="h-3.5 w-3.5" aria-hidden />
      ) : isGate ? (
        <Diamond className={cn("h-3.5 w-3.5", node.status === "done" ? "fill-ok text-ok" : node.status === "current" ? "text-warn" : "")} aria-hidden />
      ) : node.status === "done" ? (
        <Check className="h-3.5 w-3.5 text-ok" aria-hidden />
      ) : null}
      {node.label}
      {node.chip && <span className="hidden xl:inline">{node.chip}</span>}
      {isGate && <span className="sr-only">{node.status === "done" ? "approved" : "not approved"}</span>}
    </span>
  );
  if (!node.reachable || node.reason) {
    return (
      <Tooltip>
        <TooltipTrigger asChild>
          {node.reachable ? (
            <Link to={`../${node.route}`} relative="path" aria-current={active ? "step" : undefined}>
              {content}
            </Link>
          ) : (
            <span aria-disabled tabIndex={0}>{content}</span>
          )}
        </TooltipTrigger>
        <TooltipContent>{node.reason}</TooltipContent>
      </Tooltip>
    );
  }
  return (
    <Link to={`../${node.route}`} relative="path" aria-current={active ? "step" : undefined}>
      {content}
    </Link>
  );
}
