import { useEffect, useMemo, useRef, useState } from "react";
import { Download, GitCompare, Pencil } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { CodeView, type CodeViewHandle } from "@/components/common/CodeView";
import { DiffView } from "@/components/common/DiffView";
import { EmptyState, SectionTitle } from "@/components/common/Feedback";
import { ElementChip } from "@/components/common/Chips";
import { QuestionItem } from "@/components/common/QuestionItem";
import { ValidationChip } from "@/components/common/StatusChip";
import { InstanceViews } from "@/components/instance/InstanceViews";
import { LanguageGraph } from "@/components/language/LanguageGraph";
import { parseLanguage } from "@/lib/language";
import { ConfigForm } from "@/components/simulation/ConfigForm";
import { notifyError } from "@/hooks/useAction";
import { useArtifactContent, useRefreshRun } from "@/hooks/useRun";
import { useSettings } from "@/hooks/useSettings";
import { api } from "@/lib/api";
import { attributeArtifact } from "@/lib/attribution";
import { formatTime, shortSha } from "@/lib/format";
import type { LCO, StageArtifact, StageId } from "@/lib/types";
import { cn } from "@/lib/utils";
import { PRIMARY_KIND, versions } from "./stageConfig";

function pretty(text: string | undefined): string {
  if (text === undefined) return "";
  try {
    return JSON.stringify(JSON.parse(text), null, 2);
  } catch {
    return text;
  }
}

export function ArtifactPanel({ lco, stage, pendingLine, onLineShown }: { lco: LCO; stage: StageId; pendingLine: number | null; onLineShown: () => void }) {
  // stage 1 opens on the language graph (D-064); .mal and JSON stay one click away
  const [format, setFormat] = useState<"graph" | "mal" | "json">(stage === "dsl" ? "graph" : "mal");
  const kind = stage === "dsl" && format !== "mal" ? "mal_json" : PRIMARY_KIND[stage];
  const all = versions(lco, stage, kind);
  const [selected, setSelected] = useState<string | null>(null);
  const [compare, setCompare] = useState<string[]>([]);
  const current = all.find((a) => a.artifact_id === selected) ?? all[0];
  const { data: content } = useArtifactContent(lco.run_id, current?.artifact_id);
  const code = useRef<CodeViewHandle>(null);

  useEffect(() => {
    if (pendingLine && format !== "mal") setFormat("mal"); // a diagnostic points into the .mal source
  }, [pendingLine, format]);

  useEffect(() => {
    if (pendingLine && content !== undefined && format === "mal") {
      const t = setTimeout(() => {
        code.current?.goToLine(pendingLine);
        onLineShown();
      }, 50);
      return () => clearTimeout(t);
    }
  }, [pendingLine, content, format, onLineShown]);

  if (!all.length && !(stage === "dsl" && versions(lco, stage).length)) {
    return <EmptyState>The artifact appears here after the first generation.</EmptyState>;
  }

  const language = kind === "mal_source" ? "mal" : "json";
  const filename = kind === "mal_source" ? `language-v${current?.version}.mal` : `${kind}-v${current?.version}.json`;
  const text = kind === "mal_source" ? content ?? "" : pretty(content);

  return (
    <div className="grid gap-4 2xl:grid-cols-[15rem_1fr]">
      <aside className="space-y-2" aria-label="Version history">
        <SectionTitle>Versions</SectionTitle>
        <p className="text-xs text-muted-foreground">Select two versions to compare.</p>
        <ol className="flex gap-2 overflow-x-auto pb-1 2xl:block 2xl:space-y-1 2xl:overflow-visible [&>li]:min-w-[13rem] 2xl:[&>li]:min-w-0">
          {all.map((a) => (
            <VersionRow
              key={a.artifact_id}
              lco={lco}
              artifact={a}
              active={a.artifact_id === current?.artifact_id}
              checked={compare.includes(a.artifact_id)}
              onSelect={() => setSelected(a.artifact_id)}
              onCheck={(on) => setCompare((c) => (on ? [...c, a.artifact_id].slice(-2) : c.filter((x) => x !== a.artifact_id)))}
            />
          ))}
        </ol>
      </aside>
      <div className="min-w-0 space-y-4">
        <div className="flex flex-wrap items-center gap-2">
          {stage === "dsl" && (
            <Tabs value={format} onValueChange={(v) => setFormat(v as "graph" | "mal" | "json")}>
              <TabsList className="w-auto border-b-0">
                <TabsTrigger value="graph">Graph</TabsTrigger>
                <TabsTrigger value="mal">.mal</TabsTrigger>
                <TabsTrigger value="json">JSON</TabsTrigger>
              </TabsList>
            </Tabs>
          )}
          <EditButton lco={lco} stage={stage} />
          <Button variant="outline" size="sm" asChild>
            <a href={api.handoffUrl(lco.run_id, stage)} download>
              <Download className="mr-1 h-4 w-4" /> Handoff package
            </a>
          </Button>
        </div>

        {compare.length === 2 ? (
          <Compare runId={lco.run_id} ids={compare} all={all} language={language} onClose={() => setCompare([])} />
        ) : stage === "instance" ? (
          <InstanceViews lco={lco} json={text} filename={filename} />
        ) : stage === "simulation" ? (
          <Tabs defaultValue="form">
            <TabsList>
              <TabsTrigger value="form">Form</TabsTrigger>
              <TabsTrigger value="json">JSON</TabsTrigger>
            </TabsList>
            <TabsContent value="form" className="mt-3">
              <ConfigForm lco={lco} json={text} isLatest={current?.artifact_id === all[0]?.artifact_id} />
            </TabsContent>
            <TabsContent value="json" className="mt-3">
              <CodeView value={text} language="json" filename={filename} />
            </TabsContent>
          </Tabs>
        ) : stage === "dsl" && format === "graph" ? (
          <LanguageView json={content} />
        ) : (
          <CodeView ref={code} value={text} language={language} filename={filename} />
        )}

        <Extras lco={lco} stage={stage} />
      </div>
    </div>
  );
}

