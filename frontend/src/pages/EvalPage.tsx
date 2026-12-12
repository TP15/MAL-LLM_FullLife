import { useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Download, FlaskConical, FolderOpen, Pause, Play, Square } from "lucide-react";
import { toast } from "sonner";
import { AppHeader } from "@/components/layout/AppHeader";
import { PromptButton } from "@/components/common/PromptView";
import { ExperimentForm } from "@/components/eval/ExperimentForm";
import { JudgesExplain, ProgressExplain, ResultsExplain } from "@/components/eval/Explain";
import { Banner, EmptyState } from "@/components/common/Feedback";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { notifyError } from "@/hooks/useAction";
import { useSettings } from "@/hooks/useSettings";
import { api, evalApi, evalKeyHeaders } from "@/lib/api";
import { useCurrentProject } from "@/hooks/useProject";
import { defaultExperiment } from "@/lib/evalContext";
import { formatBytes, formatElapsed, formatNumber } from "@/lib/format";
import type { EvalDryRun, EvalExperiment, EvalTable, Project } from "@/lib/types";

const SELECT = "h-9 rounded-md border border-input bg-background px-2 text-sm";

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
    <div className="min-h-screen">
      <AppHeader />
      <div className="mx-auto max-w-workspace space-y-4 px-4 py-6">
        <div className="flex flex-wrap items-center gap-3">
          <FlaskConical className="h-5 w-5 text-primary" aria-hidden />
          <h1 className="text-xl font-semibold">Evaluation</h1>
          <span className="text-sm text-muted-foreground">Experiments Q1–Q10: historical MAL-LLM process vs. the new copilots on the reference cases</span>
          <span className="ml-auto text-sm text-muted-foreground">
            {project ? <>Project <strong className="text-foreground">{project.name}</strong>: its experiments; new runs go there</> : "All projects: switch the project at the top to work in one"}
          </span>
        </div>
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
          <TabsContent value="progress">{current ? <ProgressTab id={current} unitFilter={unit} setUnitFilter={(u) => go({ unit: u })} /> : <NoExperiment />}</TabsContent>
          <TabsContent value="results">{current ? <ResultsTab id={current} all={list} /> : <NoExperiment />}</TabsContent>
          <TabsContent value="judges">{current ? <JudgesTab id={current} /> : <NoExperiment />}</TabsContent>
          <TabsContent value="export">{current ? <ExportTab id={current} /> : <NoExperiment />}</TabsContent>
        </Tabs>
      </div>
    </div>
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
            <Link className="text-primary underline" to={`/?project=${encodeURIComponent(exp.project_id)}`}>runs in its project</Link>
          )}
        </>
      )}
    </section>
  );
}

function NoExperiment() {
  return <EmptyState>No experiment yet. Create one from a template in the Experiments tab.</EmptyState>;
}

// ---- cases (FR-6) ------------------------------------------------------------------------------------

