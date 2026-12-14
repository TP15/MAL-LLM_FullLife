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

  const what = stage === "dsl" ? "language" : stage === "instance" ? "instance model" : "simulation configuration";
  const approved = gate.status === "approved";
  return (
    <div className="grid gap-x-8 gap-y-6 xl:grid-cols-[minmax(0,1fr)_320px]">
      <div className="min-w-0 space-y-7">
        <div className="space-y-1">
          <h3 className="flex items-center gap-2 text-[17px] font-semibold tracking-tight">
            <Diamond className={cn("h-4 w-4", approved ? "fill-ok text-ok" : "text-muted-foreground")} aria-hidden />
            Gate {number}
            {gate.artifact ? ` · approve the ${what} v${gate.artifact.version}?` : ""}
            <StageStatusChip status={gate.status} />
          </h3>
          <p className="text-[13px] text-muted-foreground">
            {number < 3 ? `Stage ${number + 1}` : "The simulation run"} starts only after a human decision. The copilot cannot pass this gate on its own; the checks below come from
            deterministic validators, not from the copilot.
          </p>
        </div>

        <section className="space-y-2" aria-label="Crossing conditions">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h4 className="text-[15px] font-semibold">Independent checks</h4>
            <span className="text-xs text-muted-foreground">Validated Handoff Protocol{gate.artifact ? <> · artifact <span className="font-mono">sha {shortSha(gate.artifact.sha256)}</span></> : null}</span>
          </div>
          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <table className="w-full text-[13.5px]">
              <thead>
                <tr className="border-b border-border text-left text-xs text-muted-foreground">
                  <th scope="col" className="px-4 py-2 font-medium">Condition</th>
                  <th scope="col" className="w-40 px-4 py-2 font-medium">Result</th>
                </tr>
              </thead>
              <tbody>
                {gate.conditions.map((c) => (
                  <ConditionRow key={c.id} condition={c} />
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <GateQuestions lco={lco} stage={stage} />

        {approved && <DigestView lco={lco} stage={stage} canRegenerate={gate.can_regenerate_digest} onRegenerated={refresh} />}

        <GateLog lco={lco} stage={stage} />
      </div>

      <aside aria-label="Your decision" className="h-fit space-y-4 rounded-lg border border-border bg-card p-5 xl:sticky xl:top-4">
        <h4 className="text-[15px] font-semibold">Your decision</h4>
        {running && <ProgressState label={running} elapsed={elapsed} />}
        {/* always rendered: hiding it once a name exists would unmount it after the first letter */}
        <div className="space-y-1.5">
          <label htmlFor="gate-actor" className="label-quiet block">
            Supervisor name (required, stored with the decision)
          </label>
          <Input id="gate-actor" value={settings.supervisor} placeholder="e.g. A. Analyst" onChange={(e) => update((s) => ({ ...s, supervisor: e.target.value }))} />
        </div>
        {!approved && (
          <div className="space-y-1.5">
            <label htmlFor="gate-comment" className="label-quiet block">
              Comment (optional)
            </label>
            <Textarea id="gate-comment" rows={3} value={comment} onChange={(e) => setComment(e.target.value)} placeholder="Why you approve or send back" />
          </div>
        )}
        {!ready && gate.can_approve && (
          <p className="text-xs text-warn">
            Approving writes the stage digest with the LLM. <button type="button" className="underline" onClick={() => setOpen(true)}>Configure API settings first…</button>
          </p>
        )}
        <div className="flex flex-col gap-2">
          <Button onClick={() => setConfirm(true)} disabled={!gate.can_approve || !actor || !ready || Boolean(running)} title={failing.length ? failing.map((c) => c.reason).join("; ") : undefined}>
            <Check className="h-4 w-4" /> Approve
          </Button>
          {failing.length > 0 && !approved && <p className="text-xs text-error">Approve is disabled: {failing.map((c) => c.reason).join("; ")}.</p>}
          {gate.can_reopen && (
            <Button variant="outline" onClick={() => setReopening(true)} disabled={!actor || Boolean(running)}>
              <RotateCcw className="h-4 w-4" /> Reopen
            </Button>
          )}
          {stage === "instance" && gate.artifact && (
            <Button variant="outline" onClick={() => setSendingBack(true)} disabled={!actor || Boolean(running)} title="The language cannot represent everything: send the gaps to gate 1">
              <Undo2 className="h-4 w-4" /> Send findings to gate 1…
            </Button>
          )}
        </div>
        <div className="space-y-1.5 border-t border-border pt-4">
          <Button variant="destructive" className="w-full" onClick={() => setOverriding(true)} disabled={!gate.can_override || !actor || Boolean(running)}>
            <ShieldX className="h-4 w-4" /> Override…
          </Button>
          <p className="text-xs text-muted-foreground">Rejects decisions you name: they are invalidated and logged in the gate log.</p>
        </div>
      </aside>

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
  const word = { ok: "Passed", fail: "Failed", warn: "Warning", pending: "Pending" }[c.status];
  const chip = { ok: "text-ok bg-ok/10", fail: "text-error bg-error/10", warn: "text-warn bg-warn/10", pending: "text-muted-foreground bg-muted" }[c.status];
  return (
    <tr className="border-b border-border align-top last:border-b-0">
      <td className="px-4 py-2.5">
        {c.label}
        {!c.required && <span className="ml-1.5 text-xs text-muted-foreground">(non-blocking)</span>}
        {c.reason && <span className={cn("block text-xs", c.status === "fail" ? "text-error" : "text-muted-foreground")}>{c.reason}</span>}
      </td>
      <td className="px-4 py-2.5">
        <span className={cn("inline-flex items-center gap-1 rounded px-1.5 text-xs font-medium leading-5", chip)}>
          <Icon className="h-3 w-3" aria-hidden /> {word}
        </span>
      </td>
    </tr>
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
    <section className="space-y-3">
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
    </section>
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
          <li key={e.event_id} className="border-b border-border py-2 last:border-b-0">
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
                  <span className="font-mono text-xs text-muted-foreground">{d.decision_id}</span> {d.summary}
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
