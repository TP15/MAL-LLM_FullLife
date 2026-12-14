import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { AppShell, PageHeader } from "@/components/layout/AppHeader";
import { EmptyState } from "@/components/common/Feedback";
import { ExperimentStatusChip } from "@/components/common/StatusChip";
import { HeaderActions, StartPanel } from "@/components/eval/RunControls";
import { ProgressTab, since, useNow } from "@/components/eval/ProgressTab";
import { ResultsTab } from "@/components/eval/ResultsTab";
import { JudgesTab } from "@/components/eval/JudgesTab";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { evalApi } from "@/lib/api";
import { EXPERIMENT_TABS, asTab, defaultTab, unitProgress } from "@/lib/evalContext";
import { formatNumber, shortSha } from "@/lib/format";
import type { EvalExperiment } from "@/lib/types";

/**
 * One experiment (D-075): header with status, progress and the action that fits the status; three tabs
 * for the same experiment: run (start, units, log), results (tables) and judges (agreement).
 */
export default function EvalExperimentPage() {
  const { experimentId = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const status = useQuery({
    queryKey: ["eval", "status", experimentId],
    queryFn: () => evalApi.status(experimentId),
    refetchInterval: (q) => (q.state.data?.status === "running" ? 2000 : 5000),
  });
  // results need the other experiments (re-scored ER 2025 rows); same query as the unscoped list
  const all = useQuery({ queryKey: ["eval", "experiments", ""], queryFn: () => evalApi.experiments() });
  const exp = status.data;
  const now = useNow(exp?.status === "running");
  const tab = asTab(params.get("tab")) ?? defaultTab(exp?.status);
  const unit = params.get("unit") ?? "";
  const go = (next: { tab?: string; unit?: string }) => {
    const q: Record<string, string> = { tab: next.tab ?? tab };
    const u = next.unit ?? (next.tab && next.tab !== tab ? "" : unit);
    if (u) q.unit = u;
    setParams(q);
  };
  const crumb = <><Link className="hover:underline" to="/eval">Evaluation</Link> / {experimentId}</>;

  if (!exp) {
    return (
      <AppShell>
        <PageHeader crumb={crumb} title={experimentId} />
        <div className="mx-auto max-w-workspace px-6 py-6 lg:px-8">
          {status.isError ? (
            <EmptyState>Experiment {experimentId} was not found. <Link className="link" to="/eval">Back to all experiments</Link>.</EmptyState>
          ) : (
            <p className="text-sm text-muted-foreground">Loading…</p>
          )}
        </div>
      </AppShell>
    );
  }
  const p = unitProgress(exp);
  return (
    <AppShell>
      <PageHeader
        crumb={crumb}
        title={<span className="flex flex-wrap items-center gap-2.5">{exp.id} · {exp.title} <ExperimentStatusChip exp={exp} className="text-[12.5px]" /></span>}
        description={<Summary exp={exp} />}
        actions={<HeaderActions exp={exp} />}
      >
        {p.total > 0 && (
          <div className="flex flex-wrap items-center gap-x-5 gap-y-1 pb-3 text-[13px]">
            <div className="h-1.5 min-w-[12rem] max-w-md flex-1 overflow-hidden rounded bg-muted" role="progressbar" aria-label="Progress" aria-valuemin={0} aria-valuemax={p.total} aria-valuenow={p.done}>
              <div className="h-full bg-primary transition-all" style={{ width: `${(100 * p.done) / p.total}%` }} />
            </div>
            <span><strong className="font-semibold">{p.done} of {p.total}</strong> {exp.last_start_pilot ? "pilot units" : "units"}</span>
            {exp.phase && <span className="text-muted-foreground">phase {exp.phase}</span>}
            <span className="text-muted-foreground">{formatNumber(exp.tokens_used + exp.judge_tokens_used)} tokens{exp.budget.tokens ? ` of ${formatNumber(exp.budget.tokens)}` : ""}</span>
            {exp.heartbeat_at && <span className="text-muted-foreground">last activity {since(exp.heartbeat_at, now)} ago</span>}
          </div>
        )}
        <Tabs value={tab} onValueChange={(t) => go({ tab: t })}>
          <TabsList className="-mb-px">
            {EXPERIMENT_TABS.map((t) => (
              <TabsTrigger key={t} value={t} className="capitalize">{t}</TabsTrigger>
            ))}
          </TabsList>
        </Tabs>
      </PageHeader>
      <div className="mx-auto max-w-workspace px-6 py-6 lg:px-8">
        <Tabs value={tab}>
          <TabsContent value="run" className="mt-0">
            <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_21rem]">
              <div className="min-w-0">
                <ProgressTab key={exp.id} id={exp.id} unitFilter={unit} setUnitFilter={(u) => go({ unit: u })} />
              </div>
              <aside className="space-y-4 self-start">
                {exp.status !== "running" && <StartPanel key={`${exp.id}:${exp.status}`} exp={exp} />}
                <SetupCard exp={exp} />
              </aside>
            </div>
          </TabsContent>
          <TabsContent value="results" className="mt-0"><ResultsTab key={exp.id} id={exp.id} all={all.data ?? [exp]} /></TabsContent>
          <TabsContent value="judges" className="mt-0"><JudgesTab key={exp.id} id={exp.id} /></TabsContent>
        </Tabs>
      </div>
    </AppShell>
  );
}

function Summary({ exp }: { exp: EvalExperiment }) {
  const parts = [
    `${exp.cases.length === 1 ? "Case" : "Cases"} ${exp.cases.join(", ") || "–"}`,
    `${exp.conditions.length} conditions`,
    `${exp.judges.length || "no"} judges`,
  ];
  return (
    <>
      {parts.join(" · ")}
      {exp.project_id && <> · <Link className="link" to={`/?project=${encodeURIComponent(exp.project_id)}`}>runs in its project</Link></>}
    </>
  );
}

function SetupCard({ exp }: { exp: EvalExperiment }) {
  const m = exp.manifest;
  const rows: [string, ReactNode][] = [
    ["Question", exp.question],
    ["Conditions", <span key="c" className="font-mono text-xs">{exp.conditions.map((c) => c.id).join(", ")}</span>],
    ["Judges", exp.judges.join(", ") || "none"],
    ["Scorers", exp.scorers.join(", ")],
    ["Budget", exp.budget.tokens ? `${formatNumber(exp.budget.tokens)} tokens` : "none"],
  ];
  if (m) {
    rows.push(["Manifest", <span key="h" className="font-mono text-xs">{shortSha(m.hash)}</span>]);
    rows.push(["Commit", <span key="g" className="font-mono text-xs">{m.commit ? shortSha(m.commit) : "unknown"}</span>]);
    rows.push(["Models", <span key="m" className="font-mono text-xs">{Object.entries(m.generator_models).map(([p, r]) => `${p}: ${Object.values(r).join(", ")}`).join("; ")}</span>]);
    rows.push(["Judge models", <span key="j" className="font-mono text-xs">{Object.entries(m.judge_models).map(([p, v]) => `${p}: ${v}`).join("; ") || "–"}</span>]);
  }
  return (
    <section className="space-y-3 rounded-lg border border-border bg-card p-4 text-sm" aria-label="Setup">
      <h2 className="font-semibold">Setup</h2>
      <dl className="grid grid-cols-[6.5rem_1fr] gap-x-3 gap-y-1.5">
        {rows.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="text-muted-foreground">{k}</dt>
            <dd className="min-w-0 break-words">{v}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
