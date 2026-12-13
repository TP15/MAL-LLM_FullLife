import { useState } from "react";
import { useResetOnOpen } from "@/hooks/useResetOnOpen";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { AlertTriangle, Check, CircleDashed, Diamond, RefreshCw, RotateCcw, ShieldX, Undo2, X } from "lucide-react";
import { toast } from "sonner";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { DecisionChip } from "@/components/common/Chips";
import { QuestionItem } from "@/components/common/QuestionItem";
import { Banner, ProgressState, SectionTitle } from "@/components/common/Feedback";
import { StageStatusChip } from "@/components/common/StatusChip";
import { notifyError, useAction } from "@/hooks/useAction";
import { useRefreshRun } from "@/hooks/useRun";
import { useSettings } from "@/hooks/useSettings";
import { api } from "@/lib/api";
import { formatTime, shortSha } from "@/lib/format";
import { carryInputs } from "@/components/stage/stageConfig";
import { GoBackModePicker, SendBackDialog, type GoBackMode } from "./SendBackDialog";
import { STAGE_NUMBER, type GateCondition, type LCO, type StageId } from "@/lib/types";
import { cn } from "@/lib/utils";

const ICON = { ok: Check, fail: X, warn: AlertTriangle, pending: CircleDashed };
const TONE = { ok: "text-ok", fail: "text-error", warn: "text-warn", pending: "text-muted-foreground" };