function VersionRow({ lco, artifact, active, checked, onSelect, onCheck }: { lco: LCO; artifact: StageArtifact; active: boolean; checked: boolean; onSelect: () => void; onCheck: (on: boolean) => void }) {
  const who = attributeArtifact(lco, artifact);
  const attempt = artifact.created_by === "human" ? "human edit" : who.purpose === "retry" || who.purpose?.includes("patch") ? `${who.purpose} retry` : who.purpose ?? "generation";
  return (
    <li className={cn("rounded-lg border p-2 text-xs", active ? "border-primary/60 bg-primary/5" : "border-border")}>
      <div className="flex items-center gap-2">
        <Checkbox checked={checked} onCheckedChange={(v) => onCheck(v === true)} aria-label={`Compare v${artifact.version}`} />
        <button type="button" onClick={onSelect} className="flex flex-1 items-center gap-2 text-left">
          <span className="font-mono font-semibold">v{artifact.version}</span>
          <ValidationChip result={artifact.validation} />
        </button>
      </div>
      <button type="button" onClick={onSelect} className="mt-1 block w-full space-y-0.5 text-left text-muted-foreground">
        <span className="block">
          {artifact.created_by} · {attempt}
        </span>
        <span className="block truncate" title={who.label}>{who.label}</span>
        <span className="block">{formatTime(artifact.created_at)}</span>
        <span className="block font-mono">sha {shortSha(artifact.sha256)}</span>
      </button>
    </li>
  );
}

function Compare({ runId, ids, all, language, onClose }: { runId: string; ids: string[]; all: StageArtifact[]; language: "mal" | "json"; onClose: () => void }) {
  const [a, b] = [...ids].map((id) => all.find((x) => x.artifact_id === id)!).sort((x, y) => x.version - y.version);
  const left = useArtifactContent(runId, a.artifact_id).data;
  const right = useArtifactContent(runId, b.artifact_id).data;
  return (
    <div className="space-y-2">
      <SectionTitle actions={<Button variant="ghost" size="sm" onClick={onClose}>Close diff</Button>}>
        <GitCompare className="mr-1 inline h-4 w-4" /> Diff v{a.version} → v{b.version}
      </SectionTitle>
      {left === undefined || right === undefined ? (
        <p className="text-sm text-muted-foreground">Loading…</p>
      ) : (
        <DiffView left={language === "json" ? pretty(left) : left} right={language === "json" ? pretty(right) : right} language={language} leftLabel={`v${a.version}`} rightLabel={`v${b.version}`} />
      )}
    </div>
  );
}

