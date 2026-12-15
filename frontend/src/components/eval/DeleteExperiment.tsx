import { useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Trash2 } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { notifyError } from "@/hooks/useAction";
import { evalApi } from "@/lib/api";

/**
 * Confirmation for deleting an experiment with all its runs, recordings and scores (D-077). The server refuses
 * while the experiment runs or while another experiment analyses its runs.
 */
export function DeleteExperimentDialog({
  experimentId,
  open,
  onOpenChange,
  onDeleted,
  intro,
}: {
  experimentId: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onDeleted?: () => void | Promise<void>;
  intro?: ReactNode;
}) {
  const client = useQueryClient();
  const [busy, setBusy] = useState(false);
  const remove = async () => {
    setBusy(true);
    try {
      const result = await evalApi.remove(experimentId);
      toast.success(`Experiment ${experimentId} deleted`, {
        description: `${result.deleted_runs} ${result.deleted_runs === 1 ? "run" : "runs"} removed with it`,
      });
      onOpenChange(false);
      client.removeQueries({ queryKey: ["eval", "status", experimentId] });
      await client.invalidateQueries({ queryKey: ["eval"] });
      await client.invalidateQueries({ queryKey: ["runs"] });
      await client.invalidateQueries({ queryKey: ["projects"] });
      await onDeleted?.();
    } catch (error) {
      notifyError(error);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open={open} onOpenChange={(v) => !busy && onOpenChange(v)}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>Delete experiment “{experimentId}”?</DialogTitle>
          <DialogDescription asChild>
            <div className="space-y-2">
              {intro && <p>{intro}</p>}
              <p>
                The experiment and all its runs, recorded model answers, judge answers and scores are removed for good. Download the
                archive (Export) first if you may need the results again.
              </p>
            </div>
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)} disabled={busy}>
            Cancel
          </Button>
          <Button variant="destructive" onClick={remove} disabled={busy}>
            Delete experiment
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** Trash button with the confirmation; disabled while the experiment runs. */
export function DeleteExperimentButton({
  experimentId,
  running,
  onDeleted,
  label,
}: {
  experimentId: string;
  running: boolean;
  onDeleted?: () => void | Promise<void>;
  label?: string;
}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button
        variant={label ? "outline" : "ghost"}
        size={label ? "default" : "sm"}
        className={label ? "text-error" : undefined}
        aria-label={`Delete experiment ${experimentId}`}
        title={running ? "Pause or cancel the experiment before you delete it" : "Delete experiment"}
        disabled={running}
        onClick={(e) => {
          e.stopPropagation();
          setOpen(true);
        }}
      >
        <Trash2 className={label ? "mr-1 h-4 w-4" : "h-4 w-4"} />
        {label}
      </Button>
      <DeleteExperimentDialog experimentId={experimentId} open={open} onOpenChange={setOpen} onDeleted={onDeleted} />
    </>
  );
}