/** Gate panel shared by all three gates (UI spec §7). */
export function GatePanel({ lco, stage }: { lco: LCO; stage: StageId }) {
  const openCount = lco.open_questions.filter((q) => q.status === "open").length;
  const { data: gate, refetch } = useQuery({ queryKey: ["gate", lco.run_id, stage, lco.gate_events.length, lco.artifacts.length, lco.digests.length, openCount], queryFn: () => api.gate(lco.run_id, stage) });
  const { settings, update, ready, setOpen } = useSettings();
  const refreshRun = useRefreshRun(lco.run_id);
  const refresh = async () => {
    await refreshRun();
    await refetch();
  };
  const { run, running, elapsed } = useAction();
  const [comment, setComment] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [overriding, setOverriding] = useState(false);
  const [reopening, setReopening] = useState(false);
  const [sendingBack, setSendingBack] = useState(false);
  const number = STAGE_NUMBER[stage];
  const actor = settings.supervisor.trim();

  if (!gate) return <p className="text-sm text-muted-foreground">Loading gate…</p>;
  const failing = gate.conditions.filter((c) => c.required && c.status === "fail");

  const approve = async () => {
    setConfirm(false);
    const event = await run("Approving and writing the digest", () => api.approve(lco.run_id, stage, actor, comment.trim() || null));
    if (event) {
      toast.success(`Gate ${number} approved`);
      setComment("");
    }
    await refresh();
  };

  return (
    <div className="space-y-5">
      <div className="glass-card space-y-4 p-4">
        <SectionTitle actions={<StageStatusChip status={gate.status} />}>
          <Diamond className="mr-1 inline h-4 w-4 text-primary" /> Gate {number}
          {gate.artifact ? ` — approve ${stage === "dsl" ? "language" : stage === "instance" ? "instance model" : "simulation config"} v${gate.artifact.version}` : ""}
        </SectionTitle>
        <div>
          <p className="mb-2 text-xs font-medium text-muted-foreground">Crossing conditions (Validated Handoff Protocol)</p>
          <ul className="space-y-1.5">
            {gate.conditions.map((c) => (
              <ConditionRow key={c.id} condition={c} />
            ))}
          </ul>
        </div>
        {running && <ProgressState label={running} elapsed={elapsed} />}
        {/* always rendered: hiding it once a name exists would unmount it after the first letter */}
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <label htmlFor="gate-actor" className="text-muted-foreground">
            Supervisor name (required, stored with the decision):
          </label>
          <Input id="gate-actor" className="glass-input h-8 w-56" value={settings.supervisor} placeholder="e.g. A. Analyst" onChange={(e) => update((s) => ({ ...s, supervisor: e.target.value }))} />
        </div>
        {gate.status !== "approved" && (
          <div className="space-y-1">
            <label htmlFor="gate-comment" className="text-sm text-muted-foreground">
              Comment (optional)
            </label>
            <Textarea id="gate-comment" rows={2} value={comment} onChange={(e) => setComment(e.target.value)} className="glass-input" />
          </div>
        )}
        {!ready && gate.can_approve && (
          <p className="text-xs text-warn">
            Approving writes the stage digest with the LLM. <button type="button" className="underline" onClick={() => setOpen(true)}>Configure API settings first…</button>
          </p>
        )}
        <div className="flex flex-wrap gap-2">
          <Button onClick={() => setConfirm(true)} disabled={!gate.can_approve || !actor || !ready || Boolean(running)} title={failing.length ? failing.map((c) => c.reason).join("; ") : undefined}>
            <Check className="mr-1 h-4 w-4" /> Approve
          </Button>
          <Button variant="outline" onClick={() => setOverriding(true)} disabled={!gate.can_override || !actor || Boolean(running)}>
            <ShieldX className="mr-1 h-4 w-4" /> Override…
          </Button>
          {gate.can_reopen && (
            <Button variant="outline" onClick={() => setReopening(true)} disabled={!actor || Boolean(running)}>
              <RotateCcw className="mr-1 h-4 w-4" /> Reopen
            </Button>
          )}
          {stage === "instance" && gate.artifact && (
            <Button variant="outline" onClick={() => setSendingBack(true)} disabled={!actor || Boolean(running)} title="The language cannot represent everything: send the gaps to gate 1">
              <Undo2 className="mr-1 h-4 w-4" /> Send findings to gate 1…
            </Button>
          )}
        </div>
        {failing.length > 0 && gate.status !== "approved" && <p className="text-xs text-error">Approve is disabled: {failing.map((c) => c.reason).join("; ")}.</p>}
      </div>

      <GateQuestions lco={lco} stage={stage} />

      {gate.status === "approved" && (
        <DigestView lco={lco} stage={stage} canRegenerate={gate.can_regenerate_digest} onRegenerated={refresh} />
      )}

      <GateLog lco={lco} stage={stage} />

      <AlertDialog open={confirm} onOpenChange={setConfirm}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Approve gate {number}?</AlertDialogTitle>
            <AlertDialogDescription>
              You approve version v{gate.artifact?.version} (sha256 <span className="font-mono">{shortSha(gate.artifact?.sha256, 16)}</span>) as {actor}. The next stage will build on it,
              and the copilot writes the stage digest now.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction onClick={approve}>Approve</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
      <OverrideDialog lco={lco} stage={stage} open={overriding} onOpenChange={setOverriding} decisionIds={gate.active_decision_ids} stale={gate.stale_on_override_or_reopen} actor={actor} onDone={refresh} />
      <ReopenDialog lco={lco} stage={stage} open={reopening} onOpenChange={setReopening} stale={gate.stale_on_override_or_reopen} retired={gate.superseded_on_override_or_reopen} actor={actor} onDone={refresh} />
      {stage === "instance" && <SendBackDialog lco={lco} open={sendingBack} onOpenChange={setSendingBack} />}
    </div>
  );
}

/** Open questions for this or a later stage: answered here, they reach the target copilot (D-034). */
function GateQuestions({ lco, stage }: { lco: LCO; stage: StageId }) {
  const relevant = lco.open_questions.filter((q) => q.status !== "superseded" && STAGE_NUMBER[q.target_stage] >= STAGE_NUMBER[stage]);
  if (!relevant.length) return null;
  return (
    <section className="space-y-2">
      <SectionTitle>Open questions</SectionTitle>
      <p className="text-xs text-muted-foreground">
        Questions are non-blocking. Answer them here (or in the LCO panel): the answer is stored in the LCO and given to the copilot of the target stage as context.
        To change the current artifact because of an answer, use Refine in the copilot tab.
      </p>
      <ul className="space-y-2">
        {relevant.map((q) => (
          <QuestionItem key={q.question_id} runId={lco.run_id} question={q} />
        ))}
      </ul>
    </section>
  );
}

