import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Pause, Play, Square } from "lucide-react";
import { toast } from "sonner";
import { ExperimentForm } from "@/components/eval/ExperimentForm";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { notifyError } from "@/hooks/useAction";
import { useSettings } from "@/hooks/useSettings";
import { evalApi, evalKeyHeaders } from "@/lib/api";
import { formatNumber } from "@/lib/format";
import type { EvalDryRun, EvalExperiment, Project } from "@/lib/types";
import { SELECT, NoExperiment, SimpleTable } from "@/components/eval/shared";

// ---- experiments (FR-13 - FR-15) ---------------------------------------------------------------------

export function ExperimentsTab({ current, project, onSelect, onProgress }: { current: string; project: Project | null; onSelect: (id: string) => void; onProgress: () => void }) {
  const { settings } = useSettings();
  const keyHeaders = evalKeyHeaders(settings.providers);
  const experiments = useQuery({ queryKey: ["eval", "experiments", project?.project_id ?? ""], queryFn: () => evalApi.experiments(project?.project_id) });
  const providers = useQuery({ queryKey: ["eval", "providers", Object.keys(keyHeaders).join()], queryFn: () => evalApi.providers(keyHeaders) });
  const exp = experiments.data?.find((x) => x.id === current);
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <CreateExperiment project={project} providers={providers.data ?? {}} onSelect={onSelect} />
      <section className="space-y-3 rounded-lg border border-border p-4" aria-label="Selected experiment">
        {/* keyed: pilot, budget and dry run belong to one experiment and start fresh for another */}
        {!exp ? <NoExperiment /> : <ExperimentControls key={exp.id} exp={exp} keyHeaders={keyHeaders} onProgress={onProgress} />}
      </section>
    </div>
  );
}

/** New experiment from a template; after a successful create the ID and the settings start fresh. */
function CreateExperiment({ project, providers, onSelect }: { project: Project | null; providers: Record<string, boolean>; onSelect: (id: string) => void }) {
  const client = useQueryClient();
  const templates = useQuery({ queryKey: ["eval", "templates"], queryFn: evalApi.templates });
  const [template, setTemplate] = useState("Q1");
  const [expId, setExpId] = useState("");
  const [formKey, setFormKey] = useState(0); // a new key resets the settings form to the template
  const tpl = templates.data?.find((t) => t.id === template);

  const create = async (overrides: Record<string, unknown>) => {
    try {
      const created = await evalApi.create(template, expId.trim() || null, overrides, project?.project_id ?? null);
      toast.success(`Experiment ${created.id} created`);
      setExpId("");
      setFormKey((k) => k + 1);
      onSelect(created.id);
      await client.invalidateQueries({ queryKey: ["eval"] });
    } catch (error) {
      notifyError(error);
    }
  };

  return (
    <section className="space-y-3 rounded-lg border border-border p-4" aria-label="Create experiment">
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
      {tpl && <ExperimentForm key={`${tpl.id}:${formKey}`} tpl={tpl} providers={providers} onCreate={create} />}
      <div className="pt-2 text-sm">
        <p className="font-medium">Providers available for generators and judges</p>
        <div className="mt-1 flex flex-wrap gap-2">
          {Object.entries(providers).map(([p, ok]) => (
            <Badge key={p} variant={ok ? "default" : "outline"}>{p}: {ok ? "ready" : "no key"}</Badge>
          ))}
        </div>
        <p className="mt-1 text-xs text-muted-foreground">Keys from the settings (gear icon) are sent with each start; the server never stores them.</p>
      </div>
    </section>
  );
}

const CONTROL_DEFAULTS = { pilot: true, budget: "" };

/**
 * Start, pause and cancel one experiment. The dry run belongs to the pilot setting and budget it was made
 * with: changing either drops it (Start needs a new one), and after Start, Pause or Cancel every field
 * returns to its default, so a restart never reuses an old estimate or budget.
 */
function ExperimentControls({ exp, keyHeaders, onProgress }: { exp: EvalExperiment; keyHeaders: Record<string, string>; onProgress: () => void }) {
  const client = useQueryClient();
  const [pilot, setPilot] = useState(CONTROL_DEFAULTS.pilot);
  const [budget, setBudget] = useState(CONTROL_DEFAULTS.budget);
  const [dry, setDry] = useState<EvalDryRun | null>(null);
  const [busy, setBusy] = useState(false);
  const reset = () => {
    setPilot(CONTROL_DEFAULTS.pilot);
    setBudget(CONTROL_DEFAULTS.budget);
    setDry(null);
  };
  const act = async (fn: () => Promise<unknown>, message: string) => {
    setBusy(true);
    try {
      await fn();
      toast.success(message);
      reset();
      await client.invalidateQueries({ queryKey: ["eval"] });
    } catch (error) {
      notifyError(error);
    } finally {
      setBusy(false);
    }
  };
  const tokens = budget.trim() ? Number(budget) : null;
  const budgetInvalid = tokens !== null && (!Number.isFinite(tokens) || tokens <= 0);

  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="font-semibold">{exp.id}</h2>
        <Badge variant="outline">{exp.status}</Badge>
        <span className="text-sm text-muted-foreground">{exp.title}</span>
      </div>
      <p className="text-xs text-muted-foreground">Conditions: {exp.conditions.map((c) => c.id).join(", ")} · cases {exp.cases.join(", ") || "–"}</p>
      <div className="flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={pilot} onChange={(e) => { setPilot(e.target.checked); setDry(null); }} /> Pilot (one case, one repetition)
        </label>
        <Input aria-label="Token budget" placeholder="Token budget (optional)" value={budget} onChange={(e) => { setBudget(e.target.value); setDry(null); }} className="w-48" aria-invalid={budgetInvalid} />
        {budgetInvalid && <span className="text-xs text-destructive">a positive number of tokens</span>}
      </div>
      <div className="flex flex-wrap gap-2">
        <Button variant="outline" disabled={busy} onClick={async () => { try { setDry(await evalApi.dryRun(exp.id, pilot)); } catch (e) { notifyError(e); } }}>Dry run</Button>
        <Button
          disabled={!dry || busy || budgetInvalid}
          title={dry ? undefined : "Run the dry run first (FR-14)"}
          onClick={() => act(async () => { await evalApi.start(exp.id, pilot, tokens ? { tokens, currency: null } : null, keyHeaders); onProgress(); }, pilot ? "Pilot started" : "Experiment started")}
        >
          <Play className="mr-1 h-4 w-4" /> {pilot ? "Start pilot" : "Start"}
        </Button>
        <Button variant="outline" disabled={busy} onClick={() => act(() => evalApi.pause(exp.id), "Paused")}><Pause className="mr-1 h-4 w-4" /> Pause</Button>
        <Button variant="outline" disabled={busy} onClick={() => act(() => evalApi.cancel(exp.id), "Cancelled")}><Square className="mr-1 h-4 w-4" /> Cancel</Button>
      </div>
      {dry && <DryRunView dry={dry} />}
    </>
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
