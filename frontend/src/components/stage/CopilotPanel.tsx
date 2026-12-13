import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Bot, FileText, GitBranch, Lock, Send, Sparkles, Undo2, User } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { Banner, EmptyState, ProgressState, SectionTitle } from "@/components/common/Feedback";
import { FileDropzone, isImageFile, readTextFiles } from "@/components/common/FileDropzone";
import { ImageAttachment } from "@/components/common/ImageAttachment";
import { DecisionChip } from "@/components/common/Chips";
import { Pill, ValidationChip } from "@/components/common/StatusChip";
import { useAction } from "@/hooks/useAction";
import { useRefreshRun } from "@/hooks/useRun";
import { useSettings } from "@/hooks/useSettings";
import { useWorkspace } from "@/hooks/useWorkspace";
import { attributeArtifact } from "@/lib/attribution";
import { formatTime } from "@/lib/format";
import { STAGE_LABEL, type BaseLanguageRef, type LCO, type StageId, type StageRunResult } from "@/lib/types";
import { ApiError, api, evalApi } from "@/lib/api";
import { useCaseOf, USE_CASE_INPUT } from "@/lib/useCase";
import { imageBlock, pendingChangeRequest, recalledInput, recalledTurn, rememberInput, rememberTurn, STAGE_TEXT, versions } from "./stageConfig";

const STAGE_PROMPT: Record<StageId, string> = { dsl: "stage1.system", instance: "stage2.system", simulation: "stage3.config" };