function CasesTab() {
  const cases = useQuery({ queryKey: ["eval", "cases"], queryFn: evalApi.cases });
  const [open, setOpen] = useState<string>("");
  const [file, setFile] = useState<string>("");
  const detail = useQuery({ queryKey: ["eval", "case", open], queryFn: () => evalApi.case(open), enabled: !!open });
  const preview = useQuery({ queryKey: ["eval", "file", open, file], queryFn: () => evalApi.caseFile(open, file), enabled: !!open && !!file });
  return (
    <div className="grid gap-4 lg:grid-cols-[22rem_1fr]">
      <ul className="space-y-2" aria-label="Cases">
        {(cases.data ?? []).map((c) => (
          <li key={c.id}>
            <button
              className={`w-full rounded-lg border p-3 text-left text-sm ${open === c.id ? "border-primary" : "border-border"}`}
              onClick={() => { setOpen(c.id); setFile(""); }}
            >
              <div className="flex items-center gap-2">
                <span className="font-mono font-semibold">{c.id}</span>
                <Badge variant="outline">{c.kind}</Badge>
                {c.probes_frozen === false && <Badge variant="outline">probes draft</Badge>}
              </div>
              <p className="mt-1">{c.title}</p>
              <p className="mt-1 text-xs text-muted-foreground">Used by: {c.used_by.join(", ") || "–"}</p>
            </button>
          </li>
        ))}
      </ul>
      <div className="space-y-3">
        {!open && <EmptyState>Select a case. Cases are read-only here; changes go through the repository.</EmptyState>}
        {detail.data && (
          <>
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <h2 className="text-lg font-semibold"><span className="font-mono">{detail.data.id}</span> {detail.data.title}</h2>
                <p className="text-xs text-muted-foreground">
                  {detail.data.kind} · scorers {detail.data.scorers.join(", ") || "–"} · used by {detail.data.used_by.join(", ") || "–"}
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                {detail.data.kind === "lifecycle" && <OpenAsRunButton caseId={detail.data.id} />}
                <Button size="sm" asChild>
                  <a href={evalApi.caseDownloadUrl(detail.data.id)} download><Download className="mr-1 h-4 w-4" /> Download case {detail.data.id} (zip)</a>
                </Button>
              </div>
            </div>
            {detail.data.purpose && (
              <section aria-label="Purpose">
                <h3 className="text-sm font-semibold">What the case tests</h3>
                <p className="text-sm">{detail.data.purpose}</p>
              </section>
            )}
            <section aria-label="Description">
              <h3 className="text-sm font-semibold">Details</h3>
              <p className="text-sm text-muted-foreground">{detail.data.description}</p>
            </section>
            {detail.data.sources.length > 0 && (
              <section aria-label="Sources">
                <h3 className="text-sm font-semibold">Based on</h3>
                <ul className="list-disc space-y-1 pl-5 text-sm">
                  {detail.data.sources.map((src) => (
                    <li key={src.title}>
                      {src.url ? <a className="underline" href={src.url} target="_blank" rel="noreferrer">{src.title}</a> : src.title}
                      {src.note && <span className="text-muted-foreground"> {src.note}</span>}
                      {src.files.length > 0 && <span className="text-xs text-muted-foreground"> Files: {src.files.join(", ")}.</span>}
                    </li>
                  ))}
                </ul>
              </section>
            )}
            <section aria-label="Files">
              <h3 className="text-sm font-semibold">Documents</h3>
              <table className="w-full text-sm">
                <thead className="text-left text-xs text-muted-foreground">
                  <tr><th className="py-1">File</th><th>Role</th><th>What it is</th><th className="text-right">Size</th><th /></tr>
                </thead>
                <tbody>
                  {(detail.data.files ?? []).map((f) => (
                    <tr key={f.name} className={`border-t border-border ${file === f.name ? "bg-muted/50" : ""}`}>
                      <td className="py-1 pr-2">
                        <button className="font-mono text-left underline-offset-2 hover:underline" onClick={() => setFile(f.name)} title={`Preview ${f.path}`}>
                          {f.path}{f.dir ? "/" : ""}
                        </button>
                      </td>
                      <td className="pr-2"><Badge variant="outline">{f.role}</Badge></td>
                      <td className="pr-2 text-muted-foreground">{f.note}</td>
                      <td className="whitespace-nowrap pr-2 text-right tabular-nums">{f.size_bytes == null ? "–" : formatBytes(f.size_bytes)}</td>
                      <td className="text-right">
                        <Button size="sm" variant="ghost" asChild>
                          <a href={evalApi.caseDownloadUrl(detail.data.id, f.name)} download aria-label={`Download ${f.path}`} title={`Download ${f.path}${f.dir ? " (zip)" : ""}`}><Download className="h-4 w-4" /></a>
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
            {file && (
              <pre className="max-h-[32rem] overflow-auto rounded-lg border border-border bg-card/60 p-3 text-xs whitespace-pre-wrap">
                {preview.isLoading ? "Loading…" : preview.data}
              </pre>
            )}
          </>
        )}
      </div>
    </div>
  );
}

/** The reference model of a lifecycle case as an ordinary run (validated, approved by the supervisor). */
function OpenAsRunButton({ caseId }: { caseId: string }) {
  const { settings } = useSettings();
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const actor = settings.supervisor.trim();
  const open = async () => {
    if (!actor) {
      toast.error("Enter your supervisor name in the settings first: you approve the three gates of the reference run.");
      return;
    }
    setBusy(true);
    try {
      const res = await evalApi.openCaseAsRun(caseId, actor);
      toast.success(`Reference model of ${caseId} opened as a run`);
      navigate(`/runs/${res.run_id}/simulation`);
    } catch (e) {
      notifyError(e);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Button
      size="sm"
      variant="outline"
      onClick={open}
      disabled={busy}
      title="Creates a run in the project 'Reference models': language, instance model and simulation config of the reference, each checked by its gate validator and approved in your name, then simulated. The approvals write the stage digests with your configured model."
    >
      <FolderOpen className="mr-1 h-4 w-4" /> {busy ? "Opening…" : "Open as run"}
    </Button>
  );
}

// ---- experiments (FR-13 - FR-15) ---------------------------------------------------------------------

function ExperimentsTab({ current, project, onSelect, onProgress }: { current: string; project: Project | null; onSelect: (id: string) => void; onProgress: () => void }) {
  const client = useQueryClient();
  const { settings } = useSettings();
  const keyHeaders = evalKeyHeaders(settings.providers);
  const templates = useQuery({ queryKey: ["eval", "templates"], queryFn: evalApi.templates });
  const experiments = useQuery({ queryKey: ["eval", "experiments", project?.project_id ?? ""], queryFn: () => evalApi.experiments(project?.project_id) });
  const providers = useQuery({ queryKey: ["eval", "providers", Object.keys(keyHeaders).join()], queryFn: () => evalApi.providers(keyHeaders) });
  const [template, setTemplate] = useState("Q1");
  const [expId, setExpId] = useState("");
  const [pilot, setPilot] = useState(true);
  const [budget, setBudget] = useState("");
  const [dry, setDry] = useState<EvalDryRun | null>(null);
  const exp = experiments.data?.find((x) => x.id === current);
  const tpl = templates.data?.find((t) => t.id === template);
  const refresh = () => client.invalidateQueries({ queryKey: ["eval"] });

  const create = async (overrides: Record<string, unknown>) => {
    try {
      const created = await evalApi.create(template, expId.trim() || null, overrides, project?.project_id ?? null);
      toast.success(`Experiment ${created.id} created`);
      onSelect(created.id);
      await refresh();
    } catch (error) {
      notifyError(error);
    }
  };
  const act = async (fn: () => Promise<unknown>, message: string) => {
    try {
      await fn();
      toast.success(message);
      await refresh();
    } catch (error) {
      notifyError(error);
    }
  };
  const tokens = budget.trim() ? Number(budget) : null;

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <section className="space-y-3 rounded-xl border border-border p-4" aria-label="Create experiment">
        <h2 className="font-semibold">New experiment from a template</h2>
        <div className="flex flex-wrap gap-2">
          <select aria-label="Template" className={SELECT} value={template} onChange={(e) => setTemplate(e.target.value)}>
            {(templates.data ?? []).map((t) => <option key={t.id} value={t.id}>{t.id} – {t.title}</option>)}
          </select>
          <Input aria-label="Experiment ID" placeholder={`ID (default ${template})`} value={expId} onChange={(e) => setExpId(e.target.value)} className="w-48" />
        </div>
        {tpl && (
          <p className="text-sm text-muted-foreground">
            {tpl.question} Cases {tpl.cases.join(", ") || "–"}; {tpl.repetitions} repetitions; scorers {tpl.scorers.join(", ")}; judges {tpl.judges.join(", ") || "none"}.
          </p>
        )}
        <p className="text-sm">
          Runs of the new experiment go to{" "}
          {project ? <strong>project {project.name}</strong> : <>a new project <span className="font-mono">eval-{expId.trim() || template}</span> (choose a project at the top to collect them there)</>}.
        </p>
        {tpl && <ExperimentForm key={tpl.id} tpl={tpl} providers={providers.data ?? {}} onCreate={create} />}
        <div className="pt-2 text-sm">
          <p className="font-medium">Providers available for generators and judges</p>
          <div className="mt-1 flex flex-wrap gap-2">
            {Object.entries(providers.data ?? {}).map(([p, ok]) => (
              <Badge key={p} variant={ok ? "default" : "outline"}>{p}: {ok ? "ready" : "no key"}</Badge>
            ))}
          </div>
          <p className="mt-1 text-xs text-muted-foreground">Keys from the settings (gear icon) are sent with each start; the server never stores them.</p>
        </div>
      </section>

      <section className="space-y-3 rounded-xl border border-border p-4" aria-label="Selected experiment">
        {!exp ? <NoExperiment /> : (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="font-semibold">{exp.id}</h2>
              <Badge variant="outline">{exp.status}</Badge>
              <span className="text-sm text-muted-foreground">{exp.title}</span>
            </div>
            <p className="text-xs text-muted-foreground">Conditions: {exp.conditions.map((c) => c.id).join(", ")} · cases {exp.cases.join(", ") || "–"}</p>
            <div className="flex flex-wrap items-center gap-3">
              <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={pilot} onChange={(e) => setPilot(e.target.checked)} /> Pilot (one case, one repetition)</label>
              <Input aria-label="Token budget" placeholder="Token budget (optional)" value={budget} onChange={(e) => setBudget(e.target.value)} className="w-48" />
            </div>
            <div className="flex flex-wrap gap-2">
              <Button variant="outline" onClick={async () => { try { setDry(await evalApi.dryRun(exp.id, pilot)); } catch (e) { notifyError(e); } }}>Dry run</Button>
              <Button
                disabled={!dry}
                title={dry ? undefined : "Run the dry run first (FR-14)"}
                onClick={() => act(async () => { await evalApi.start(exp.id, pilot, tokens ? { tokens, currency: null } : null, keyHeaders); onProgress(); }, pilot ? "Pilot started" : "Experiment started")}
              >
                <Play className="mr-1 h-4 w-4" /> {pilot ? "Start pilot" : "Start"}
              </Button>
              <Button variant="outline" onClick={() => act(() => evalApi.pause(exp.id), "Paused")}><Pause className="mr-1 h-4 w-4" /> Pause</Button>
              <Button variant="outline" onClick={() => act(() => evalApi.cancel(exp.id), "Cancelled")}><Square className="mr-1 h-4 w-4" /> Cancel</Button>
            </div>
            {dry && <DryRunView dry={dry} />}
          </>
        )}
      </section>
    </div>
  );
}

function DryRunView({ dry }: { dry: EvalDryRun }) {
  return (
    <div className="space-y-2 text-sm" aria-label="Dry run">
      <p>
        {dry.units} units ({dry.units_to_run} to run) · {formatNumber(dry.total_tokens)} tokens · cost{" "}
        {dry.total_cost === null ? "unknown (no prices configured)" : dry.total_cost.toFixed(2)} · estimate from {dry.estimate_source}
      </p>
      <SimpleTable
        columns={["Provider", "Runs", "LLM calls", "Input tokens", "Output tokens", "Cost"]}
        rows={Object.entries(dry.per_provider).map(([p, e]) => [p, String(e.runs), String(e.llm_calls), formatNumber(e.input_tokens), formatNumber(e.output_tokens), e.cost === null ? "–" : e.cost.toFixed(2)])}
      />
    </div>
  );
}

// ---- progress ----------------------------------------------------------------------------------------

const UNIT_DONE = new Set(["done", "failed_validation", "error", "not_run_budget", "cancelled"]);
const STATUS_TONE: Record<string, "info" | "warn" | "error"> = { paused: "warn", interrupted: "warn", cancelled: "warn" };
const LEVEL_CLASS: Record<string, string> = { info: "text-muted-foreground", warning: "text-amber-500", error: "text-destructive" };

/** Re-renders every second while ``active`` (elapsed times and "last activity" stay current). */
function useNow(active: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [active]);
  return now;
}

function since(iso: string | null | undefined, now: number): string {
  return iso ? formatElapsed(Math.max(0, now - new Date(iso).getTime())) : "–";
}

function ProgressTab({ id, unitFilter, setUnitFilter }: { id: string; unitFilter: string; setUnitFilter: (unit: string) => void }) {
  const { settings } = useSettings();
  const qc = useQueryClient();
  const [caseFilter, setCaseFilter] = useState("");
  const status = useQuery({
    queryKey: ["eval", "status", id],
    queryFn: () => evalApi.status(id),
    refetchInterval: (q) => (q.state.data?.status === "running" ? 2000 : false),
  });
  const s = status.data;
  const running = s?.status === "running";
  const now = useNow(running);
  if (!s) return <p className="text-sm text-muted-foreground">Loading…</p>;
  const allUnits = s.unit_list ?? [];
  const caseIds = [...new Set(allUnits.map((u) => u.case_id).filter(Boolean))];
  const units = caseFilter ? allUnits.filter((u) => u.case_id === caseFilter) : allUnits;
  const relevant = units.filter((u) => u.pilot === !!s.last_start_pilot && !u.unit_id.startsWith("fixed:"));
  const finished = relevant.filter((u) => UNIT_DONE.has(u.status)).length;
  const active = units.filter((u) => u.status === "running");
  const shown = new Set(units.map((u) => u.unit_id));
  const log = [...(s.log ?? [])]
    .reverse()
    .filter((e) => (unitFilter ? e.unit_id === unitFilter : !caseFilter || !e.unit_id || shown.has(e.unit_id)));
  const resume = async () => {
    try {
      await evalApi.start(id, !!s.last_start_pilot, null, evalKeyHeaders(settings.providers));
      toast.success("Resumed");
      await qc.invalidateQueries({ queryKey: ["eval"] });
    } catch (e) {
      notifyError(e);
    }
  };
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3 rounded-lg border border-border p-3 text-sm">
        <Badge variant={running ? "default" : "outline"} className="capitalize">{s.status}</Badge>
        {s.phase && <span>phase: <strong>{s.phase}</strong></span>}
        <span>{s.last_start_pilot ? "pilot units" : "units"}: <strong>{finished} of {relevant.length}</strong> finished</span>
        <span className="text-muted-foreground">last activity {since(s.heartbeat_at, now)} ago</span>
        {running && <span className="text-muted-foreground">worker {s.worker_alive ? "alive in this server" : "in another process"}</span>}
        <div className="ml-auto h-2 w-48 overflow-hidden rounded bg-muted" role="progressbar" aria-valuemin={0} aria-valuemax={relevant.length} aria-valuenow={finished}>
          <div className="h-full bg-primary transition-all" style={{ width: `${relevant.length ? (100 * finished) / relevant.length : 0}%` }} />
        </div>
      </div>
      {s.message && s.status !== "running" && (
        <Banner tone={STATUS_TONE[s.status] ?? "info"} title={s.message.startsWith(s.status) ? s.message : `${s.status}: ${s.message}`}>
          {(s.status === "interrupted" || s.status === "paused") && (
            <Button size="sm" className="mt-2" onClick={resume}><Play className="mr-1 h-4 w-4" /> Resume {s.last_start_pilot ? "pilot" : ""}</Button>
          )}
        </Banner>
      )}
      {active.length > 0 && (
        <div className="space-y-2">
          <h3 className="text-sm font-semibold">Now running</h3>
          {active.map((u) => (
            <div key={u.unit_id} className="rounded-lg border border-primary/40 bg-primary/5 p-3 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-xs">{u.unit_id}</span>
                <span className="text-muted-foreground">for {since(u.started_at, now)}</span>
                {u.run_id && <Link className="text-primary underline" to={`/runs/${u.run_id}/dsl`}>open run</Link>}
              </div>
              <p className="mt-1">{u.step ?? "starting…"}</p>
            </div>
          ))}
        </div>
      )}
      <div className="flex flex-wrap gap-2 text-sm">
        {Object.entries({ ...s.units }).map(([k, v]) => <Badge key={k} variant="outline">{k}: {v}</Badge>)}
        {Object.entries(s.pilot_units).map(([k, v]) => <Badge key={`p-${k}`} variant="outline">pilot {k}: {v}</Badge>)}
      </div>
      <p className="text-sm">
        Tokens {formatNumber(s.tokens_used)} (generators) + {formatNumber(s.judge_tokens_used)} (judges)
        {s.budget.tokens ? ` of ${formatNumber(s.budget.tokens)} budget` : ""} · cost {s.cost_used === null ? "unknown" : s.cost_used.toFixed(2)}
        {s.budget.currency ? ` of ${s.budget.currency}` : ""}
      </p>
      {!!s.failures?.length && (
        <Banner tone="error" title={`${s.failures.length} failed units`}>
          <ul className="list-disc pl-4">{s.failures.slice(0, 10).map((f) => <li key={f.unit_id}><span className="font-mono">{f.unit_id}</span>: {f.reason}</li>)}</ul>
        </Banner>
      )}
      <ProgressExplain />
      {caseIds.length > 1 && (
        <div className="flex items-center gap-2 text-sm">
          <Label htmlFor="eval-case">Case</Label>
          <select id="eval-case" className={SELECT} value={caseFilter} onChange={(e) => { setCaseFilter(e.target.value); setUnitFilter(""); }}>
            <option value="">all cases</option>
            {caseIds.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        </div>
      )}
      <div className="space-y-4">
        <div className="max-h-[40vh] overflow-auto rounded-lg border border-border">
          <table className="w-full text-sm">
            <thead className="sticky top-0 bg-background"><tr className="border-b border-border text-left text-muted-foreground"><th className="p-2">Unit</th><th className="p-2">Status</th><th className="p-2">Duration</th><th className="p-2">Outcome</th><th className="p-2">Tokens</th><th className="p-2">Run</th></tr></thead>
            <tbody>
              {units.map((u) => (
                <tr key={u.unit_id} className={`border-b border-border/50 ${unitFilter === u.unit_id ? "bg-muted" : ""}`}>
                  <td className="p-2 font-mono text-xs">
                    <button type="button" className="text-left hover:text-primary" title="Show the log of this unit" onClick={() => setUnitFilter(unitFilter === u.unit_id ? "" : u.unit_id)}>
                      {u.unit_id}{u.pilot ? " (pilot)" : ""}
                    </button>
                  </td>
                  <td className="p-2">{u.status}</td>
                  <td className="p-2 text-xs">{u.started_at ? (u.finished_at ? formatElapsed(new Date(u.finished_at).getTime() - new Date(u.started_at).getTime()) : since(u.started_at, now)) : "–"}</td>
                  <td className="p-2 text-xs">{u.outcome ?? "–"}</td>
                  <td className="p-2">{formatNumber(u.tokens)}</td>
                  <td className="p-2">{u.run_id ? <Link className="text-primary underline" to={`/runs/${u.run_id}/dsl`}>open</Link> : "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="rounded-lg border border-border">
          <div className="flex items-center gap-2 border-b border-border p-2 text-sm">
            <h3 className="font-semibold">Activity log</h3>
            <span className="text-muted-foreground">newest first{unitFilter ? ` · unit ${unitFilter}` : " · all units"}</span>
            {unitFilter && <Button size="sm" variant="ghost" onClick={() => setUnitFilter("")}>show all</Button>}
            <a className="ml-auto text-primary underline" href={evalApi.logUrl(id)} download={`log_${id}.tsv`}>Download full log</a>
          </div>
          <ol className="h-[70vh] overflow-auto p-2 font-mono text-xs" aria-label="Activity log">
            {log.map((e, i) => (
              <li key={`${e.at}-${i}`} className={`flex gap-2 py-0.5 ${LEVEL_CLASS[e.level] ?? ""}`}>
                <span className="shrink-0 tabular-nums">{new Date(e.at).toLocaleTimeString()}</span>
                {e.unit_id && !unitFilter && <span className="shrink-0 text-foreground/70">[{e.unit_id}]</span>}
                <span className={e.level === "info" ? "text-foreground" : ""}>{e.message}</span>
              </li>
            ))}
            {!log.length && <li className="text-muted-foreground">No activity yet.</li>}
          </ol>
        </div>
      </div>
    </div>
  );
}

// ---- results (FR-30, FR-31) ----------------------------------------------------------------------------

function leadingNumber(cell: string): number | null {
  const m = /^-?\d+(\.\d+)?/.exec(cell.trim());
  return m ? Number(m[0]) : null;
}

function ResultsTab({ id, all }: { id: string; all: EvalExperiment[] }) {
  const [table, setTable] = useState<"A" | "B" | "C">("A");
  const [rescored, setRescored] = useState("");
  const [column, setColumn] = useState(-1);
  const lastPilot = !!all.find((x) => x.id === id)?.last_start_pilot;
  const [pilotChoice, setPilotChoice] = useState<{ id: string; on: boolean } | null>(null);
  const pilot = pilotChoice?.id === id ? pilotChoice.on : lastPilot;
  const result = useQuery({ queryKey: ["eval", "table", id, table, rescored, pilot], queryFn: () => evalApi.table(id, table, rescored || null, pilot) });
  const t = result.data;
  const numeric = useMemo(() => (t ? t.columns.map((_, i) => i).filter((i) => i > 0 && t.rows.some((r) => leadingNumber(r[i]) !== null)) : []), [t]);
  const chartColumn = column >= 0 && numeric.includes(column) ? column : numeric[0] ?? -1;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <select aria-label="Table" className={SELECT} value={table} onChange={(e) => setTable(e.target.value as "A" | "B" | "C")}>
          <option value="A">Table A – case R</option>
          <option value="B">Table B – T1–T5</option>
          <option value="C">Table C – lifecycle cases</option>
        </select>
        <select aria-label="Re-scored ER 2025 outputs" className={SELECT} value={rescored} onChange={(e) => setRescored(e.target.value)}>
          <option value="">no re-scored ER rows</option>
          {all.filter((x) => x.generation === "none").map((x) => <option key={x.id} value={x.id}>re-scored: {x.id}</option>)}
        </select>
        <label className="flex items-center gap-2 text-sm" title="Pilot units: one case, one repetition per condition (a smoke test)">
          <input type="checkbox" checked={pilot} onChange={(e) => setPilotChoice({ id, on: e.target.checked })} /> Pilot results
        </label>
        {(["csv", "md", "tex"] as const).map((f) => (
          <a key={f} className="text-sm text-primary underline" href={evalApi.tableUrl(id, table, f, rescored || null, pilot)} download={`table_${table}_${id}.${f}`}>{f.toUpperCase()}</a>
        ))}
      </div>
      {result.error && <Banner tone="error" title="The table could not be built">{String((result.error as Error).message)}</Banner>}
      {t && (
        <>
          <h2 className="font-semibold">Table {t.id}. {t.title}</h2>
          <SimpleTable columns={t.columns} rows={t.rows} />
          <div className="text-xs text-muted-foreground">{t.footer.map((f) => <p key={f}>{f}</p>)}</div>
          <ResultsExplain columns={t.columns} />
          {chartColumn >= 0 && (
            <div className="space-y-2">
              <div className="flex items-center gap-2 text-sm">
                <span>Chart:</span>
                <select aria-label="Chart column" className={SELECT} value={chartColumn} onChange={(e) => setColumn(Number(e.target.value))}>
                  {numeric.map((i) => <option key={i} value={i}>{t.columns[i]}</option>)}
                </select>
              </div>
              <BarChart table={t} column={chartColumn} />
            </div>
          )}
        </>
      )}
    </div>
  );
}

/** One measure per row (median), horizontal bars; the table above is the exact view. */
function BarChart({ table, column }: { table: EvalTable; column: number }) {
  const rows = table.rows.map((r) => ({ label: table.columns[1] === "Condition" ? `${r[0]} · ${r[1]}` : r[0], value: leadingNumber(r[column]), text: r[column] }));
  const max = Math.max(1e-9, ...rows.map((r) => Math.abs(r.value ?? 0)));
  return (
    <figure aria-label={`${table.columns[column]} per row`} className="space-y-1">
      <figcaption className="text-sm font-medium">{table.columns[column]} (median per row)</figcaption>
      {rows.map((r, i) => (
        <div key={i} className="grid grid-cols-[minmax(8rem,16rem)_1fr_7rem] items-center gap-2 text-xs" title={`${r.label}: ${r.text}`}>
          <span className="truncate text-muted-foreground">{r.label}</span>
          <div className="h-3">
            {r.value !== null && <div className="h-3 rounded-r bg-primary" style={{ width: `${(Math.abs(r.value) / max) * 100}%`, minWidth: r.value ? 2 : 0 }} />}
          </div>
          <span className="tabular-nums">{r.text}</span>
        </div>
      ))}
    </figure>
  );
}

// ---- judges (FR-24) -------------------------------------------------------------------------------------

function JudgesTab({ id }: { id: string }) {
  const judges = useQuery({ queryKey: ["eval", "judges", id], queryFn: () => evalApi.judges(id) });
  const j = judges.data;
  if (!j) return <p className="text-sm text-muted-foreground">Loading…</p>;
  const groups = new Map<string, { self: number[]; other: number[] }>();
  for (const m of j.matrix) {
    const v = m.f1 ?? m.semantic_errors_lenient;
    if (v === null || v === undefined) continue;
    const g = groups.get(m.scorer) ?? { self: [], other: [] };
    (m.self ? g.self : g.other).push(v);
    groups.set(m.scorer, g);
  }
  const mean = (xs: number[]) => (xs.length ? (xs.reduce((a, b) => a + b, 0) / xs.length).toFixed(3) : "–");
  return (
    <div className="space-y-4">
      <JudgesExplain />
      {!Object.keys(j.agreement).length && <EmptyState>No judged scores. This experiment has no judged scorers or has not been scored yet.</EmptyState>}
      {!!Object.keys(j.agreement).length && (
        <>
          <h2 className="font-semibold">Agreement of the judges (Krippendorff's alpha)</h2>
          <div className="overflow-auto rounded-lg border border-border">
            <table className="w-full text-sm">
              <thead><tr className="border-b border-border text-left text-muted-foreground"><th className="p-2">Decision type</th><th className="p-2">Level</th><th className="p-2">Alpha</th><th className="p-2">Decisions</th><th className="p-2">Uncertain</th></tr></thead>
              <tbody>
                {Object.entries(j.agreement).map(([type, a]) => (
                  <tr key={type} className="border-b border-border/50">
                    <td className="p-2 font-mono text-xs">{type}</td>
                    <td className="p-2">{a.level}</td>
                    <td className="p-2">
                      <span className="inline-block min-w-[4rem] rounded px-2 py-0.5 tabular-nums" style={{ background: `hsl(var(--primary) / ${Math.max(0.08, a.alpha ?? 0) * 0.6})` }} title={a.alpha !== null && a.alpha < 0.4 ? "below 0.4: report to the owner (spec §9)" : undefined}>
                        {a.alpha === null ? "–" : a.alpha.toFixed(3)}
                      </span>
                    </td>
                    <td className="p-2">{a.decisions}</td>
                    <td className="p-2">{a.uncertain}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <h2 className="font-semibold">Self vs. other family (mean per record)</h2>
          <SimpleTable columns={["Scorer", "Self-judged", "Other families"]} rows={[...groups.entries()].map(([s, g]) => [s, mean(g.self), mean(g.other)])} />
          <h2 className="font-semibold">Uncertain decisions ({j.uncertain.length})</h2>
          <SimpleTable
            columns={["Unit", "Type", "Key", ...(Object.values(j.agreement)[0]?.judges ?? [])]}
            rows={j.uncertain.slice(0, 100).map((u) => [u.unit_id, u.type, u.key, ...(Object.values(j.agreement)[0]?.judges ?? []).map((name) => String(u.answers[name] ?? "–"))])}
          />
        </>
      )}
      <JudgeCalls id={id} />
    </div>
  );
}

/** Every judge call with its prompt and answer (D-050). */
function JudgeCalls({ id }: { id: string }) {
  const calls = useQuery({ queryKey: ["eval", "judge-calls", id], queryFn: () => evalApi.judgeCalls(id) });
  const [filter, setFilter] = useState("");
  const rows = (calls.data ?? []).filter((c) => !filter || `${c.unit_id} ${c.scorer} ${c.judge} ${c.call}`.toLowerCase().includes(filter.toLowerCase()));
  if (!calls.data?.length) return null;
  return (
    <section className="space-y-2" aria-label="Judge calls">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="font-semibold">Judge calls ({calls.data.length})</h2>
        <span className="text-xs text-muted-foreground">System prompt, prompt and raw answer of every judge call. Templates: <Link to="/prompts#eval.expert.system" className="underline">Prompts</Link>.</span>
        <Input aria-label="Filter judge calls" placeholder="Filter (unit, scorer, judge)…" className="glass-input ml-auto h-8 w-64" value={filter} onChange={(e) => setFilter(e.target.value)} />
      </div>
      <div className="max-h-96 overflow-auto rounded-lg border border-border">
        <table className="w-full text-sm">
          <thead className="sticky top-0 bg-card"><tr className="border-b border-border text-left text-muted-foreground"><th className="p-2">Unit</th><th className="p-2">Scorer</th><th className="p-2">Judge</th><th className="p-2">Call</th><th className="p-2" /></tr></thead>
          <tbody>
            {rows.slice(0, 300).map((c) => (
              <tr key={`${c.unit_id}-${c.judge}-${c.call}-${c.call_sha256}`} className="border-b border-border/50">
                <td className="p-2 font-mono text-xs">{c.unit_id}</td>
                <td className="p-2">{c.scorer}</td>
                <td className="p-2">{c.judge}</td>
                <td className="p-2 font-mono text-xs">{c.call}</td>
                <td className="p-1 text-right">
                  <PromptButton queryKey={["judge", id, c.call_sha256]} load={() => evalApi.judgeCall(id, c.call_sha256)} title={`${c.scorer} · ${c.judge} · ${c.call} · ${c.unit_id}`} label="View" />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows.length > 300 && <p className="text-xs text-muted-foreground">First 300 of {rows.length}; use the filter.</p>}
    </section>
  );
}

// ---- export (FR-28) ----------------------------------------------------------------------------------------

function ExportTab({ id }: { id: string }) {
  const status = useQuery({ queryKey: ["eval", "status", id], queryFn: () => evalApi.status(id) });
  const m = status.data?.manifest;
  return (
    <div className="space-y-3 text-sm">
      <p>The archive holds the manifest, all LCO exports, the recorded model answers, the judge answers, every score record and one CSV per scorer.</p>
      <Button asChild>
        <a href={evalApi.exportUrl(id)} download={`${id}.zip`}><Download className="mr-1 h-4 w-4" /> Download {id}.zip</a>
      </Button>
      {m && (
        <SimpleTable
          columns={["Manifest", "Value"]}
          rows={[["hash", m.hash], ["commit", m.commit ?? "unknown"], ["generator models", JSON.stringify(m.generator_models)], ["judge models", JSON.stringify(m.judge_models)]]}
        />
      )}
    </div>
  );
}

function SimpleTable({ columns, rows }: { columns: string[]; rows: string[][] }) {
  return (
    <div className="overflow-auto rounded-lg border border-border">
      <table className="w-full text-sm">
        <thead><tr className="border-b border-border text-left text-muted-foreground">{columns.map((c) => <th key={c} className="p-2 font-medium">{c}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => <tr key={i} className="border-b border-border/50">{r.map((c, k) => <td key={k} className="p-2 tabular-nums">{c}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}
