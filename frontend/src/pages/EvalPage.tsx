import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, Navigate, useNavigate, useSearchParams } from "react-router-dom";
import { Plus } from "lucide-react";
import { AppShell, PageHeader } from "@/components/layout/AppHeader";
import { EmptyState } from "@/components/common/Feedback";
import { ExperimentStatusChip } from "@/components/common/StatusChip";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { CasesTab } from "@/components/eval/CasesTab";
import { DeleteExperimentButton } from "@/components/eval/DeleteExperiment";
import { RunPaperEvaluationButton, SuiteBanner } from "@/components/eval/PaperSuite";
import { api, evalApi } from "@/lib/api";
import { useCurrentProject } from "@/hooks/useProject";
import { STATUS_FILTERS, evalLink, legacyEvalRedirect, unitProgress } from "@/lib/evalContext";
import { formatTime } from "@/lib/format";
import type { EvalExperiment } from "@/lib/types";

/**
 * Evaluation section (WP7 FR-32 - FR-35, D-075): the list of experiments; one row opens the experiment.
 * The reference cases are a library of their own and sit behind the switch above the list.
 */
export default function EvalPage() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const stored = useCurrentProject();
  const projects = useQuery({ queryKey: ["projects"], queryFn: api.projects });
  // only real projects scope the page; "all" and "without project" show every experiment (D-053)
  const project = projects.data?.projects.find((p) => p.project_id === stored) ?? null;
  const experiments = useQuery({
    queryKey: ["eval", "experiments", project?.project_id ?? ""],
    queryFn: () => evalApi.experiments(project?.project_id),
    refetchInterval: 5000,
  });
  const cases = useQuery({ queryKey: ["eval", "cases"], queryFn: evalApi.cases });
  const [status, setStatus] = useState("all");
  const [text, setText] = useState("");
  const legacy = legacyEvalRedirect(params);
  if (legacy) return <Navigate to={legacy} replace />;

  const view = params.get("view") === "cases" ? "cases" : "experiments";
  const list = experiments.data ?? [];
  const needle = text.trim().toLowerCase();
  const shown = list.filter(
    (x) => STATUS_FILTERS[status].match(x.status) && (!needle || `${x.id} ${x.title} ${x.cases.join(" ")}`.toLowerCase().includes(needle)),
  );
  return (
    <AppShell>
      <PageHeader
        crumb={project ? `Project · ${project.name}` : "All projects"}
        title="Evaluation"
        description="Six use cases: A-SYN, A-ROLE, A-SEM, A-CAL (stage 1 against the historical MAL-LLM) and B-ADH, B-OVR (decisions across stages 2 and 3), repeated as B-DOC, B-DOC-OVR on the language without user info."
        actions={
          <>
            <RunPaperEvaluationButton experiments={list} projectId={project?.project_id ?? null} />
            <Button asChild>
              <Link to="/eval/new"><Plus className="mr-1 h-4 w-4" /> New experiment</Link>
            </Button>
          </>
        }
      />
      <div className="mx-auto max-w-workspace space-y-4 px-6 py-6 lg:px-8">
        <div className="flex flex-wrap items-center gap-3">
          <Segmented
            label="Show"
            value={view}
            options={[
              { value: "experiments", label: `Experiments · ${list.length}` },
              { value: "cases", label: `Reference cases · ${cases.data?.length ?? "–"}` },
            ]}
            onChange={(v) => setParams(v === "cases" ? { view: "cases" } : {})}
          />
          {view === "experiments" && (
            <>
              <span className="flex-1" />
              <Segmented
                label="Status"
                value={status}
                options={Object.entries(STATUS_FILTERS).map(([value, f]) => ({ value, label: f.label }))}
                onChange={setStatus}
              />
              <Input aria-label="Filter experiments" placeholder="Filter…" value={text} onChange={(e) => setText(e.target.value)} className="w-52" />
            </>
          )}
        </div>
        {view === "experiments" && <SuiteBanner />}
        {view === "cases" ? (
          <CasesTab />
        ) : !list.length && !experiments.isLoading ? (
          <EmptyState>
            No experiment yet. <Link className="link" to="/eval/new">Create one from a template</Link>.
          </EmptyState>
        ) : (
          <ExperimentTable rows={shown} onOpen={(id) => navigate(evalLink(id))} />
        )}
      </div>
    </AppShell>
  );
}