export function CopilotPanel({ lco, stage, onShowArtifact }: { lco: LCO; stage: StageId; onShowArtifact: () => void }) {
  const { ready, settings, setOpen } = useSettings();
  const refresh = useRefreshRun(lco.run_id);
  const { run, running, elapsed, cancel, error, clearError } = useAction();
  const [input, setInput] = useState(() => (stage === "dsl" ? "" : recalledInput(lco.run_id, stage)));
  const [files, setFiles] = useState<File[]>([]);
  const [instruction, setInstruction] = useState("");
  const status = lco.stage_status[stage];
  const all = versions(lco, stage);
  const hasArtifact = all.length > 0;
  const locked = status === "approved";
  const text = STAGE_TEXT[stage];
  const actor = settings.supervisor || "supervisor";

  const report = (result: StageRunResult | undefined, label: string, remembered: string) => {
    if (!result) return;
    if (result.primary_artifact_id) rememberTurn(lco.run_id, result.primary_artifact_id, remembered);
    if (result.passed) toast.success(`${label}: validated`, { description: `${result.attempts} attempt(s)` });
    else toast.error(`${label}: validation failed`, { description: `${result.diagnostics.filter((d) => d.severity === "error").length} errors after ${result.attempts} attempt(s)` });
  };

  // Images (D-037): described at once by the vision model; the text goes into the editable input,
  // so the supervisor checks it before generating. The copilot never sees the image itself.
  const addFiles = async (next: File[]) => {
    if (next.length <= files.length) return setFiles(next); // a file was removed
    const added = next.slice(files.length);
    setFiles([...files, ...added.filter((f) => !isImageFile(f))]);
    for (const image of added.filter(isImageFile)) {
      const d = await run(`Describing ${image.name}`, (signal) => api.describeImage(lco.run_id, stage, image, signal));
      if (!d) continue;
      setInput((prev) => `${prev}${prev.trim() ? "\n\n" : ""}${imageBlock(d)}`);
      toast.success(`${image.name} described`, { description: "The description was added to the text: check it against the image." });
    }
    await refresh();
  };

  const generate = async () => {
    let body = input;
    if (stage !== "dsl") rememberInput(lco.run_id, stage, input);
    if (files.length) {
      const { text: extra, skipped } = await readTextFiles(files);
      body += extra;
      if (skipped.length) toast.warning("Only text files are read in this stage", { description: skipped.join(", ") });
    }
    const result = await run(text.generate, (signal) => api.generate(lco.run_id, stage, body, signal));
    report(result, text.generate, stage === "dsl" ? "Generate from the run intent" : body.slice(0, 500));
    if (result) setFiles([]); // attached files went into this generation; a new one starts without them
    await refresh();
  };

  // Findings sent back from stage 2 (D-040): the copilot extends the language. Started from the
  // send-back dialog via ?apply=<artifact id>, or by the button if it was interrupted.
  const pending = stage === "dsl" ? pendingChangeRequest(lco) : undefined;
  const [params, setParams] = useSearchParams();
  const autoStarted = useRef<string | null>(null);
  const applyChangeRequest = async (artifactId: string) => {
    const result = await run("The copilot extends the language with the findings of stage 2", (signal) => api.applyChangeRequest(lco.run_id, actor, artifactId, signal));
    if (result?.primary_artifact_id) rememberTurn(lco.run_id, result.primary_artifact_id, result.message || "Findings of stage 2 sent back");
    if (result?.passed) toast.success("Language extended and validated", { description: "Review it, approve gate 1 again, then regenerate stage 2." });
    else if (result) toast.error("The extended language did not pass validation", { description: "Fix it with Refine or Edit before approving gate 1." });
    await refresh();
  };
  const requested = params.get("apply");
  useEffect(() => {
    if (!requested || !pending || pending.artifact_id !== requested || !ready || autoStarted.current === requested) return;
    autoStarted.current = requested;
    const next = new URLSearchParams(params);
    next.delete("apply");
    setParams(next, { replace: true });
    void applyChangeRequest(requested);
  }, [requested, pending?.artifact_id, ready]);

  const refine = async () => {
    const result = await run("Refining", (signal) => api.refine(lco.run_id, stage, instruction, actor, signal));
    report(result, "Refine", instruction);
    if (result) setInstruction("");
    await refresh();
  };

  const disabledReason = locked
    ? "This stage is approved. Reopen it at the gate to make changes."
    : !ready
      ? "Configure API settings first…"
      : null;

  return (
    <div className="space-y-5">
      {stage === "dsl" ? <IntentCard lco={lco} /> : <UpstreamCard lco={lco} stage={stage} />}
      <p className="text-xs text-muted-foreground">
        <Link to={`/prompts#${STAGE_PROMPT[stage]}`} className="underline-offset-2 hover:underline">System prompt of this copilot</Link>
        {" · "}every call of this run with its prompt and answer: context panel → Tokens → View.
      </p>

      {disabledReason && (
        <Banner tone={locked ? "info" : "warn"} title={disabledReason}>
          {!locked && (
            <button type="button" className="text-primary hover:underline" onClick={() => setOpen(true)}>
              Open settings
            </button>
          )}
        </Banner>
      )}

      {running && <ProgressState label={running} elapsed={elapsed} onCancel={cancel} />}
      {error != null && !running && (
        <Banner
          tone="error"
          title={error instanceof ApiError ? error.friendly : "The request failed."}
          actions={
            <Button size="sm" variant="outline" onClick={clearError}>
              Dismiss
            </Button>
          }
        >
          <span className="break-words font-mono text-xs">
            {error instanceof ApiError ? `${error.code}: ${error.message}` : error instanceof Error ? error.message : String(error)}
          </span>
        </Banner>
      )}

      {pending && !running && (
        <Banner
          tone="warn"
          title="Findings of stage 2 are waiting for the copilot"
          actions={
            <Button size="sm" onClick={() => applyChangeRequest(pending.artifact_id)} disabled={Boolean(disabledReason)}>
              <Undo2 className="mr-1 h-3.5 w-3.5" /> Extend the language
            </Button>
          }
        >
          The instance model could not represent some components. The change request (v{pending.version}) lists them with their description and quote; the copilot extends the language, and you approve gate 1 again.
        </Banner>
      )}

      {(!hasArtifact || status === "stale") && stage !== "dsl" && (
        <div className="glass-card space-y-3 p-4">
          <div className="flex items-center justify-between gap-2">
            <label htmlFor="stage-input" className="text-sm font-medium">
              {text.inputLabel}
            </label>
            <UseCaseButton runId={lco.run_id} stage={stage} onText={setInput} disabled={Boolean(disabledReason) || Boolean(running)} />
          </div>
          <Textarea
            id="stage-input"
            rows={7}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder={disabledReason ?? text.placeholder}
            disabled={Boolean(disabledReason) || Boolean(running)}
            className="glass-input"
          />
          <FileDropzone files={files} onChange={addFiles} disabled={Boolean(disabledReason) || Boolean(running)} hint="TXT, MD, CSV, JSON, YAML (appended to the text) – images (PNG, JPG, WEBP, GIF) are described as text you can check and edit" />
          <div className="flex justify-end">
            <Button id="stage-generate" onClick={generate} disabled={Boolean(disabledReason) || Boolean(running) || !input.trim()} className="glow-button">
              <Sparkles className="mr-2 h-4 w-4" /> {text.generate}
            </Button>
          </div>
        </div>
      )}
      {stage === "dsl" && (!hasArtifact || status === "stale") && (
        <div className="flex justify-end">
          <Button id="stage-generate" onClick={generate} disabled={Boolean(disabledReason) || Boolean(running)} className="glow-button">
            <Sparkles className="mr-2 h-4 w-4" /> {text.generate}
          </Button>
        </div>
      )}

      {hasArtifact && status !== "stale" && (
        <div className="glass-card space-y-3 p-4">
          <label htmlFor="refine-input" className="text-sm font-medium">
            Refine
          </label>
          <Textarea
            id="refine-input"
            rows={3}
            value={instruction}
            onChange={(e) => setInstruction(e.target.value)}
            placeholder={disabledReason ?? text.refinePlaceholder}
            disabled={Boolean(disabledReason) || Boolean(running)}
            className="glass-input"
            onKeyDown={(e) => e.key === "Enter" && (e.metaKey || e.ctrlKey) && instruction.trim() && refine()}
          />
          {stage !== "dsl" && (
            <details className="text-sm">
              <summary className="cursor-pointer text-muted-foreground">{text.inputLabel} used by “Generate again”</summary>
              <Textarea
                aria-label={text.inputLabel}
                rows={5}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder={text.placeholder}
                disabled={Boolean(disabledReason) || Boolean(running)}
                className="glass-input mt-2"
              />
            </details>
          )}
          <div className="flex flex-wrap justify-between gap-2">
            <Button variant="outline" size="sm" onClick={generate} disabled={Boolean(disabledReason) || Boolean(running) || (stage !== "dsl" && !input.trim())} title={stage !== "dsl" && !input.trim() ? "Generate again needs the input text (not remembered in this browser)" : undefined}>
              Generate again
            </Button>
            <Button onClick={refine} disabled={Boolean(disabledReason) || Boolean(running) || !instruction.trim()}>
              <Send className="mr-2 h-4 w-4" /> Refine
            </Button>
          </div>
        </div>
      )}

      <Conversation lco={lco} stage={stage} onShowArtifact={onShowArtifact} />
    </div>
  );
}

