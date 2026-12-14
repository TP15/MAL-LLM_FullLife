import { useEffect, useMemo, useState } from "react";
import { FlaskConical, WifiOff } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  buildOverrides,
  FACTOR_KEYS,
  FACTOR_OPTIONS,
  FAKE_JUDGES,
  factorApplies,
  fromTemplate,
  JUDGES,
  offline,
  plan,
  problems,
  type ExperimentFormState,
  type FactorKey,
} from "@/lib/experimentForm";
import type { EvalTemplate } from "@/lib/types";

const FACTOR_LABEL: Record<FactorKey, { title: string; help: string }> = {
  provider: { title: "Generator models", help: "Which model generates. Several = each one is compared." },
  model: { title: "Generator model size", help: "main = the provider's main model; cheap = its cheaper model (repair loop: first attempts fail more often)." },
  pipeline: { title: "Pipeline", help: "copilot = new stage-1 copilot; baseline = historical MAL-LLM process (ER 2025)." },
  repair: { title: "Repair loop", help: "Number of repair rounds after a failed validation, and how: patch (JSON-Patch) or full (regenerate). default = server setting." },
  retrieval: { title: "Retrieval (CAPEC knowledge)", help: "on / off / default (server setting)." },
  context_mode: { title: "Context of the downstream copilots", help: "full = LCO with decisions and digests; artifact_only = only the artefacts; no_decisions = without design decisions." },
};

const VALUE_LABEL: Record<string, string> = {
  main: "model from the settings",
  fake: "fake (offline, recorded answers)",
  default: "server default",
  "fake-a": "fake-a (offline)",
  "fake-b": "fake-b (offline)",
  "fake-c": "fake-c (offline)",
};

function CheckGroup({ label, help, options, value, onChange, ready }: {
  label: string;
  help?: string;
  options: string[];
  value: string[];
  onChange: (next: string[]) => void;
  ready?: Record<string, boolean>;
}) {
  const toggle = (option: string) =>
    onChange(value.includes(option) ? value.filter((v) => v !== option) : options.filter((o) => o === option || value.includes(o)));
  return (
    <fieldset className="space-y-1">
      <legend className="text-sm font-medium">{label}</legend>
      {help && <p className="text-xs text-muted-foreground">{help}</p>}
      <div className="flex flex-wrap gap-x-4 gap-y-1">
        {options.map((option) => {
          const noKey = ready && ready[option] === false;
          return (
            <label key={option} className="flex items-center gap-1.5 text-sm">
              <input type="checkbox" checked={value.includes(option)} onChange={() => toggle(option)} />
              <span>{VALUE_LABEL[option] ?? option}</span>
              {noKey && <Badge variant="outline" className="text-[10px]" title="No API key for this provider in the settings or on the server">no key</Badge>}
            </label>
          );
        })}
      </div>
    </fieldset>
  );
}

// factors most experiments keep as in the template; shown behind a disclosure (D-064)
const ADVANCED: FactorKey[] = ["model", "repair", "retrieval", "context_mode"];