function Segmented({ label, value, options, onChange }: { label: string; value: string; options: { value: string; label: string }[]; onChange: (v: string) => void }) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex rounded-md border border-border p-0.5">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={value === o.value}
          onClick={() => onChange(o.value)}
          className={`rounded px-3 py-1 text-[13px] font-medium ${value === o.value ? "bg-muted text-foreground" : "text-muted-foreground hover:text-foreground"}`}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

function ExperimentTable({ rows, onOpen }: { rows: EvalExperiment[]; onOpen: (id: string) => void }) {
  return (
    <div className="overflow-auto rounded-lg border border-border bg-card">
      <table className="w-full text-sm" aria-label="Experiments">
        <thead>
          <tr className="border-b border-border text-left text-xs text-muted-foreground">
            <th className="px-3 py-2 font-medium">Experiment</th>
            <th className="px-3 py-2 font-medium">Status</th>
            <th className="px-3 py-2 font-medium">Progress</th>
            <th className="px-3 py-2 font-medium">Cases</th>
            <th className="px-3 py-2 font-medium">Conditions</th>
            <th className="px-3 py-2 font-medium">Judges</th>
            <th className="px-3 py-2 font-medium">Last activity</th>
            <th className="px-3 py-2"><span className="sr-only">Actions</span></th>
          </tr>
        </thead>
        <tbody>
          {rows.map((x) => {
            const p = unitProgress(x);
            return (
              <tr key={x.id} className="cursor-pointer border-b border-border/60 last:border-0 hover:bg-muted/50" onClick={() => onOpen(x.id)}>
                <td className="px-3 py-2.5">
                  <Link className="font-medium text-foreground hover:underline" to={evalLink(x.id)} onClick={(e) => e.stopPropagation()}>{x.id}</Link>
                  <div className="max-w-md truncate text-xs text-muted-foreground" title={x.question}>{x.title}</div>
                </td>
                <td className="px-3 py-2.5"><ExperimentStatusChip exp={x} /></td>
                <td className="w-48 px-3 py-2.5">
                  {p.total ? (
                    <>
                      <div className="h-1.5 overflow-hidden rounded bg-muted" role="progressbar" aria-label={`${x.id} progress`} aria-valuemin={0} aria-valuemax={p.total} aria-valuenow={p.done}>
                        <div className="h-full bg-primary" style={{ width: `${(100 * p.done) / p.total}%` }} />
                      </div>
                      <div className="mt-1 font-mono text-xs text-muted-foreground">{p.done} / {p.total} {x.last_start_pilot ? "pilot units" : "units"}</div>
                    </>
                  ) : (
                    <span className="text-xs text-muted-foreground">not started</span>
                  )}
                </td>
                <td className="px-3 py-2.5 font-mono text-xs">{x.cases.join(" ") || "–"}</td>
                <td className="px-3 py-2.5 tabular-nums">{x.conditions.length}</td>
                <td className="px-3 py-2.5 tabular-nums">{x.judges.length || "–"}</td>
                <td className="px-3 py-2.5 text-xs text-muted-foreground">{formatTime(x.heartbeat_at)}</td>
                {/* clicks in the dialog bubble through the portal to the row: stop them here */}
                <td className="px-2 py-2.5 text-right" onClick={(e) => e.stopPropagation()}>
                  <DeleteExperimentButton experimentId={x.id} running={x.status === "running"} />
                </td>
              </tr>
            );
          })}
          {!rows.length && (
            <tr><td colSpan={8} className="px-3 py-6 text-center text-sm text-muted-foreground">No experiment matches the filter.</td></tr>
          )}
        </tbody>
      </table>
    </div>
  );
}
