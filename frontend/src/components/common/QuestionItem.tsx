import { useState } from "react";
import { Ban, MessageSquareReply, RotateCcw, Sparkles } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { Pill } from "@/components/common/StatusChip";
import { notifyError } from "@/hooks/useAction";
import { useRefreshRun } from "@/hooks/useRun";
import { useSettings } from "@/hooks/useSettings";
import { api } from "@/lib/api";
import { formatTime } from "@/lib/format";
import { STAGE_NUMBER, type OpenQuestion } from "@/lib/types";

/**
 * One open question with the supervisor's answer (D-034). Answering resolves the question; the
 * answer reaches the target stage's copilot as Tier 1 context. It never starts a stage itself.
 * A copilot may propose an answer after a change (D-040): the supervisor takes it over into the
 * answer field and saves it, or ignores it. Superseded questions (D-039) are shown read-only.
 * "Not relevant" discards an open question (D-078): no copilot sees it any more; Restore undoes it.
 */
export function QuestionItem({ runId, question: q, compact = false }: { runId: string; question: OpenQuestion; compact?: boolean }) {
  const { settings, setOpen } = useSettings();
  const refreshRun = useRefreshRun(runId);
  const [answering, setAnswering] = useState(false);
  const [dismissing, setDismissing] = useState(false);
  const [text, setText] = useState("");
  const [saving, setSaving] = useState(false);
  const actor = settings.supervisor.trim();

  const save = async () => {
    setSaving(true);
    try {
      await api.answerQuestion(runId, q.question_id, actor, text.trim());
      toast.success(`${q.question_id} answered`, { description: `The stage ${STAGE_NUMBER[q.target_stage]} copilot receives the answer as context.` });
      setAnswering(false);
      setText("");
      await refreshRun();
    } catch (error) {
      notifyError(error);
    } finally {
      setSaving(false);
    }
  };

  const run = async (fn: () => Promise<unknown>, message: string, description?: string) => {
    setSaving(true);
    try {
      await fn();
      toast.success(message, description ? { description } : undefined);
      setDismissing(false);
      setText("");
      await refreshRun();
    } catch (error) {
      notifyError(error);
    } finally {
      setSaving(false);
    }
  };
  const dismiss = () =>
    run(() => api.dismissQuestion(runId, q.question_id, actor, text.trim()), `${q.question_id} marked as not relevant`, "No copilot sees it any more. Restore it in the LCO panel if needed.");
  const restore = () => run(() => api.restoreQuestion(runId, q.question_id), `${q.question_id} is open again`);
  const actorHint = !actor && (
    <p className="text-xs text-warn">
      Enter your supervisor name first. <button type="button" className="underline" onClick={() => setOpen(true)}>Open settings…</button>
    </p>
  );
  const label = q.status === "resolved" ? "answered" : q.status === "dismissed" ? "not relevant" : q.status;

  return (
    <li className="space-y-1 rounded-md border border-border p-2 text-sm">
      <p className="text-xs text-muted-foreground">
        <span className="font-mono">{q.question_id}</span>
        {!compact && <> · raised in stage {STAGE_NUMBER[q.raised_in_stage]}</>} → stage {STAGE_NUMBER[q.target_stage]} · <Pill>{label}</Pill>
      </p>
      <p className={q.status === "superseded" || q.status === "dismissed" ? "text-muted-foreground line-through" : undefined}>{q.text}</p>
      {q.status === "superseded" ? (
        <p className="text-xs text-stale">
          Superseded by {q.superseded_by ?? "a later change"}: the work that raised it was redone or the gap was closed. No copilot sees it any more.
          {q.resolution && <span className="block text-muted-foreground">Former answer: {q.resolution}</span>}
        </p>
      ) : q.status === "dismissed" ? (
        <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
          <span>
            Marked as not relevant{q.dismissed_by ? ` by ${q.dismissed_by}` : ""}{q.dismissed_at ? `, ${formatTime(q.dismissed_at)}` : ""}
            {q.dismissal_reason ? `: ${q.dismissal_reason}` : ""}. No copilot sees it.
          </span>
          <Button size="sm" variant="ghost" className="h-7 text-xs" onClick={restore} disabled={saving}>
            <RotateCcw className="mr-1 h-3.5 w-3.5" /> Restore
          </Button>
        </div>
      ) : dismissing ? (
        <div className="space-y-2 pt-1">
          <Textarea rows={2} value={text} onChange={(e) => setText(e.target.value)} className="glass-input" aria-label={`Reason for ${q.question_id}`} placeholder="Why is it not relevant? (optional, stored in the LCO)" autoFocus />
          {actorHint}
          <div className="flex gap-2">
            <Button size="sm" onClick={dismiss} disabled={!actor || saving}>
              Mark as not relevant
            </Button>
            <Button size="sm" variant="ghost" onClick={() => { setDismissing(false); setText(""); }} disabled={saving}>
              Cancel
            </Button>
          </div>
        </div>
      ) : q.status === "resolved" ? (
        <p className="text-xs text-ok">
          Answer: {q.resolution}
          {q.resolved_by && <span className="text-muted-foreground"> — {q.resolved_by}{q.resolved_at ? `, ${formatTime(q.resolved_at)}` : ""}</span>}
        </p>
      ) : answering ? (
        <div className="space-y-2 pt-1">
          <Textarea rows={2} value={text} onChange={(e) => setText(e.target.value)} className="glass-input" aria-label={`Answer to ${q.question_id}`} placeholder="Your answer (stored in the LCO, passed to the copilot of the target stage)" autoFocus />
          {actorHint}
          <div className="flex gap-2">
            <Button size="sm" onClick={save} disabled={!text.trim() || !actor || saving}>
              Save answer
            </Button>
            <Button size="sm" variant="ghost" onClick={() => { setAnswering(false); setText(""); }} disabled={saving}>
              Cancel
            </Button>
          </div>
        </div>
      ) : (
        <div className="space-y-1">
          {q.proposed_resolution && (
            <p className="rounded border border-primary/30 bg-primary/5 px-2 py-1 text-xs">
              <Sparkles className="mr-1 inline h-3 w-3 text-muted-foreground" aria-hidden />
              Proposed by the copilot{q.proposed_by ? ` (${q.proposed_by})` : ""}: {q.proposed_resolution}
            </p>
          )}
          <div className="flex gap-2">
            {q.proposed_resolution && (
              <Button
                size="sm"
                variant="outline"
                className="h-7 text-xs"
                onClick={() => {
                  setText(q.proposed_resolution ?? "");
                  setAnswering(true);
                }}
              >
                Use proposal…
              </Button>
            )}
            <Button size="sm" variant="outline" className="h-7 text-xs" onClick={() => { setText(""); setAnswering(true); }}>
              <MessageSquareReply className="mr-1 h-3.5 w-3.5" /> Answer
            </Button>
            <Button size="sm" variant="ghost" className="h-7 text-xs text-muted-foreground" onClick={() => { setText(""); setDismissing(true); }}>
              <Ban className="mr-1 h-3.5 w-3.5" /> Not relevant…
            </Button>
          </div>
        </div>
      )}
    </li>
  );
}