function ConditionRow({ condition: c }: { condition: GateCondition }) {
  const Icon = ICON[c.status];
  return (
    <li className="flex items-start gap-2 text-sm">
      <Icon className={cn("mt-0.5 h-4 w-4 shrink-0", TONE[c.status])} aria-hidden />
      <span>
        {c.label}
        <span className="sr-only"> – {c.status}</span>
        {!c.required && <span className="ml-1 text-xs text-muted-foreground">(non-blocking)</span>}
        {c.reason && <span className={cn("block text-xs", c.status === "fail" ? "text-error" : "text-muted-foreground")}>{c.reason}</span>}
      </span>
    </li>
  );
}

function DigestView({ lco, stage, canRegenerate, onRegenerated }: { lco: LCO; stage: StageId; canRegenerate: boolean; onRegenerated: () => Promise<void> }) {
  const digests = lco.digests.filter((d) => d.stage === stage).sort((a, b) => b.seq - a.seq);
  const digest = digests[0];
  const { run, running, elapsed } = useAction();
  const regenerate = async () => {
    const result = await run("Regenerating digest", () => api.regenerateDigest(lco.run_id, stage));
    if (result) toast.success("Digest regenerated");
    await onRegenerated();
  };
  return (
    <div className="glass-card space-y-3 p-4">
      <SectionTitle
        actions={
          canRegenerate && (
            <Button variant="outline" size="sm" onClick={regenerate} disabled={Boolean(running)}>
              <RefreshCw className="mr-1 h-3.5 w-3.5" /> Regenerate digest
            </Button>
          )
        }
      >
        Stage digest {digest ? `#${digest.seq}` : ""}
      </SectionTitle>
      {running && <ProgressState label={running} elapsed={elapsed} />}
      {!digest ? (
        <Banner tone="warn" title="The digest could not be generated.">
          The next stage cannot start without it. Regenerate it.
        </Banner>
      ) : (
        <div className="space-y-2 text-sm">
          <p>{digest.intent_summary}</p>
          <div className="flex flex-wrap items-center gap-1">
            <span className="text-xs text-muted-foreground">key decisions:</span>
            {digest.key_decision_ids.map((id) => (
              <DecisionChip key={id} id={id} />
            ))}
          </div>
          <p className="text-xs text-muted-foreground">
            open questions: {digest.open_question_ids.join(", ") || "none"} · by {digest.generated_by_model} · {formatTime(digest.generated_at)}
          </p>
        </div>
      )}
    </div>
  );
}

