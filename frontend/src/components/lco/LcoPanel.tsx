import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ChevronDown, ChevronRight, Download, Lock, Search } from "lucide-react";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { DecisionChip, ElementChip } from "@/components/common/Chips";
import { EmptyState, SectionTitle } from "@/components/common/Feedback";
import { CodeView } from "@/components/common/CodeView";
import { QuestionItem } from "@/components/common/QuestionItem";
import { Pill, StageStatusChip, ValidationChip } from "@/components/common/StatusChip";
import { DecisionTable } from "@/components/stage/DecisionsPanel";
import type { LcoTab } from "@/hooks/useWorkspace";
import { useArtifactContent } from "@/hooks/useRun";
import { api } from "@/lib/api";
import { attributeArtifact } from "@/lib/attribution";
import { matches } from "@/lib/elements";
import { PromptButton } from "@/components/common/PromptView";
import { formatNumber, formatTime, shortSha } from "@/lib/format";
import { STAGE_LABEL, STAGES, type LCO, type StageArtifact, type StageId } from "@/lib/types";
import { cn } from "@/lib/utils";

const TABS: { id: LcoTab; label: string }[] = [
  { id: "overview", label: "Overview" },
  { id: "decisions", label: "Decisions" },
  { id: "questions", label: "Questions" },
  { id: "glossary", label: "Glossary" },
  { id: "artifacts", label: "Artifacts" },
  { id: "digests", label: "Digests" },
  { id: "gates", label: "Gate log" },
  { id: "tokens", label: "Tokens" },
  { id: "context", label: "Next context" },
];

/** LCO viewer (UI spec §8): context panel and full-screen page. */
export function LcoPanel({ lco, tab, onTab, focus }: { lco: LCO; tab: LcoTab; onTab: (t: LcoTab) => void; focus?: string | null }) {
  return (
    <Tabs value={tab} onValueChange={(v) => onTab(v as LcoTab)}>
      <TabsList className="h-auto flex-wrap justify-start">
        {TABS.map((t) => (
          <TabsTrigger key={t.id} value={t.id} className="text-xs">
            {t.label}
          </TabsTrigger>
        ))}
      </TabsList>
      <div className="mt-3">
        <TabsContent value="overview"><Overview lco={lco} /></TabsContent>
        <TabsContent value="decisions"><Decisions lco={lco} focus={focus} /></TabsContent>
        <TabsContent value="questions"><Questions lco={lco} /></TabsContent>
        <TabsContent value="glossary"><Glossary lco={lco} /></TabsContent>
        <TabsContent value="artifacts"><Artifacts lco={lco} /></TabsContent>
        <TabsContent value="digests"><Digests lco={lco} /></TabsContent>
        <TabsContent value="gates"><GateLog lco={lco} /></TabsContent>
        <TabsContent value="tokens"><Tokens lco={lco} /></TabsContent>
        <TabsContent value="context"><NextContext lco={lco} /></TabsContent>
      </div>
    </Tabs>
  );
}

