import { useState } from "react";
import { Trash2 } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { forgetInputs } from "@/components/stage/stageConfig";
import { notifyError } from "@/hooks/useAction";
import { api } from "@/lib/api";
import type { RunSummary } from "@/lib/types";
import { forgetUseCase } from "@/lib/useCase";

/** Delete a run with its artifacts after a confirmation (D-063). Branches stay; evaluation runs cannot be deleted. */
export function DeleteRunButton({ run, branches, onDeleted }: { run: RunSummary; branches: number; onDeleted: () => Promise<void> }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const name = run.name || run.run_id.slice(0, 8);
  const remove = async () => {
    setBusy(true);
    try {
      await api.deleteRun(run.run_id);
      forgetInputs(run.run_id);
      forgetUseCase(run.run_id);
      toast.success(`Run ${name} deleted`);
      setOpen(false);
      await onDeleted();
    } catch (error) {
      notifyError(error);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <Button
        variant="ghost"
        size="sm"
        aria-label="Delete run"
        onClick={() => setOpen(true)}
        disabled={!!run.eval_tag}
        title={run.eval_tag ? "Runs of an evaluation experiment cannot be deleted on their own" : "Delete run"}
      >
        <Trash2 className="h-4 w-4" />
      </Button>
      <Dialog open={open} onOpenChange={(v) => !busy && setOpen(v)}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>Delete run “{name}”?</DialogTitle>
            <DialogDescription>
              The run and all its artifacts, decisions, gate events and the token ledger are removed for good. Export the run first if you
              may need it again.
              {branches > 0 && ` Its ${branches === 1 ? "branch stays" : `${branches} branches stay`} complete and can still be opened.`}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setOpen(false)} disabled={busy}>
              Cancel
            </Button>
            <Button variant="destructive" onClick={remove} disabled={busy}>
              Delete run
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