function GateLog({ lco, stage }: { lco: LCO; stage: StageId }) {
  const events = lco.gate_events.filter((e) => e.stage === stage).reverse();
  if (!events.length) return null;
  return (
    <section className="space-y-2">
      <SectionTitle>Gate log</SectionTitle>
      <ol className="space-y-1 text-sm">
        {events.map((e) => (
          <li key={e.event_id} className="rounded-md border border-border px-3 py-2">
            <span className="font-mono text-xs">{e.event_id}</span> <strong>{e.action}</strong> by {e.actor} · {formatTime(e.timestamp)}
            {e.comment && <span className="block text-muted-foreground">“{e.comment}”</span>}
            {e.invalidated_decision_ids.length > 0 && <span className="block text-xs text-error">invalidated: {e.invalidated_decision_ids.join(", ")}</span>}
            {e.source_stage && <span className="block text-xs text-muted-foreground">findings of stage {STAGE_NUMBER[e.source_stage]}</span>}
            {e.stale_stages.length > 0 && <span className="block text-xs text-stale">stale: {e.stale_stages.join(", ")}</span>}
            {(e.superseded_decision_ids?.length ?? 0) + (e.superseded_question_ids?.length ?? 0) > 0 && (
              <span className="block text-xs text-stale">superseded: {[...(e.superseded_decision_ids ?? []), ...(e.superseded_question_ids ?? [])].join(", ")}</span>
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}

const staleText = (stale: StageId[]) =>
  stale.length ? `Stage ${stale.map((s) => STAGE_NUMBER[s]).join(" and ")} will become stale; its active decisions and open questions are superseded.` : "No later stage is affected.";

function OverrideDialog({ lco, stage, open, onOpenChange, decisionIds, stale, actor, onDone }: { lco: LCO; stage: StageId; open: boolean; onOpenChange: (v: boolean) => void; decisionIds: string[]; stale: StageId[]; actor: string; onDone: () => Promise<void> }) {
  const [chosen, setChosen] = useState<string[]>([]);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  useResetOnOpen(open, () => {
    setChosen([]);
    setReason("");
  });
  const decisions = lco.decisions.filter((d) => decisionIds.includes(d.decision_id));
  const submit = async () => {
    setBusy(true);
    try {
      await api.override(lco.run_id, stage, actor, chosen, reason.trim());
      toast.success(`${chosen.join(", ")} invalidated`);
      onOpenChange(false);
      setChosen([]);
      setReason("");
      await onDone();
    } catch (error) {
      notifyError(error);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>Override gate {STAGE_NUMBER[stage]}</DialogTitle>
          <DialogDescription>Reject design decisions of this stage. They are invalidated (no cascade) and never appear in a copilot's context again.</DialogDescription>
        </DialogHeader>
        <ul className="max-h-72 space-y-2 overflow-y-auto">
          {decisions.map((d) => (
            <li key={d.decision_id}>
              <label className="flex items-start gap-2 text-sm">
                <Checkbox checked={chosen.includes(d.decision_id)} onCheckedChange={(v) => setChosen((c) => (v === true ? [...c, d.decision_id] : c.filter((x) => x !== d.decision_id)))} />
                <span>
                  <span className="font-mono text-xs text-primary">{d.decision_id}</span> {d.summary}
                </span>
              </label>
            </li>
          ))}
        </ul>
        <div className="space-y-1">
          <label htmlFor="override-reason" className="text-sm font-medium">
            Reason (required)
          </label>
          <Textarea id="override-reason" rows={2} value={reason} onChange={(e) => setReason(e.target.value)} />
        </div>
        {chosen.length > 0 && (
          <Banner tone="warn" title="Consequence">
            {chosen.join(", ")} will be invalidated. The stage returns to “in progress”. {staleText(stale)}
          </Banner>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button variant="destructive" onClick={submit} disabled={busy || !chosen.length || !reason.trim()}>
            Invalidate and reopen
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function ReopenDialog({ lco, stage, open, onOpenChange, stale, retired, actor, onDone }: { lco: LCO; stage: StageId; open: boolean; onOpenChange: (v: boolean) => void; stale: StageId[]; retired?: { decision_ids: string[]; question_ids: string[] }; actor: string; onDone: () => Promise<void> }) {
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [mode, setMode] = useState<GoBackMode>("in_place");
  const [name, setName] = useState("");
  useResetOnOpen(open, () => {
    setReason("");
    setMode("in_place");
    setName("");
  });
  const navigate = useNavigate();
  const submit = async () => {
    setBusy(true);
    try {
      if (mode === "branch") {
        const result = await api.branch(lco.run_id, stage, actor, reason.trim(), name.trim() || null);
        carryInputs(lco.run_id, result.run_id);
        toast.success(`Branch created, stage ${STAGE_NUMBER[stage]} reopened there`, { description: "The original run is unchanged." });
        onOpenChange(false);
        setReason("");
        await onDone();
        navigate(`/runs/${result.run_id}/${stage}`);
        return;
      }
      await api.reopen(lco.run_id, stage, actor, reason.trim());
      toast.success(`Stage ${STAGE_NUMBER[stage]} reopened`);
      onOpenChange(false);
      setReason("");
      await onDone();
    } catch (error) {
      notifyError(error);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Reopen stage {STAGE_NUMBER[stage]}</DialogTitle>
          <DialogDescription>The stage returns to “in progress” so that it can be changed.</DialogDescription>
        </DialogHeader>
        <Textarea rows={2} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason (required)" aria-label="Reason" />
        <GoBackModePicker lco={lco} mode={mode} onMode={setMode} name={name} onName={setName} stale={stale} retired={{ decisions: retired?.decision_ids.length ?? 0, questions: retired?.question_ids.length ?? 0 }} />
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button onClick={submit} disabled={busy || !reason.trim()}>
            {mode === "branch" ? "Create branch and reopen" : "Reopen"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
