import { Link } from "react-router-dom";
import { Lock } from "lucide-react";
import { StageStatusChip } from "@/components/common/StatusChip";
import { useWorkspace, type LcoTab } from "@/hooks/useWorkspace";
import { STAGE_LABEL, STAGE_NUMBER, STAGES, type LCO } from "@/lib/types";

const PROVENANCE: { tab: LcoTab; label: string }[] = [
  { tab: "glossary", label: "Glossary" },
  { tab: "artifacts", label: "Artifacts" },
  { tab: "digests", label: "Digests" },
  { tab: "gates", label: "Gate log" },
  { tab: "tokens", label: "Tokens" },
  { tab: "context", label: "Next context" },
];

/**
 * The LCO at a glance, next to the stage (D-064): intent, active decisions, open questions, stage status.
 * Everything else opens the full LCO in a drawer, so the workspace shows no wall of tabs.
 */
export function ContextSummary({ lco }: { lco: LCO }) {
  const ws = useWorkspace();
  const open = (tab: LcoTab, focus?: string) => ws?.openLco(tab, focus);
  const active = lco.decisions.filter((d) => d.status === "active");
  const questions = lco.open_questions.filter((q) => q.status === "open");
  return (
    <div className="space-y-6 text-[13px]">
      <div className="flex items-baseline justify-between">
        <h2 className="text-sm font-semibold">Lifecycle context</h2>
        <Link to={`/runs/${lco.run_id}/lco`} className="link text-[13px]">
          Open LCO
        </Link>
      </div>

      <section className="space-y-1.5" aria-label="User intent">
        <div className="label-quiet flex items-center gap-1">
          User intent <Lock className="h-3 w-3" aria-hidden /> <span className="font-normal">immutable</span>
        </div>
        <p className="line-clamp-4 whitespace-pre-line text-muted-foreground">{lco.user_intent.text}</p>
        <button type="button" className="link" onClick={() => open("overview")}>
          Read all
        </button>
      </section>

      <section className="space-y-1" aria-label="Active decisions">
        <div className="label-quiet pb-1">Active decisions · {active.length}</div>
        {active.slice(-4).reverse().map((d) => (
          <button
            key={d.decision_id}
            type="button"
            onClick={() => open("decisions", d.decision_id)}
            className="grid w-full grid-cols-[3.5rem_1fr] gap-2 rounded px-1 py-1 text-left hover:bg-surface-hover"
          >
            <span className="font-mono text-xs text-muted-foreground">{d.decision_id}</span>
            <span className="line-clamp-2">{d.summary}</span>
          </button>
        ))}
        {!active.length && <p className="text-muted-foreground">None yet.</p>}
        {active.length > 0 && (
          <button type="button" className="link pt-1" onClick={() => open("decisions")}>
            All decisions
          </button>
        )}
      </section>

      {questions.length > 0 && (
        <section className="space-y-1" aria-label="Open questions">
          <div className="label-quiet">Open questions · {questions.length}</div>
          <button type="button" className="link" onClick={() => open("questions")}>
            Answer them
          </button>
        </section>
      )}

      <section className="space-y-1.5" aria-label="Stages">
        <div className="label-quiet">Stages</div>
        {STAGES.map((s) => (
          <div key={s} className="flex items-center justify-between gap-2">
            <span>
              {STAGE_NUMBER[s]} {STAGE_LABEL[s]}
            </span>
            <StageStatusChip status={lco.stage_status[s]} />
          </div>
        ))}
      </section>

      <section className="space-y-1.5 border-t border-border pt-4" aria-label="Provenance">
        <div className="label-quiet">Provenance</div>
        <div className="flex flex-wrap gap-x-3.5 gap-y-1">
          {PROVENANCE.map((p) => (
            <button key={p.tab} type="button" className="link" onClick={() => open(p.tab)}>
              {p.label}
            </button>
          ))}
        </div>
      </section>
    </div>
  );
}