function IntentCard({ lco }: { lco: LCO }) {
  const pictures = lco.user_intent.attachments.filter((a) => a.media_type.startsWith("image/"));
  const documents = lco.user_intent.attachments.filter((a) => !a.media_type.startsWith("image/"));
  const origin = lco.forked_from;
  return (
    <div className="glass-card space-y-2 p-4">
      <SectionTitle actions={<Pill><Lock className="h-3 w-3" /> immutable</Pill>}>User intent</SectionTitle>
      {origin && (
        <p className="text-xs text-muted-foreground">
          <GitBranch className="mr-1 inline h-3.5 w-3.5" aria-hidden />
          Branch of <Link className="text-primary hover:underline" to={`/runs/${origin.run_id}/${origin.stage}`}>{origin.run_name || origin.run_id.slice(0, 8)}</Link>, reworking stage {origin.stage} — {origin.reason}
        </p>
      )}
      <p className="max-h-48 overflow-y-auto whitespace-pre-wrap text-sm text-foreground/90">{lco.user_intent.text}</p>
      {lco.user_intent.base_language && <BaseLanguageNote base={lco.user_intent.base_language} />}
      {documents.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {documents.map((a) => (
            <Pill key={a.sha256}>
              <FileText className="h-3 w-3" /> {a.filename}
            </Pill>
          ))}
        </div>
      )}
      {pictures.map((a) => (
        <ImageAttachment key={a.sha256} lco={lco} attachment={a} />
      ))}
    </div>
  );
}

function BaseLanguageNote({ base }: { base: BaseLanguageRef }) {
  return (
    <p className="rounded-md border border-info/30 bg-info/5 p-2 text-xs text-foreground/90" data-testid="base-language">
      Extends{" "}
      <a href={base.source_url} target="_blank" rel="noreferrer" className="font-mono text-primary hover:underline">
        {base.language_id} {base.version}
      </a>{" "}
      ({base.repository}@{base.commit_sha ? base.commit_sha.slice(0, 12) : base.ref}, {base.asset_count} assets). The base is
      appended to the generated language and is not edited by the copilot.
    </p>
  );
}

