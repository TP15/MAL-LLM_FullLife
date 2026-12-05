import { useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Download, FlaskConical, Pause, Play, Square } from "lucide-react";
import { toast } from "sonner";
import { AppHeader } from "@/components/layout/AppHeader";
import { Banner, EmptyState } from "@/components/common/Feedback";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { notifyError } from "@/hooks/useAction";
import { useSettings } from "@/hooks/useSettings";
import { evalApi, evalKeyHeaders } from "@/lib/api";
import { formatNumber } from "@/lib/format";
import type { EvalDryRun, EvalExperiment, EvalTable } from "@/lib/types";

const SELECT = "h-9 rounded-md border border-input bg-background px-2 text-sm";

/** Evaluation section (WP7 FR-32 - FR-35): cases, experiments, progress, results, judges, export. */
export default function EvalPage() {
  const [selected, setSelected] = useState<string>("");
  const [tab, setTab] = useState("experiments");
  const experiments = useQuery({ queryKey: ["eval", "experiments"], queryFn: evalApi.experiments, refetchInterval: 5000 });
  const current = selected || experiments.data?.[0]?.id || "";
  return (
    <div className="min-h-screen">
      <AppHeader />
      <div className="mx-auto max-w-workspace space-y-4 px-4 py-6">
        <div className="flex flex-wrap items-center gap-3">
          <FlaskConical className="h-5 w-5 text-primary" aria-hidden />
          <h1 className="text-xl font-semibold">Evaluation</h1>
          <span className="text-sm text-muted-foreground">Experiments Q1–Q10: historical MAL-LLM process vs. the new copilots on the reference cases</span>
          <div className="ml-auto flex items-center gap-2">
            <Label htmlFor="eval-exp" className="text-sm text-muted-foreground">Experiment</Label>
            <select id="eval-exp" className={SELECT} value={current} onChange={(e) => setSelected(e.target.value)}>
              {(experiments.data ?? []).map((x) => (
                <option key={x.id} value={x.id}>{x.id} · {x.status}</option>
              ))}
              {!experiments.data?.length && <option value="">none yet</option>}
            </select>
          </div>
        </div>
        <Tabs value={tab} onValueChange={setTab}>
          <TabsList>
            {["cases", "experiments", "progress", "results", "judges", "export"].map((t) => (
              <TabsTrigger key={t} value={t} className="capitalize">{t}</TabsTrigger>
            ))}
          </TabsList>
          <TabsContent value="cases"><CasesTab /></TabsContent>
          <TabsContent value="experiments">
            <ExperimentsTab current={current} onSelect={(id) => { setSelected(id); }} onProgress={() => setTab("progress")} />
          </TabsContent>
          <TabsContent value="progress">{current ? <ProgressTab id={current} /> : <NoExperiment />}</TabsContent>
          <TabsContent value="results">{current ? <ResultsTab id={current} all={experiments.data ?? []} /> : <NoExperiment />}</TabsContent>
          <TabsContent value="judges">{current ? <JudgesTab id={current} /> : <NoExperiment />}</TabsContent>
          <TabsContent value="export">{current ? <ExportTab id={current} /> : <NoExperiment />}</TabsContent>
        </Tabs>
      </div>
    </div>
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
            <p className="text-sm text-muted-foreground">{detail.data.description}</p>
            <div className="flex flex-wrap gap-2">
              {(detail.data.files ?? []).map((f) => (
                <Button key={f.name} size="sm" variant={file === f.name ? "default" : "outline"} onClick={() => setFile(f.name)}>
                  {f.role}: {f.name}
                </Button>
              ))}
            </div>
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

// ---- experiments (FR-13 - FR-15) ---------------------------------------------------------------------

function ExperimentsTab({ current, onSelect, onProgress }: { current: string; onSelect: (id: string) => void; onProgress: () => void }) {
  const client = useQueryClient();
  const { settings } = useSettings();
  const keyHeaders = evalKeyHeaders(settings.providers);
  const templates = useQuery({ queryKey: ["eval", "templates"], queryFn: evalApi.templates });
  const experiments = useQuery({ queryKey: ["eval", "experiments"], queryFn: evalApi.experiments });
  const providers = useQuery({ queryKey: ["eval", "providers", Object.keys(keyHeaders).join()], queryFn: () => evalApi.providers(keyHeaders) });
  const [template, setTemplate] = useState("Q1");
  const [expId, setExpId] = useState("");
  const [overrides, setOverrides] = useState("");
  const [pilot, setPilot] = useState(true);
  const [budget, setBudget] = useState("");
  const [dry, setDry] = useState<EvalDryRun | null>(null);
  const exp = experiments.data?.find((x) => x.id === current);
  const tpl = templates.data?.find((t) => t.id === template);
  const refresh = () => client.invalidateQueries({ queryKey: ["eval"] });

  const create = async () => {
    try {
      const parsed = overrides.trim() ? JSON.parse(overrides) : {};
      const created = await evalApi.create(template, expId.trim() || null, parsed);
      toast.success(`Experiment ${created.id} created`);
      onSelect(created.id);
      await refresh();
    } catch (error) {
      if (error instanceof SyntaxError) toast.error("Overrides must be JSON");
      else notifyError(error);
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
        <Textarea
          aria-label="Overrides (JSON)"
          placeholder='Overrides as JSON, e.g. {"repetitions": 1, "factors": {"provider": ["fake"]}, "judges": ["fake-a", "fake-b", "fake-c"]}'
          value={overrides}
          onChange={(e) => setOverrides(e.target.value)}
          rows={3}
        />
        <Button onClick={create}>Create</Button>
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

function ProgressTab({ id }: { id: string }) {
  const status = useQuery({
    queryKey: ["eval", "status", id],
    queryFn: () => evalApi.status(id),
    refetchInterval: (q) => (q.state.data?.status === "running" ? 2000 : false),
  });
  const s = status.data;
  if (!s) return <p className="text-sm text-muted-foreground">Loading…</p>;
  const units = s.unit_list ?? [];
  return (
    <div className="space-y-4">
      {s.message && <Banner tone={s.status === "paused" ? "warn" : "info"} title={`${s.status}: ${s.message}`} />}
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
      <div className="overflow-auto rounded-lg border border-border">
        <table className="w-full text-sm">
          <thead><tr className="border-b border-border text-left text-muted-foreground"><th className="p-2">Unit</th><th className="p-2">Status</th><th className="p-2">Outcome</th><th className="p-2">Tokens</th><th className="p-2">Run</th></tr></thead>
          <tbody>
            {units.map((u) => (
              <tr key={u.unit_id} className="border-b border-border/50">
                <td className="p-2 font-mono text-xs">{u.unit_id}{u.pilot ? " (pilot)" : ""}</td>
                <td className="p-2">{u.status}</td>
                <td className="p-2 text-xs">{u.outcome ?? "–"}</td>
                <td className="p-2">{formatNumber(u.tokens)}</td>
                <td className="p-2">{u.run_id ? <Link className="text-primary underline" to={`/runs/${u.run_id}/dsl`}>open</Link> : "–"}</td>
              </tr>
            ))}
          </tbody>
        </table>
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
  const result = useQuery({ queryKey: ["eval", "table", id, table, rescored], queryFn: () => evalApi.table(id, table, rescored || null) });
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
        {(["csv", "md", "tex"] as const).map((f) => (
          <a key={f} className="text-sm text-primary underline" href={evalApi.tableUrl(id, table, f, rescored || null)} download={`table_${table}_${id}.${f}`}>{f.toUpperCase()}</a>
        ))}
      </div>
      {result.error && <Banner tone="error" title="The table could not be built">{String((result.error as Error).message)}</Banner>}
      {t && (
        <>
          <h2 className="font-semibold">Table {t.id}. {t.title}</h2>
          <SimpleTable columns={t.columns} rows={t.rows} />
          <div className="text-xs text-muted-foreground">{t.footer.map((f) => <p key={f}>{f}</p>)}</div>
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
    </div>
  );
}

// ---- export (FR-28) ----------------------------------------------------------------------------------------

function ExportTab({ id }: { id: string }) {
  const status = useQuery({ queryKey: ["eval", "status", id], queryFn: () => evalApi.status(id) });
  const m = status.data?.manifest;
  return (
    <div className="space-y-3 text-sm">
      <p>The archive holds the manifest, all LCO exports, the recorded model answers, the judge answers, every score record and one CSV per scorer.</p>
      <a href={evalApi.exportUrl(id)} download={`${id}.zip`}>
        <Button><Download className="mr-1 h-4 w-4" /> Download {id}.zip</Button>
      </a>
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
