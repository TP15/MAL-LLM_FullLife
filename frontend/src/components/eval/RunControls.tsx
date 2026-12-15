import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ChevronDown, Download, Pause, Play, Square } from "lucide-react";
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
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { notifyError } from "@/hooks/useAction";
import { useSettings } from "@/hooks/useSettings";
import { evalApi, evalKeyHeaders } from "@/lib/api";
import { formatNumber } from "@/lib/format";
import type { EvalDryRun, EvalExperiment } from "@/lib/types";
import { SimpleTable } from "@/components/eval/shared";
import { DeleteExperimentButton } from "@/components/eval/DeleteExperiment";
import { useNavigate } from "react-router-dom";

// Actions of one experiment (FR-14, FR-15, FR-28; D-075): the header carries the action that fits the
// status (pause, resume, cancel) and the export menu; the start panel on the run tab carries dry run and start.

function useAct() {
  const client = useQueryClient();
  const [busy, setBusy] = useState(false);
  const act = async (fn: () => Promise<unknown>, message: string) => {
    setBusy(true);
    try {
      await fn();
      toast.success(message);
      await client.invalidateQueries({ queryKey: ["eval"] });
      return true;
    } catch (error) {
      notifyError(error);
      return false;
    } finally {
      setBusy(false);
    }
  };
  return { busy, act };
}

export function HeaderActions({ exp }: { exp: EvalExperiment }) {
  const { settings } = useSettings();
  const { busy, act } = useAct();
  const navigate = useNavigate();
  const [confirm, setConfirm] = useState(false);
  const running = exp.status === "running";
  const resumable = exp.status === "paused" || exp.status === "interrupted";
  return (
    <>
      {running && (
        <Button variant="outline" disabled={busy} onClick={() => act(() => evalApi.pause(exp.id), "Paused")}>
          <Pause className="mr-1 h-4 w-4" /> Pause
        </Button>
      )}
      {resumable && (
        <Button disabled={busy} onClick={() => act(() => evalApi.start(exp.id, !!exp.last_start_pilot, null, evalKeyHeaders(settings.providers)), "Resumed")}>
          <Play className="mr-1 h-4 w-4" /> Resume{exp.last_start_pilot ? " pilot" : ""}
        </Button>
      )}
      {(running || resumable) && (
        <Button variant="outline" className="text-error" disabled={busy} onClick={() => setConfirm(true)}>
          <Square className="mr-1 h-4 w-4" /> Cancel…
        </Button>
      )}
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant={exp.status === "finished" ? "default" : "outline"}>
            <Download className="mr-1 h-4 w-4" /> Export <ChevronDown className="ml-1 h-4 w-4" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuItem asChild>
            <a href={evalApi.exportUrl(exp.id)} download={`${exp.id}.zip`}>Archive {exp.id}.zip</a>
          </DropdownMenuItem>
          <DropdownMenuItem asChild>
            <a href={evalApi.logUrl(exp.id)} download={`log_${exp.id}.tsv`}>Activity log (TSV)</a>
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <DeleteExperimentButton experimentId={exp.id} running={running} label="Delete…" onDeleted={() => navigate("/eval")} />
      <AlertDialog open={confirm} onOpenChange={setConfirm}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Cancel experiment {exp.id}?</AlertDialogTitle>
            <AlertDialogDescription>
              Units that have not finished are not run. Finished units and their scores stay; you can start the experiment again later.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Keep running</AlertDialogCancel>
            <AlertDialogAction onClick={() => act(() => evalApi.cancel(exp.id), "Cancelled")}>Cancel experiment</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}

const START_DEFAULTS = { pilot: true, budget: "" };

/**
 * Dry run and start. The dry run belongs to the pilot setting and budget it was made with: changing either
 * drops it (Start needs a new one). The panel is keyed by the experiment's status, so after a start, pause
 * or cancel every field returns to its default and a restart never reuses an old estimate or budget.
 */
export function StartPanel({ exp }: { exp: EvalExperiment }) {
  const { settings } = useSettings();
  const { busy, act } = useAct();
  const [pilot, setPilot] = useState(START_DEFAULTS.pilot);
  const [budget, setBudget] = useState(START_DEFAULTS.budget);
  const [dry, setDry] = useState<EvalDryRun | null>(null);
  const tokens = budget.trim() ? Number(budget) : null;
  const budgetInvalid = tokens !== null && (!Number.isFinite(tokens) || tokens <= 0);
  const again = exp.status !== "created";
  return (
    <section className="space-y-3 rounded-lg border border-border bg-card p-4 text-sm" aria-label="Start experiment">
      <h2 className="font-semibold">{again ? "Start again" : "Start"}</h2>
      <p className="text-muted-foreground">
        {dry ? "Check the estimate, then start." : "Run the dry run first: it estimates units, tokens and cost without calling a model."}
      </p>
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={pilot} onChange={(e) => { setPilot(e.target.checked); setDry(null); }} /> Pilot (one case, one repetition)
      </label>
      <div className="space-y-1">
        <Input aria-label="Token budget" placeholder="Token budget (optional)" value={budget} onChange={(e) => { setBudget(e.target.value); setDry(null); }} aria-invalid={budgetInvalid} />
        {budgetInvalid && <span className="text-xs text-destructive">a positive number of tokens</span>}
      </div>
      <div className="flex flex-wrap gap-2">
        <Button variant={dry ? "outline" : "default"} disabled={busy} onClick={async () => { try { setDry(await evalApi.dryRun(exp.id, pilot)); } catch (e) { notifyError(e); } }}>
          Dry run
        </Button>
        <Button
          variant={dry ? "default" : "outline"}
          disabled={!dry || busy || budgetInvalid}
          title={dry ? undefined : "Run the dry run first (FR-14)"}
          onClick={() => act(() => evalApi.start(exp.id, pilot, tokens ? { tokens, currency: null } : null, evalKeyHeaders(settings.providers)), pilot ? "Pilot started" : "Experiment started")}
        >
          <Play className="mr-1 h-4 w-4" /> {pilot ? "Start pilot" : "Start"}
        </Button>
      </div>
      {dry && <DryRunView dry={dry} />}
    </section>
  );
}

function DryRunView({ dry }: { dry: EvalDryRun }) {
  return (
    <div className="space-y-2" aria-label="Dry run">
      <p>
        {dry.units} units ({dry.units_to_run} to run) · {formatNumber(dry.total_tokens)} tokens · cost{" "}
        {dry.total_cost === null ? "unknown (no prices configured)" : dry.total_cost.toFixed(2)}
      </p>
      <p className="text-xs text-muted-foreground">estimate from {dry.estimate_source}</p>
      <SimpleTable
        columns={["Provider", "Runs", "Calls", "Tokens in", "Tokens out", "Cost"]}
        rows={Object.entries(dry.per_provider).map(([p, e]) => [p, String(e.runs), String(e.llm_calls), formatNumber(e.input_tokens), formatNumber(e.output_tokens), e.cost === null ? "–" : e.cost.toFixed(2)])}
      />
    </div>
  );
}