/** What the copilot knows from the previous stage (UI spec §6.2). */
function UpstreamCard({ lco, stage }: { lco: LCO; stage: StageId }) {
  const ws = useWorkspace();
  const previous: StageId = stage === "instance" ? "dsl" : "instance";
  const digests = lco.digests.filter((d) => d.stage === previous).sort((a, b) => b.seq - a.seq);
  const digest = digests[0];
  const types = lco.glossary.filter((g) => g.stage === "dsl" && g.kind === "asset_type").length;
  const assets = lco.glossary.filter((g) => g.stage === "instance" && g.kind === "instance_asset").length;
  return (
    <div className="rounded-lg border border-info/30 bg-info/5 p-4 text-sm">
      <p className="font-medium text-info">What the copilot knows from stage {previous === "dsl" ? 1 : 2} ({STAGE_LABEL[previous]})</p>
      <ul className="mt-2 space-y-1 text-foreground/90">
        {stage === "instance" && <li>Language with {types} asset types (approved at gate 1).</li>}
        {stage === "simulation" && <li>Instance model with {assets || "the"} assets (approved at gate 2), plus the language.</li>}
        <li>Digest: {digest ? digest.intent_summary : "not generated yet"}</li>
      </ul>
      <button type="button" className="mt-2 text-xs text-primary hover:underline" onClick={() => ws?.openLco("context")}>
        Show the full context the copilot receives (Next context)
      </button>
    </div>
  );
}

/** Each turn: instruction (if remembered), resulting version and the decisions it created (§6.1). */
function Conversation({ lco, stage, onShowArtifact }: { lco: LCO; stage: StageId; onShowArtifact: () => void }) {
  const all = versions(lco, stage);
  if (!all.length) return <EmptyState>The conversation appears here after the first generation.</EmptyState>;
  return (
    <div className="space-y-3">
      <SectionTitle>Conversation</SectionTitle>
      <ol className="space-y-3">
        {all.map((a) => {
          const attribution = attributeArtifact(lco, a);
          const turn = recalledTurn(lco.run_id, a.artifact_id);
          const decisions = lco.decisions.filter((d) => d.source_artifact_id === a.artifact_id);
          return (
            <li key={a.artifact_id} className="glass-card space-y-2 p-3 text-sm">
              {turn && (
                <p className="flex gap-2">
                  <User className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" aria-hidden /> <span className="whitespace-pre-wrap">{turn}</span>
                </p>
              )}
              <div className="flex flex-wrap items-center gap-2">
                <Bot className="h-4 w-4 text-primary" aria-hidden />
                <button type="button" onClick={onShowArtifact} className="font-mono text-xs hover:text-primary">
                  v{a.version}
                </button>
                <ValidationChip result={a.validation} />
                <Pill>{a.created_by === "human" ? "human edit" : attribution.purpose ?? "copilot"}</Pill>
                <span className="text-xs text-muted-foreground">{attribution.label}</span>
                <span className="ml-auto text-xs text-muted-foreground">{formatTime(a.created_at)}</span>
              </div>
              {decisions.length > 0 && (
                <div className="flex flex-wrap items-center gap-1">
                  <span className="text-xs text-muted-foreground">decisions:</span>
                  {decisions.map((d) => (
                    <DecisionChip key={d.decision_id} id={d.decision_id} />
                  ))}
                </div>
              )}
            </li>
          );
        })}
      </ol>
    </div>
  );
}

/** Inserts the stage input of the run's use case (runs created with "Load use case"). */
function UseCaseButton({ runId, stage, onText, disabled }: { runId: string; stage: StageId; onText: (t: string) => void; disabled: boolean }) {
  const caseId = useCaseOf(runId);
  const input = USE_CASE_INPUT[stage];
  if (!caseId || !input) return null;
  const insert = async () => {
    try {
      onText(await evalApi.caseFile(caseId, input.file));
    } catch (error) {
      toast.error(error instanceof Error ? error.message : String(error));
    }
  };
  return (
    <Button variant="outline" size="sm" onClick={insert} disabled={disabled}>
      <FileText className="mr-1 h-3.5 w-3.5" /> Insert {input.label} from {caseId}
    </Button>
  );
}
