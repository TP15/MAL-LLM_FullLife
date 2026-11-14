import { BookOpen, GitCommitHorizontal } from "lucide-react";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useWorkspace } from "@/hooks/useWorkspace";
import { decisionsFor, glossaryFor } from "@/lib/elements";
import { cn } from "@/lib/utils";
import { DecisionStatusChip } from "./StatusChip";

/** A design decision as a clickable chip; opens the decision in the LCO panel (UI spec §6.4, §8). */
export function DecisionChip({ id }: { id: string }) {
  const ws = useWorkspace();
  const decision = ws?.lco.decisions.find((d) => d.decision_id === id);
  const invalid = decision !== undefined && decision.status !== "active";
  return (
    <button
      type="button"
      onClick={() => ws?.openLco("decisions", id)}
      title={decision ? `${decision.summary}${invalid ? ` (${decision.status})` : ""}` : id}
      className={cn(
        "inline-flex items-center gap-1 rounded-md border px-1.5 py-0 text-xs font-mono align-baseline",
        invalid ? "border-error/40 text-error line-through" : "border-primary/40 text-primary hover:bg-primary/10",
      )}
    >
      <GitCommitHorizontal className="h-3 w-3" aria-hidden />
      {id}
    </button>
  );
}

/** A qualified element name (Host.compromise, inst:web01, assoc:X) with glossary and decisions (§8). */
export function ElementChip({ name, className }: { name: string; className?: string }) {
  const ws = useWorkspace();
  if (!ws) return <code className={cn("font-mono text-xs", className)}>{name}</code>;
  const glossary = glossaryFor(name, ws.lco.glossary);
  const decisions = decisionsFor(name, ws.lco.decisions);
  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          onClick={() => ws.highlightElement(name)}
          className={cn(
            "inline-flex items-center rounded-md border border-border bg-surface-elevated px-1.5 py-0 font-mono text-xs hover:border-primary/50 align-baseline",
            ws.highlighted === name && "border-primary text-primary",
            className,
          )}
        >
          {name}
        </button>
      </PopoverTrigger>
      <PopoverContent className="w-96 space-y-3 text-sm">
        <div className="font-mono text-xs text-primary">{name}</div>
        {glossary ? (
          <div className="flex gap-2">
            <BookOpen className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden />
            <p>
              <span className="text-muted-foreground">{glossary.kind}: </span>
              {glossary.definition}
            </p>
          </div>
        ) : (
          <p className="text-muted-foreground">No glossary entry.</p>
        )}
        <div className="space-y-1">
          <p className="text-xs font-medium text-muted-foreground">Decisions affecting it ({decisions.length})</p>
          {decisions.map((d) => (
            <div key={d.decision_id} className="flex items-start gap-2">
              <DecisionChip id={d.decision_id} />
              <span className={cn("text-xs", d.status !== "active" && "line-through text-muted-foreground")}>{d.summary}</span>
            </div>
          ))}
        </div>
      </PopoverContent>
    </Popover>
  );
}

export function DecisionRow({ id }: { id: string }) {
  const ws = useWorkspace();
  const d = ws?.lco.decisions.find((x) => x.decision_id === id);
  if (!d) return <DecisionChip id={id} />;
  return (
    <div className="flex items-start gap-2 text-sm">
      <DecisionChip id={id} />
      <span className={cn(d.status !== "active" && "line-through text-muted-foreground")}>{d.summary}</span>
      <DecisionStatusChip status={d.status} />
    </div>
  );
}
