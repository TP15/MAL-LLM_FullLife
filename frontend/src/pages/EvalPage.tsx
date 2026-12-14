import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { AppShell, PageHeader } from "@/components/layout/AppHeader";
import { Badge } from "@/components/ui/badge";
import { Label } from "@/components/ui/label";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api, evalApi } from "@/lib/api";
import { useCurrentProject } from "@/hooks/useProject";
import { defaultExperiment } from "@/lib/evalContext";
import type { EvalExperiment } from "@/lib/types";
import { SELECT, NoExperiment } from "@/components/eval/shared";
import { CasesTab } from "@/components/eval/CasesTab";
import { ExperimentsTab } from "@/components/eval/ExperimentsTab";
import { ProgressTab } from "@/components/eval/ProgressTab";
import { ResultsTab } from "@/components/eval/ResultsTab";
import { JudgesTab } from "@/components/eval/JudgesTab";
import { ExportTab } from "@/components/eval/ExportTab";

/** Evaluation section (WP7 FR-32 - FR-35): cases, experiments, progress, results, judges, export. */
const TABS = ["cases", "experiments", "progress", "results", "judges", "export"];

export default function EvalPage() {
  const [params, setParams] = useSearchParams();
  const stored = useCurrentProject();
  const projects = useQuery({ queryKey: ["projects"], queryFn: api.projects });
  // only real projects scope the page; "all" and "without project" show every experiment (D-053)
  const project = projects.data?.projects.find((p) => p.project_id === stored) ?? null;
  const experiments = useQuery({
    queryKey: ["eval", "experiments", project?.project_id ?? ""],
    queryFn: () => evalApi.experiments(project?.project_id),
    refetchInterval: 5000,
  });
  const list = experiments.data ?? [];
  const requested = params.get("exp") ?? "";
  const current = list.some((x) => x.id === requested) ? requested : defaultExperiment(list);
  const tab = TABS.includes(params.get("tab") ?? "") ? (params.get("tab") as string) : "experiments";
  const unit = params.get("unit") ?? "";
  /** One place that changes the context; switching the experiment drops a unit focus of the old one. */
  const go = (next: { exp?: string; tab?: string; unit?: string }) => {
    const exp = next.exp ?? current;
    const q: Record<string, string> = { tab: next.tab ?? tab };
    if (exp) q.exp = exp;
    const u = next.exp && next.exp !== current ? "" : next.unit ?? unit;
    if (u) q.unit = u;
    setParams(q);
  };
  const exp = list.find((x) => x.id === current);
  return (
    <AppShell >
      <PageHeader
        crumb={project ? `Project · ${project.name}` : "All projects"}
        title="Evaluation"
        description="Experiments Q1–Q10: the historical MAL-LLM process against the new copilots on the reference cases."
        actions={
          <span className="text-[13px] text-muted-foreground">
            {project ? "Shows this project's experiments; new runs go there." : "Switch the project in the sidebar to work in one."}
          </span>
        }
      />
      <div className="mx-auto max-w-workspace space-y-4 px-6 py-6 lg:px-8">
        <Tabs value={tab} onValueChange={(t) => go({ tab: t })}>
          <TabsList>
            {TABS.map((t) => (
              <TabsTrigger key={t} value={t} className="capitalize">{t}</TabsTrigger>
            ))}
          </TabsList>
          {tab !== "cases" && <ExperimentContext list={list} exp={exp} onSelect={(id) => go({ exp: id })} />}
          <TabsContent value="cases"><CasesTab /></TabsContent>
          <TabsContent value="experiments">
            <ExperimentsTab current={current} project={project} onSelect={(id) => go({ exp: id })} onProgress={() => go({ tab: "progress" })} />
          </TabsContent>
          {/* keyed by the experiment: filters and table choices of one experiment never carry over to another */}
          <TabsContent value="progress">{current ? <ProgressTab key={current} id={current} unitFilter={unit} setUnitFilter={(u) => go({ unit: u })} /> : <NoExperiment />}</TabsContent>
          <TabsContent value="results">{current ? <ResultsTab key={current} id={current} all={list} /> : <NoExperiment />}</TabsContent>
          <TabsContent value="judges">{current ? <JudgesTab key={current} id={current} /> : <NoExperiment />}</TabsContent>
          <TabsContent value="export">{current ? <ExportTab key={current} id={current} /> : <NoExperiment />}</TabsContent>
        </Tabs>
      </div>
    </AppShell>
  );
}

/** The experiment every tab refers to, shown above the tab content so the context is never implicit. */
function ExperimentContext({ list, exp, onSelect }: { list: EvalExperiment[]; exp: EvalExperiment | undefined; onSelect: (id: string) => void }) {
  return (
    <section className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg border border-primary/30 bg-primary/5 p-3 text-sm" aria-label="Selected experiment">
      <Label htmlFor="eval-exp" className="font-medium">Experiment</Label>
      <select id="eval-exp" className={SELECT} value={exp?.id ?? ""} onChange={(e) => onSelect(e.target.value)}>
        {list.map((x) => (
          <option key={x.id} value={x.id}>{x.id} · {x.status}</option>
        ))}
        {!list.length && <option value="">none yet</option>}
      </select>
      {exp && (
        <>
          <Badge variant={exp.status === "running" ? "default" : "outline"} className="capitalize">{exp.status}</Badge>
          <span className="min-w-0 flex-1 truncate text-muted-foreground" title={exp.question}>{exp.title}</span>
          <span className="text-muted-foreground">cases {exp.cases.join(", ") || "–"} · conditions {exp.conditions.map((c) => c.id).join(", ")}</span>
          {exp.project_id && (
            <Link className="link" to={`/?project=${encodeURIComponent(exp.project_id)}`}>runs in its project</Link>
          )}
        </>
      )}
    </section>
  );
}