/** Settings of a new experiment as a form; the result is the override object of the API (owner feedback). */
export function ExperimentForm({ tpl, providers, onCreate }: {
  tpl: EvalTemplate;
  providers: Record<string, boolean>;
  onCreate: (overrides: Record<string, unknown>) => Promise<void>;
}) {
  const [form, setForm] = useState<ExperimentFormState>(() => fromTemplate(tpl));
  const [busy, setBusy] = useState(false);
  useEffect(() => setForm(fromTemplate(tpl)), [tpl]);
  const overrides = useMemo(() => buildOverrides(tpl, form), [tpl, form]);
  const units = plan(tpl, form);
  const issues = problems(tpl, form);
  const generates = tpl.generation === "stage1" || tpl.generation === "lifecycle";
  const ready: Record<string, boolean> = { ...providers, main: true, fake: true };
  const judgeOptions = [...JUDGES, ...FAKE_JUDGES];
  const factorKeys = FACTOR_KEYS.filter((k) => factorApplies(k, tpl.generation) || (tpl.factors[k] ?? []).length > 1);
  const setFactor = (key: FactorKey, next: string[]) => setForm((f) => ({ ...f, factors: { ...f.factors, [key]: next } }));
  const isOffline = form.factors.provider.join() === "fake" && (!tpl.judges.length || form.judges.every((j) => j.startsWith("fake")));

  const submit = async () => {
    setBusy(true);
    try {
      await onCreate(overrides);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4" aria-label="Experiment settings">
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" size="sm" variant="outline" onClick={() => setForm(fromTemplate(tpl))}>
          <FlaskConical className="mr-1 h-4 w-4" /> As in the template
        </Button>
        <Button type="button" size="sm" variant={isOffline ? "default" : "outline"} onClick={() => setForm(offline(form, tpl))} title="Fake generator and fake judges, one repetition: tries out the workflow without model calls or cost. The numbers say nothing about any model.">
          <WifiOff className="mr-1 h-4 w-4" /> Offline test (no cost)
        </Button>
      </div>

      <section className="space-y-4" aria-labelledby="exp-design">
      <h4 id="exp-design" className="label-quiet border-b border-border pb-1">Design</h4>
      <div className="flex flex-wrap items-end gap-4">
        <div className="space-y-1">
          <Label htmlFor="exp-reps">Repetitions</Label>
          <Input
            id="exp-reps"
            type="number"
            min={1}
            max={50}
            className="w-28"
            value={form.repetitions}
            onChange={(e) => setForm((f) => ({ ...f, repetitions: Math.max(0, Math.floor(Number(e.target.value) || 0)) }))}
          />
        </div>
        <p className="pb-2 text-xs text-muted-foreground">Each repetition runs every case under every condition again (variance of the model).</p>
      </div>

      {tpl.cases.length > 0 && (
        <CheckGroup label="Cases" help="Details and documents under Evaluation › Reference cases." options={tpl.cases} value={form.cases} onChange={(cases) => setForm((f) => ({ ...f, cases }))} />
      )}

      {generates &&
        factorKeys.filter((key) => !ADVANCED.includes(key)).map((key) => {
          const options = [...new Set([...FACTOR_OPTIONS[key], ...(tpl.factors[key] ?? [])])];
          return (
            <CheckGroup
              key={key}
              label={FACTOR_LABEL[key].title}
              help={FACTOR_LABEL[key].help}
              options={options}
              value={form.factors[key]}
              onChange={(next) => setFactor(key, next)}
              ready={key === "provider" ? ready : undefined}
            />
          );
        })}

      {generates && factorKeys.some((key) => ADVANCED.includes(key)) && (
        <details className="rounded-lg border border-border px-3 py-2" open={factorKeys.some((key) => ADVANCED.includes(key) && (form.factors[key] ?? []).length > 1)}>
          <summary className="cursor-pointer text-sm font-medium">Advanced: model size, repair loop, retrieval and context</summary>
          <div className="mt-3 space-y-4">
            {factorKeys
              .filter((key) => ADVANCED.includes(key))
              .map((key) => {
                const options = [...new Set([...FACTOR_OPTIONS[key], ...(tpl.factors[key] ?? [])])];
                return (
                  <CheckGroup
                    key={key}
                    label={FACTOR_LABEL[key].title}
                    help={FACTOR_LABEL[key].help}
                    options={options}
                    value={form.factors[key]}
                    onChange={(next) => setFactor(key, next)}
                  />
                );
              })}
          </div>
        </details>
      )}
      </section>

      <section className="space-y-4" aria-labelledby="exp-scoring">
      <h4 id="exp-scoring" className="label-quiet border-b border-border pb-1">Scoring</h4>
      {tpl.judges.length > 0 ? (
        <CheckGroup
          label="Judges"
          help="One judge per model family; agreement (alpha) and the headline (mean of the other families) need all three. Fewer judges cost less."
          options={judgeOptions}
          value={form.judges}
          onChange={(judges) => setForm((f) => ({ ...f, judges }))}
          ready={{ ...providers, "fake-a": true, "fake-b": true, "fake-c": true }}
        />
      ) : (
        <p className="text-xs text-muted-foreground">No judges: the scorers of this template ({tpl.scorers.join(", ")}) are deterministic.</p>
      )}
      </section>

      <div className="rounded-lg border border-border bg-card p-3 text-sm" aria-label="Plan">
        {generates ? (
          <p>
            <span className="font-medium">{units.units} units</span> = {form.cases.length} case(s) × {units.conditions} condition(s) × {form.repetitions} repetition(s)
            {tpl.judges.length > 0 && <> · each scored by {form.judges.length} judge(s)</>}
            . The dry run shows calls, tokens and cost before anything starts.
          </p>
        ) : (
          <p>This template generates nothing: it {tpl.generation === "none" ? "scores the stored ER 2025 outputs" : tpl.generation === "replay" ? "replays recorded runs offline" : "analyses the runs of other experiments"}.</p>
        )}
        {issues.map((p) => <p key={p} className="text-error">{p}</p>)}
        <details className="mt-2 text-xs text-muted-foreground">
          <summary className="cursor-pointer">Changes to the template as sent to the server</summary>
          <pre className="mt-1 whitespace-pre-wrap font-mono">{Object.keys(overrides).length ? JSON.stringify(overrides, null, 2) : "none – the template runs as it is"}</pre>
        </details>
      </div>

      <Button onClick={submit} disabled={busy || issues.length > 0}>{busy ? "Creating…" : "Create experiment"}</Button>
    </div>
  );
}
