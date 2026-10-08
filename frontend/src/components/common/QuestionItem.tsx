import { useState } from "react";
import { MessageSquareReply } from "lucide-react";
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
 */
export function QuestionItem({ runId, question: q, compact = false }: { runId: string; question: OpenQuestion; compact?: boolean }) {
  const { settings, setOpen } = useSettings();
  const refreshRun = useRefreshRun(runId);
  const [answering, setAnswering] = useState(false);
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

  return (
    <li className="space-y-1 rounded-md border border-border p-2 text-sm">
      <p className="text-xs text-muted-foreground">
        <span className="font-mono">{q.question_id}</span>
        {!compact && <> · raised in stage {STAGE_NUMBER[q.raised_in_stage]}</>} → stage {STAGE_NUMBER[q.target_stage]} · <Pill>{q.status === "resolved" ? "answered" : "open"}</Pill>
      </p>
      <p>{q.text}</p>
      {q.status === "resolved" ? (
        <p className="text-xs text-ok">
          Answer: {q.resolution}
          {q.resolved_by && <span className="text-muted-foreground"> — {q.resolved_by}{q.resolved_at ? `, ${formatTime(q.resolved_at)}` : ""}</span>}
        </p>
      ) : answering ? (
        <div className="space-y-2 pt-1">
          <Textarea rows={2} value={text} onChange={(e) => setText(e.target.value)} className="glass-input" aria-label={`Answer to ${q.question_id}`} placeholder="Your answer (stored in the LCO, passed to the copilot of the target stage)" autoFocus />
          {!actor && (
            <p className="text-xs text-warn">
              Enter your supervisor name first. <button type="button" className="underline" onClick={() => setOpen(true)}>Open settings…</button>
            </p>
          )}
          <div className="flex gap-2">
            <Button size="sm" onClick={save} disabled={!text.trim() || !actor || saving}>
              Save answer
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setAnswering(false)} disabled={saving}>
              Cancel
            </Button>
          </div>
        </div>
      ) : (
        <Button size="sm" variant="outline" className="h-7 text-xs" onClick={() => setAnswering(true)}>
          <MessageSquareReply className="mr-1 h-3.5 w-3.5" /> Answer
        </Button>
      )}
    </li>
  );
}
