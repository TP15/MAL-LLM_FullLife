import { useEffect, useState } from "react";
import { useResetOnOpen } from "@/hooks/useResetOnOpen";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { Undo2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { Textarea } from "@/components/ui/textarea";
import { Banner } from "@/components/common/Feedback";
import { notifyError } from "@/hooks/useAction";
import { useRefreshRun } from "@/hooks/useRun";
import { useSettings } from "@/hooks/useSettings";
import { api } from "@/lib/api";
import { STAGE_NUMBER, type LCO, type StageId } from "@/lib/types";
import { carryInputs } from "@/components/stage/stageConfig";

export type GoBackMode = "in_place" | "branch";

/** In place (this run is changed) or as a branch run (this run stays as it is, D-041). */
export function GoBackModePicker({ lco, mode, onMode, name, onName, stale, retired }: { lco: LCO; mode: GoBackMode; onMode: (m: GoBackMode) => void; name: string; onName: (n: string) => void; stale: StageId[]; retired: { decisions: number; questions: number } }) {
  const later = stale.length ? `stage ${stale.map((s) => STAGE_NUMBER[s]).join(" and ")}` : "";
  return (
    <div className="space-y-2 text-sm">
      <RadioGroup value={mode} onValueChange={(v) => onMode(v as GoBackMode)} className="gap-2">
        <label className="flex items-start gap-2">
          <RadioGroupItem value="in_place" id="mode-in-place" className="mt-0.5" />
          <span>
            <span className="font-medium">In this run</span>
            <span className="block text-xs text-muted-foreground">
              {later
                ? `${later} ${stale.length > 1 ? "become" : "becomes"} stale; ${retired.decisions} decision(s) and ${retired.questions} open question(s) of ${later} are superseded (kept in the audit trail, hidden from every copilot).`
                : "No later stage is affected."}
            </span>
          </span>
        </label>
        <label className="flex items-start gap-2">
          <RadioGroupItem value="branch" id="mode-branch" className="mt-0.5" />
          <span>
            <span className="font-medium">As a new branch run</span>
            <span className="block text-xs text-muted-foreground">
              This run stays exactly as it is. The branch copies the stages up to the reopened one (artifacts, decisions, questions, digests) and starts the later stages fresh.
            </span>
          </span>
        </label>
      </RadioGroup>
      {mode === "branch" && <Input className="glass-input h-8" value={name} onChange={(e) => onName(e.target.value)} placeholder={`Name of the branch, e.g. ${lco.name ?? "run"} (extended language)`} aria-label="Name of the branch run" />}
    </div>
  );
}

/**
 * Send the gaps (and validator errors) of the instance model back to gate 1 (D-040): stage 1 is
 * reopened with a change request, and the stage-1 copilot extends the language right away. Gate 1
 * has to be approved again by a human before stage 2 can be regenerated.
 */
export function SendBackDialog({ lco, open, onOpenChange }: { lco: LCO; open: boolean; onOpenChange: (v: boolean) => void }) {
  const { settings, ready, setOpen } = useSettings();
  const navigate = useNavigate();
  const refreshRun = useRefreshRun(lco.run_id);
  const { data: preview } = useQuery({ queryKey: ["send-back", lco.run_id, lco.artifacts.length], queryFn: () => api.sendBackPreview(lco.run_id), enabled: open });
  const gaps = preview?.items.filter((i) => i.kind === "gap") ?? [];
  const errors = preview?.items.filter((i) => i.kind === "diagnostic") ?? [];
  const [chosen, setChosen] = useState<string[]>([]);
  const [withErrors, setWithErrors] = useState(true);
  const [note, setNote] = useState("");
  const [mode, setMode] = useState<GoBackMode>("in_place");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const actor = settings.supervisor.trim();
  useResetOnOpen(open, () => {
    setWithErrors(true);
    setNote("");
    setMode("in_place");
    setName("");
  });

  useEffect(() => {
    if (preview) setChosen(preview.items.filter((i) => i.kind === "gap").map((i) => i.component_id ?? ""));
  }, [preview]);

  const nothing = !chosen.length && !(withErrors && errors.length) && !note.trim();
  const submit = async () => {
    setBusy(true);
    try {
      const result = await api.sendBack(lco.run_id, {
        actor,
        components: chosen,
        include_diagnostics: withErrors,
        note: note.trim() || null,
        branch: mode === "branch",
        name: mode === "branch" ? name.trim() || null : null,
      });
      if (result.branched) carryInputs(lco.run_id, result.run_id);
      onOpenChange(false);
      await refreshRun();
      toast.success(result.branched ? "Branch created, gate 1 reopened there" : "Gate 1 reopened with the findings");
      // the stage-1 copilot starts on the change request in the stage-1 view (progress shown there)
      navigate(`/runs/${result.run_id}/dsl?apply=${result.change_request_artifact_id ?? ""}`);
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
          <DialogTitle>Send findings to gate 1</DialogTitle>
          <DialogDescription>
            The language could not represent everything. The selected findings go back to stage 1 as a change request, together with each component's description and quote, and the stage-1 copilot extends the language. You approve gate 1 again afterwards.
          </DialogDescription>
        </DialogHeader>
        {!preview ? (
          <p className="text-sm text-muted-foreground">Collecting the findings…</p>
        ) : (
          <div className="max-h-[55vh] space-y-3 overflow-y-auto">
            {gaps.length > 0 && (
              <div className="space-y-1">
                <p className="text-xs font-medium text-muted-foreground">Components without a fitting asset type</p>
                <ul className="space-y-2">
                  {gaps.map((g) => (
                    <li key={g.component_id}>
                      <label className="flex items-start gap-2 text-sm">
                        <Checkbox checked={chosen.includes(g.component_id ?? "")} onCheckedChange={(v) => setChosen((c) => (v === true ? [...c, g.component_id ?? ""] : c.filter((x) => x !== g.component_id)))} />
                        <span>
                          <span className="font-medium">{g.name}</span> <span className="font-mono text-xs text-muted-foreground">{g.component_id}</span>
                          <span className="block text-xs text-muted-foreground">{g.reason}{g.closest_type ? ` · closest type ${g.closest_type}` : ""}</span>
                          {g.source_quote && <span className="block text-xs italic text-muted-foreground">“{g.source_quote}”</span>}
                        </span>
                      </label>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {errors.length > 0 && (
              <label className="flex items-start gap-2 text-sm">
                <Checkbox checked={withErrors} onCheckedChange={(v) => setWithErrors(v === true)} />
                <span>
                  Also send the {errors.length} validator error(s) of the instance model
                  <span className="block text-xs text-muted-foreground">{errors.slice(0, 3).map((e) => e.code).join(", ")}{errors.length > 3 ? ", …" : ""}</span>
                </span>
              </label>
            )}
            {!gaps.length && !errors.length && <Banner tone="info" title="No gaps or validator errors.">You can still send a note, e.g. which assets are missing.</Banner>}
            <div className="space-y-1">
              <label htmlFor="send-back-note" className="text-sm font-medium">
                Note for the stage-1 copilot (optional)
              </label>
              <Textarea id="send-back-note" rows={2} value={note} onChange={(e) => setNote(e.target.value)} className="glass-input" placeholder="e.g. model the payment provider as an external service reachable from the web server" />
            </div>
            <GoBackModePicker
              lco={lco}
              mode={mode}
              onMode={setMode}
              name={name}
              onName={setName}
              stale={preview.dsl_status === "approved" ? preview.stale_stages : []}
              retired={{ decisions: preview.superseded_decision_ids?.length ?? 0, questions: preview.superseded_question_ids?.length ?? 0 }}
            />
          </div>
        )}
        {!actor && <p className="text-xs text-warn">Enter your supervisor name at the gate first.</p>}
        {!ready && (
          <p className="text-xs text-warn">
            The stage-1 copilot needs an LLM. <button type="button" className="underline" onClick={() => setOpen(true)}>Configure API settings first…</button>
          </p>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button onClick={submit} disabled={busy || !preview || nothing || !actor || !ready}>
            <Undo2 className="mr-1 h-4 w-4" /> {mode === "branch" ? "Create branch and send" : "Send to gate 1"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
