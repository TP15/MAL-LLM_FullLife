import { useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import { DecisionChip, ElementChip } from "@/components/common/Chips";
import { EmptyState } from "@/components/common/Feedback";
import { DecisionStatusChip, Pill } from "@/components/common/StatusChip";
import { formatTime } from "@/lib/format";
import type { DesignDecision, LCO, StageId } from "@/lib/types";
import { cn } from "@/lib/utils";

export function DecisionsPanel({ lco, stage }: { lco: LCO; stage: StageId }) {
  const decisions = lco.decisions.filter((d) => d.stage === stage);
  if (!decisions.length) return <EmptyState>Decisions appear after the first generation.</EmptyState>;
  return <DecisionTable decisions={decisions} />;
}

export function DecisionTable({ decisions, focus }: { decisions: DesignDecision[]; focus?: string | null }) {
  const [open, setOpen] = useState<string | null>(focus ?? null);
  return (
    <div className="overflow-x-auto rounded-lg border border-border">
      <table className="w-full text-sm">
        <thead className="bg-card text-left text-xs text-muted-foreground">
          <tr>
            <th className="w-6" />
            <th className="px-3 py-2">ID</th>
            <th className="px-3 py-2">Summary</th>
            <th className="px-3 py-2">Status</th>
            <th className="px-3 py-2">Origin</th>
            <th className="px-3 py-2">Affected elements</th>
            <th className="px-3 py-2">Created</th>
          </tr>
        </thead>
        <tbody>
          {decisions.map((d) => {
            const expanded = open === d.decision_id;
            return [
              <tr
                key={d.decision_id}
                id={`decision-${d.decision_id}`}
                className={cn("border-t border-border align-top", d.status !== "active" && "text-muted-foreground", focus === d.decision_id && "bg-primary/5")}
              >
                <td className="pl-2 pt-2">
                  <button type="button" onClick={() => setOpen(expanded ? null : d.decision_id)} aria-expanded={expanded} aria-label={`Details of ${d.decision_id}`}>
                    {expanded ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
                  </button>
                </td>
                <td className="px-3 py-2">
                  <DecisionChip id={d.decision_id} />
                </td>
                <td className={cn("px-3 py-2", d.status !== "active" && "line-through")}>{d.summary}</td>
                <td className="px-3 py-2">
                  <DecisionStatusChip status={d.status} />
                </td>
                <td className="px-3 py-2 text-xs">{d.origin === "human_directed" ? "human-directed" : "copilot-proposed"}</td>
                <td className="px-3 py-2">
                  <div className="flex flex-wrap gap-1">
                    {d.affected_elements.map((e) => (
                      <ElementChip key={e} name={e} />
                    ))}
                  </div>
                </td>
                <td className="px-3 py-2 whitespace-nowrap text-xs text-muted-foreground">{formatTime(d.created_at)}</td>
              </tr>,
              expanded ? (
                <tr key={`${d.decision_id}-detail`} className="bg-surface-elevated">
                  <td />
                  <td colSpan={6} className="space-y-2 px-3 py-3 text-sm">
                    <p>
                      <span className="text-muted-foreground">Rationale: </span>
                      {d.rationale} {d.rationale_drafted_by_llm && <Pill>drafted by the copilot</Pill>}
                    </p>
                    {d.assumptions.length > 0 && (
                      <div>
                        <span className="text-muted-foreground">Assumptions:</span>
                        <ul className="ml-5 list-disc">
                          {d.assumptions.map((a) => (
                            <li key={a}>{a}</li>
                          ))}
                        </ul>
                      </div>
                    )}
                    <p className="text-xs text-muted-foreground">
                      Source artifact: <span className="font-mono">{d.source_artifact_id ?? "–"}</span>
                    </p>
                    {d.status === "invalidated" && (
                      <p className="text-xs text-error">
                        Invalidated by gate event {d.invalidated_by_event}: {d.invalidation_reason}
                      </p>
                    )}
                    {d.status === "superseded" && (
                      <p className="text-xs text-stale">
                        Superseded by gate event {d.superseded_by}: an earlier stage was reopened, so this decision describes outdated work. It is kept for the audit trail and no copilot sees it.
                      </p>
                    )}
                  </td>
                </tr>
              ) : null,
            ];
          })}
        </tbody>
      </table>
    </div>
  );
}