/** Human-directed change (UI spec §6.1): edit the JSON, give a rationale, new validated version. */
function EditButton({ lco, stage }: { lco: LCO; stage: StageId }) {
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState("");
  const [rationale, setRationale] = useState("");
  const [busy, setBusy] = useState(false);
  const { settings, ready } = useSettings();
  const refresh = useRefreshRun(lco.run_id);
  const editKind = stage === "dsl" ? "mal_json" : PRIMARY_KIND[stage];
  const latest = versions(lco, stage, editKind)[0];
  const { data: content } = useArtifactContent(lco.run_id, open && stage !== "instance" ? latest?.artifact_id : null);
  const locked = lco.stage_status[stage] === "approved";

  const start = async () => {
    setRationale(""); // a new edit never inherits the rationale of a cancelled one
    setOpen(true);
    if (stage === "instance") {
      try {
        setValue(JSON.stringify((await api.instance(lco.run_id)).instance, null, 2));
      } catch (error) {
        notifyError(error);
      }
    }
  };
  useEffect(() => {
    if (open && stage !== "instance" && content !== undefined) setValue(pretty(content));
  }, [open, stage, content]);

  const save = async () => {
    let parsed: unknown;
    try {
      parsed = JSON.parse(value);
    } catch (error) {
      toast.error("Not valid JSON", { description: String(error) });
      return;
    }
    setBusy(true);
    try {
      const result = await api.edit(lco.run_id, stage, parsed, rationale.trim() || null, settings.supervisor || "supervisor");
      result.passed ? toast.success("Edit saved and validated") : toast.error("Edit saved, but validation failed", { description: `${result.diagnostics.length} diagnostics` });
      setOpen(false);
      setRationale("");
      await refresh();
    } catch (error) {
      notifyError(error);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <Button
        variant="outline"
        size="sm"
        onClick={start}
        disabled={locked || !latest}
        title={locked ? "This stage is approved. Reopen it to make changes." : !ready ? "Without an LLM key the rationale is not drafted automatically" : undefined}
      >
        <Pencil className="mr-1 h-4 w-4" /> Edit
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-4xl">
          <DialogHeader>
            <DialogTitle>Edit {stage === "dsl" ? "language (JSON)" : stage === "instance" ? "instance model" : "simulation config"}</DialogTitle>
            <DialogDescription>Saving creates a new human-directed version; it is validated like any other version.</DialogDescription>
          </DialogHeader>
          <CodeView value={value} language="json" editable onChange={setValue} height="50vh" />
          <div className="space-y-1">
            <label htmlFor="edit-rationale" className="text-sm font-medium">
              Rationale (optional)
            </label>
            <Textarea id="edit-rationale" rows={2} value={rationale} onChange={(e) => setRationale(e.target.value)} placeholder="Why this change? If left empty, the copilot drafts a rationale for the design decision." />
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button onClick={save} disabled={busy || !value.trim()}>
              {busy ? "Saving…" : "Save as new version"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

/** Glossary and open questions of the stage (UI spec §6.1 extras). */
function Extras({ lco, stage }: { lco: LCO; stage: StageId }) {
  const glossary = useMemo(() => lco.glossary.filter((g) => g.stage === stage).sort((a, b) => a.element.localeCompare(b.element)), [lco, stage]);
  const questions = lco.open_questions.filter((q) => q.raised_in_stage === stage);
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <section className="space-y-2">
        <SectionTitle>Glossary ({glossary.length})</SectionTitle>
        {glossary.length ? (
          <ul className="max-h-72 space-y-1 overflow-y-auto text-sm">
            {glossary.map((g) => (
              <li key={g.element} className="flex gap-2">
                <ElementChip name={g.element} />
                <span className="text-xs text-muted-foreground">{g.kind}</span>
                <span className="text-xs">{g.definition}</span>
              </li>
            ))}
          </ul>
        ) : (
          <EmptyState>The glossary is built from the approved artifact at the gate.</EmptyState>
        )}
      </section>
      <section className="space-y-2">
        <SectionTitle>Open questions ({questions.length})</SectionTitle>
        {questions.length ? (
          <ul className="space-y-2 text-sm">
            {questions.map((q) => (
              <QuestionItem key={q.question_id} runId={lco.run_id} question={q} compact />
            ))}
          </ul>
        ) : (
          <EmptyState>No open questions raised in this stage.</EmptyState>
        )}
      </section>
    </div>
  );
}

function LanguageView({ json }: { json: string | undefined }) {
  const model = useMemo(() => parseLanguage(json), [json]);
  if (json === undefined) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (!model) return <EmptyState>The language JSON of this version could not be read.</EmptyState>;
  return <LanguageGraph model={model} />;
}