function Overview({ lco }: { lco: LCO }) {
  return (
    <div className="space-y-4 text-sm">
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
        <dt className="text-muted-foreground">Run</dt>
        <dd className="font-mono text-xs break-all">{lco.run_id}</dd>
        {lco.name && (
          <>
            <dt className="text-muted-foreground">Name</dt>
            <dd>{lco.name}</dd>
          </>
        )}
        <dt className="text-muted-foreground">Schema</dt>
        <dd>{lco.schema_version}</dd>
        <dt className="text-muted-foreground">Created</dt>
        <dd>{formatTime(lco.created_at)}</dd>
      </dl>
      <div className="flex flex-wrap gap-2">
        {STAGES.map((s) => (
          <span key={s} className="flex items-center gap-1 text-xs">
            {STAGE_LABEL[s]} <StageStatusChip status={lco.stage_status[s]} />
          </span>
        ))}
      </div>
      <div className="space-y-1">
        <SectionTitle actions={<Pill><Lock className="h-3 w-3" /> immutable</Pill>}>User intent</SectionTitle>
        <p className="max-h-56 overflow-y-auto whitespace-pre-wrap rounded-md border border-border p-2 text-xs">{lco.user_intent.text}</p>
        {lco.user_intent.base_language && (
          <p className="text-xs text-muted-foreground">
            Base language: {lco.user_intent.base_language.language_id} {lco.user_intent.base_language.version} ·{" "}
            {lco.user_intent.base_language.repository}@
            {lco.user_intent.base_language.commit_sha?.slice(0, 12) ?? lco.user_intent.base_language.ref} ·{" "}
            {lco.user_intent.base_language.files.length} files · sha {shortSha(lco.user_intent.base_language.flattened_sha256)}
          </p>
        )}
        {lco.user_intent.attachments.map((a) => (
          <p key={a.sha256} className="text-xs text-muted-foreground">
            📎 {a.filename} · {formatNumber(a.size_bytes)} bytes · sha {shortSha(a.sha256)}
          </p>
        ))}
      </div>
      {(lco.image_descriptions ?? []).length > 0 && (
        <div className="space-y-1">
          <SectionTitle>Images (described as text, D-037)</SectionTitle>
          <ul className="space-y-1 text-xs">
            {(lco.image_descriptions ?? []).map((i) => (
              <li key={i.image_id} className="rounded-md border border-border p-2">
                <a href={api.imageUrl(lco.run_id, i.image_id)} target="_blank" rel="noreferrer" className="font-mono text-primary hover:underline">
                  {i.image_id}
                </a>{" "}
                · stage {STAGE_LABEL[i.stage]} · {i.filename} ·{" "}
                {i.created_by === "human" ? `correction of ${i.supersedes} by ${i.actor}` : `${i.provider} · ${i.model}`} · {formatTime(i.created_at)}
                <p className="mt-1 line-clamp-3 whitespace-pre-wrap text-muted-foreground">{i.text}</p>
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        <Button variant="outline" size="sm" asChild>
          <a href={api.exportUrl(lco.run_id, true)} download={`lco-${lco.run_id}.json`}>
            <Download className="mr-1 h-3.5 w-3.5" /> Export LCO (with blobs)
          </a>
        </Button>
        <Button variant="outline" size="sm" asChild>
          <a href={api.exportUrl(lco.run_id, false)} download={`lco-${lco.run_id}-refs.json`}>
            Export LCO (references only)
          </a>
        </Button>
      </div>
    </div>
  );
}

function FilterSelect({ value, onChange, options, label }: { value: string; onChange: (v: string) => void; options: string[]; label: string }) {
  return (
    <Select value={value} onValueChange={onChange}>
      <SelectTrigger className="h-8 w-36 text-xs" aria-label={label}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {options.map((o) => (
          <SelectItem key={o} value={o} className="text-xs">
            {o === "all" ? `${label}: all` : o}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

function Decisions({ lco, focus }: { lco: LCO; focus?: string | null }) {
  const [stage, setStage] = useState("all");
  const [status, setStatus] = useState("all");
  const [origin, setOrigin] = useState("all");
  const [query, setQuery] = useState("");
  const shown = lco.decisions.filter(
    (d) =>
      (stage === "all" || d.stage === stage) &&
      (status === "all" || d.status === status) &&
      (origin === "all" || d.origin === origin) &&
      (!query ||
        `${d.decision_id} ${d.summary} ${d.rationale}`.toLowerCase().includes(query.toLowerCase()) ||
        d.affected_elements.some((e) => matches(e, query.trim()))),
  );
  if (!lco.decisions.length) return <EmptyState>Decisions appear after the first generation.</EmptyState>;
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-2">
        <FilterSelect label="stage" value={stage} onChange={setStage} options={["all", ...STAGES]} />
        <FilterSelect label="status" value={status} onChange={setStatus} options={["all", "active", "invalidated", "superseded"]} />
        <FilterSelect label="origin" value={origin} onChange={setOrigin} options={["all", "copilot_proposed", "human_directed"]} />
        <div className="relative">
          <Search className="absolute left-2 top-2 h-4 w-4 text-muted-foreground" aria-hidden />
          <Input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="search or element" className="h-8 w-44 pl-7 text-xs" aria-label="Search decisions" />
        </div>
      </div>
      <DecisionTable key={focus ?? "none"} decisions={shown} focus={focus} />
    </div>
  );
}

function Questions({ lco }: { lco: LCO }) {
  const [status, setStatus] = useState("all");
  const shown = lco.open_questions.filter((q) => status === "all" || q.status === status);
  if (!lco.open_questions.length) return <EmptyState>Open questions appear when a copilot cannot decide something on its own.</EmptyState>;
  return (
    <div className="space-y-2">
      <FilterSelect label="status" value={status} onChange={setStatus} options={["all", "open", "resolved", "superseded"]} />
      <ul className="space-y-2 text-sm">
        {shown.map((q) => (
          <QuestionItem key={q.question_id} runId={lco.run_id} question={q} />
        ))}
      </ul>
    </div>
  );
}

function Glossary({ lco }: { lco: LCO }) {
  const [query, setQuery] = useState("");
  if (!lco.glossary.length) return <EmptyState>The glossary is built when a stage is approved.</EmptyState>;
  return (
    <div className="space-y-3">
      <Input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="search" className="h-8 text-xs" aria-label="Search glossary" />
      {STAGES.map((stage) => {
        const entries = lco.glossary.filter((g) => g.stage === stage && `${g.element} ${g.definition}`.toLowerCase().includes(query.toLowerCase()));
        if (!entries.length) return null;
        return (
          <section key={stage} className="space-y-1">
            <SectionTitle>{STAGE_LABEL[stage]}</SectionTitle>
            <ul className="space-y-1 text-xs">
              {entries.map((g) => (
                <li key={g.element} className="flex flex-wrap gap-2">
                  <ElementChip name={g.element} />
                  <span className="text-muted-foreground">{g.kind}</span>
                  <span>{g.definition}</span>
                </li>
              ))}
            </ul>
          </section>
        );
      })}
    </div>
  );
}

function Artifacts({ lco }: { lco: LCO }) {
  const [open, setOpen] = useState<StageArtifact | null>(null);
  const groups = useMemo(() => {
    const map = new Map<string, StageArtifact[]>();
    for (const a of lco.artifacts) map.set(`${a.stage}|${a.kind}`, [...(map.get(`${a.stage}|${a.kind}`) ?? []), a]);
    return [...map.entries()].map(([key, list]) => ({ key, list: list.sort((x, y) => y.version - x.version) }));
  }, [lco.artifacts]);
  if (!groups.length) return <EmptyState>Artifacts appear after the first generation.</EmptyState>;
  return (
    <div className="space-y-3">
      {groups.map(({ key, list }) => {
        const [stage, kind] = key.split("|");
        return (
          <section key={key} className="space-y-1">
            <p className="text-xs font-medium">
              {STAGE_LABEL[stage as StageId]} · <span className="font-mono">{kind}</span>
            </p>
            <ul className="space-y-1">
              {list.map((a) => (
                <li key={a.artifact_id} className="flex flex-wrap items-center gap-2 rounded-md border border-border px-2 py-1 text-xs">
                  <button type="button" className="font-mono hover:text-primary" onClick={() => setOpen(open?.artifact_id === a.artifact_id ? null : a)}>
                    v{a.version}
                  </button>
                  {a.supersedes && <span className="text-muted-foreground">supersedes {a.supersedes.slice(0, 8)}</span>}
                  <ValidationChip result={a.validation} />
                  <span className="text-muted-foreground">{attributeArtifact(lco, a).label}</span>
                  <span className="font-mono text-muted-foreground">{shortSha(a.sha256)}</span>
                  <a className="ml-auto text-primary hover:underline" href={`/v1/runs/${lco.run_id}/artifacts/${a.artifact_id}/content`} download>
                    download
                  </a>
                </li>
              ))}
            </ul>
          </section>
        );
      })}
      {open && <ArtifactPreview runId={lco.run_id} artifact={open} />}
      <p className="text-xs text-muted-foreground">Diffs between two versions: Artifact tab of the stage.</p>
    </div>
  );
}

function ArtifactPreview({ runId, artifact }: { runId: string; artifact: StageArtifact }) {
  const { data } = useArtifactContent(runId, artifact.artifact_id);
  const language = artifact.kind === "mal_source" ? "mal" : artifact.media_type.includes("json") ? "json" : "text";
  return <CodeView value={data ?? ""} language={language} filename={`${artifact.kind}-v${artifact.version}`} height="40vh" />;
}

function Digests({ lco }: { lco: LCO }) {
  if (!lco.digests.length) return <EmptyState>A digest is written when a stage is approved.</EmptyState>;
  return (
    <div className="space-y-3">
      {STAGES.map((stage) => {
        const list = lco.digests.filter((d) => d.stage === stage).sort((a, b) => b.seq - a.seq);
        if (!list.length) return null;
        return (
          <section key={stage} className="space-y-2">
            <SectionTitle>{STAGE_LABEL[stage]}</SectionTitle>
            {list.map((d, i) => {
              const missing = d.key_decision_ids.filter((id) => lco.decisions.find((x) => x.decision_id === id)?.status !== "active");
              return (
                <div key={d.seq} className={cn("space-y-1 rounded-md border p-2 text-xs", i === 0 ? "border-primary/40" : "border-border opacity-70")}>
                  <p className="text-muted-foreground">
                    #{d.seq} {i === 0 ? "(current)" : "(previous)"} · {d.generated_by_model} · {formatTime(d.generated_at)}
                  </p>
                  <p className="text-sm">{d.intent_summary}</p>
                  <div className="flex flex-wrap items-center gap-1">
                    key decisions: {d.key_decision_ids.map((id) => <DecisionChip key={id} id={id} />)}
                  </div>
                  {missing.length > 0 && <p className="text-warn">References decisions that are no longer active: {missing.join(", ")}</p>}
                </div>
              );
            })}
          </section>
        );
      })}
    </div>
  );
}

/** Seconds as "42 s" or "3 min 05 s". */
export function formatDuration(seconds: number): string {
  const s = Math.round(seconds);
  if (s < 60) return `${s} s`;
  return `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, "0")} s`;
}

function GateLog({ lco }: { lco: LCO }) {
  // Time from "ready for gate" to the decision is computed by the backend from LCO timestamps (D-054).
  const timings = useQuery({
    queryKey: ["gate-times", lco.run_id, lco.gate_events.length, lco.artifacts.length],
    queryFn: () => api.gateTimes(lco.run_id),
    enabled: lco.gate_events.length > 0,
  });
  if (!lco.gate_events.length) return <EmptyState>Gate decisions appear here.</EmptyState>;
  const seconds = new Map((timings.data ?? []).map((t) => [t.event_id, t.seconds]));
  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
        <span>Time to decision: from the last passing validation of the stage to the gate event.</span>
        <Button asChild variant="outline" size="sm">
          <a href={api.gateTimesCsvUrl(lco.run_id)} download>
            <Download className="mr-1 h-3.5 w-3.5" /> Gate times CSV
          </a>
        </Button>
      </div>
    <ol className="relative space-y-3 border-l border-border pl-4 text-sm">
      {[...lco.gate_events].reverse().map((e) => (
        <li key={e.event_id}>
          <span className="absolute -left-1.5 mt-1.5 h-3 w-3 rounded-full border border-background bg-primary" aria-hidden />
          <p>
            <strong>{e.action}</strong> gate {STAGES.indexOf(e.stage) + 1} by {e.actor}{e.origin && e.origin !== "api" ? ` (${e.origin})` : ""}
          </p>
          <p className="text-xs text-muted-foreground">
            {e.event_id} · {formatTime(e.timestamp)}
            {seconds.get(e.event_id) != null && <> · decided {formatDuration(seconds.get(e.event_id)!)} after ready</>}
          </p>
          {e.comment && <p className="text-xs">“{e.comment}”</p>}
          {e.invalidated_decision_ids.length > 0 && (
            <p className="flex flex-wrap items-center gap-1 text-xs text-error">
              invalidated: {e.invalidated_decision_ids.map((id) => <DecisionChip key={id} id={id} />)}
            </p>
          )}
          {e.stale_stages.length > 0 && <p className="text-xs text-stale">stale: {e.stale_stages.join(", ")}</p>}
        </li>
      ))}
    </ol>
    </div>
  );
}

function Tokens({ lco }: { lco: LCO }) {
  const totals = useMemo(() => {
    const map = new Map<string, { name: string; input: number; output: number }>();
    for (const e of lco.token_ledger) {
      const key = `${e.stage ?? "–"} · ${e.purpose}`;
      const t = map.get(key) ?? { name: key, input: 0, output: 0 };
      t.input += e.input_tokens;
      t.output += e.output_tokens;
      map.set(key, t);
    }
    return [...map.values()];
  }, [lco.token_ledger]);
  if (!lco.token_ledger.length) return <EmptyState>Every LLM call is recorded here (provider, model, tokens, latency, and the prompt as sent).</EmptyState>;
  const sum = (k: "input_tokens" | "output_tokens" | "cached_tokens") => lco.token_ledger.reduce((s, e) => s + e[k], 0);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3 text-xs">
        <span>input {formatNumber(sum("input_tokens"))}</span>
        <span>output {formatNumber(sum("output_tokens"))}</span>
        <span>cached {formatNumber(sum("cached_tokens"))}</span>
        <Button variant="outline" size="sm" className="ml-auto" asChild>
          <a href={api.ledgerCsvUrl(lco.run_id)} download>
            <Download className="mr-1 h-3.5 w-3.5" /> CSV
          </a>
        </Button>
      </div>
      <div className="h-56" role="img" aria-label="Tokens per stage and purpose">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={totals} layout="vertical" margin={{ left: 40 }}>
            <CartesianGrid stroke="#2e2e2e" />
            <XAxis type="number" stroke="#8c8c8c" fontSize={10} />
            <YAxis type="category" dataKey="name" stroke="#8c8c8c" fontSize={10} width={130} />
            <Tooltip contentStyle={{ background: "#1a1a1a", border: "1px solid #2e2e2e" }} />
            <Bar dataKey="input" stackId="a" fill="#22c55e" name="input" />
            <Bar dataKey="output" stackId="a" fill="#38bdf8" name="output" />
          </BarChart>
        </ResponsiveContainer>
      </div>
      <div className="max-h-72 overflow-auto rounded-md border border-border">
        <table className="w-full text-xs">
          <thead className="sticky top-0 bg-card text-left text-muted-foreground">
            <tr>
              <th className="px-2 py-1">Stage</th>
              <th className="px-2 py-1">Purpose</th>
              <th className="px-2 py-1">Model</th>
              <th className="px-2 py-1 text-right">In</th>
              <th className="px-2 py-1 text-right">Out</th>
              <th className="px-2 py-1 text-right">Cached</th>
              <th className="px-2 py-1 text-right">ms</th>
              <th className="px-2 py-1">Try</th>
              <th className="px-2 py-1">OK</th>
              <th className="px-2 py-1">Prompt</th>
            </tr>
          </thead>
          <tbody>
            {lco.token_ledger.map((e, i) => (
              <tr key={i} className="border-t border-border">
                <td className="px-2 py-1">{e.stage ?? "–"}</td>
                <td className="px-2 py-1">{e.purpose}</td>
                <td className="px-2 py-1 font-mono">{e.provider} · {e.model}</td>
                <td className="px-2 py-1 text-right">{e.input_tokens}</td>
                <td className="px-2 py-1 text-right">{e.output_tokens}</td>
                <td className="px-2 py-1 text-right">{e.cached_tokens}</td>
                <td className="px-2 py-1 text-right">{e.latency_ms}</td>
                <td className="px-2 py-1">{e.attempt}</td>
                <td className="px-2 py-1">{e.succeeded ? "✓" : "✗"}</td>
                <td className="px-1 py-0.5">
                  <PromptButton
                    queryKey={["ledger", lco.run_id, i, e.call_sha256]}
                    load={() => api.ledgerCall(lco.run_id, i)}
                    title={`${e.stage ?? "run"} · ${e.purpose} · attempt ${e.attempt}`}
                    disabled={!e.call_sha256}
                    label="View"
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

/** What the next copilot receives: sections with tier and estimated tokens (§8). */
function NextContext({ lco }: { lco: LCO }) {
  const next = STAGES.find((s) => lco.stage_status[s] !== "approved") ?? "simulation";
  const [stage, setStage] = useState<StageId>(next);
  const [open, setOpen] = useState<string | null>(null);
  const invalidated = lco.decisions.filter((d) => d.status !== "active").map((d) => d.decision_id);
  const { data, error } = useQuery({ queryKey: ["context", lco.run_id, stage, lco.decisions.length, lco.gate_events.length, lco.digests.length], queryFn: () => api.context(lco.run_id, stage) });
  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2 text-xs">
        <span className="text-muted-foreground">context for</span>
        <FilterSelect label="stage" value={stage} onChange={(v) => setStage(v as StageId)} options={[...STAGES]} />
        {data && <span className="ml-auto">≈ {formatNumber(data.total_est_tokens)} tokens</span>}
      </div>
      {error && <EmptyState>The context cannot be assembled yet.</EmptyState>}
      {data?.sections.map((s) => {
        const expanded = open === s.name;
        const leaked = invalidated.filter((id) => s.content.includes(id));
        return (
          <div key={s.name} className="rounded-md border border-border">
            <button type="button" className="flex w-full items-center gap-2 px-2 py-1.5 text-left text-xs" onClick={() => setOpen(expanded ? null : s.name)} aria-expanded={expanded}>
              {expanded ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
              <span className="font-medium">{s.name}</span>
              <Pill>{s.tier === 9 ? "task" : `Tier ${s.tier}`}</Pill>
              <span className="ml-auto text-muted-foreground">≈ {formatNumber(s.est_tokens)} tokens</span>
            </button>
            {expanded && <pre className="max-h-80 overflow-auto whitespace-pre-wrap border-t border-border p-2 text-[11px]">{s.content}</pre>}
            {leaked.length > 0 && <p className="px-2 pb-1 text-xs text-error">contains invalidated or superseded {leaked.join(", ")}</p>}
          </div>
        );
      })}
      {invalidated.length > 0 && data && !data.sections.some((s) => invalidated.some((id) => s.content.includes(id))) && (
        <p className="text-xs text-ok">
          Invalidated and superseded decisions ({invalidated.join(", ")}) are absent from the assembled context.
        </p>
      )}
    </div>
  );
}
