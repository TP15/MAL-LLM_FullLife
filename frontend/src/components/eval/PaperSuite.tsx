import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { CheckCircle2, Circle, Loader2, PlayCircle, Square, XCircle, MinusCircle } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { notifyError } from "@/hooks/useAction";
import { useSettings } from "@/hooks/useSettings";
import { evalApi, evalKeyHeaders } from "@/lib/api";
import { evalLink } from "@/lib/evalContext";
import { formatTime } from "@/lib/format";
import type { EvalExperiment, EvalSuite, EvalSuiteStep, EvalTemplate } from "@/lib/types";

/** Run order of the protocol (docs/evaluation_protocol.md §5); the server sorts the same way (D-080). */
export const PAPER_ORDER = ["A-CAL", "A-SYN", "A-ROLE", "A-SEM", "B-ADH", "B-OVR", "B-DOC", "B-DOC-OVR"];

export function useSuite() {
  return useQuery({
    queryKey: ["eval", "suite"],
    queryFn: evalApi.suite,
    refetchInterval: (q) => (q.state.data?.status === "running" ? 3000 : 15000),
  });
}

/**
 * "Run paper evaluation" (D-080): every use case of the paper in protocol order, one after the other.
 * Experiments get the template's ID; an existing one is reused, a finished one is skipped.
 */
export function RunPaperEvaluationButton({ experiments, projectId }: { experiments: EvalExperiment[]; projectId: string | null }) {
  const suite = useSuite();
  const [open, setOpen] = useState(false);
  const running = suite.data?.status === "running";
  return (
    <>
      <Button variant="outline" disabled={running} title={running ? "The paper evaluation is running" : undefined} onClick={() => setOpen(true)}>
        <PlayCircle className="mr-1 h-4 w-4" /> Run paper evaluation
      </Button>
      {open && <SuiteDialog open={open} onOpenChange={setOpen} experiments={experiments} projectId={projectId} />}
    </>
  );
}

function SuiteDialog({
  open,
  onOpenChange,
  experiments,
  projectId,
}: {
  open: boolean;
  onOpenChange: (v: boolean) => void;
  experiments: EvalExperiment[];
  projectId: string | null;
}) {
  const { settings } = useSettings();
  const client = useQueryClient();
  const templates = useQuery({ queryKey: ["eval", "templates"], queryFn: evalApi.templates });
  const all = useQuery({ queryKey: ["eval", "experiments", ""], queryFn: () => evalApi.experiments() });
  const byId = new Map((all.data ?? experiments).map((x) => [x.id, x]));
  const ordered: EvalTemplate[] = PAPER_ORDER.map((id) => templates.data?.find((t) => t.id === id)).filter((t): t is EvalTemplate => !!t);
  const [selected, setSelected] = useState<string[]>(PAPER_ORDER);
  const [pilot, setPilot] = useState(false);
  const [fake, setFake] = useState(settings.activeProvider === "fake");
  const [busy, setBusy] = useState(false);
  const toggle = (id: string) => setSelected((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]));
  const start = async () => {
    setBusy(true);
    try {
      const chosen = PAPER_ORDER.filter((id) => selected.includes(id));
      await evalApi.startSuite({ templates: chosen, pilot, fake, project_id: projectId }, evalKeyHeaders(settings.providers));
      toast.success(pilot ? "Pilots of the paper evaluation started" : "Paper evaluation started");
      onOpenChange(false);
      await client.invalidateQueries({ queryKey: ["eval"] });
    } catch (error) {
      notifyError(error);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open={open} onOpenChange={(v) => !busy && onOpenChange(v)}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>Run the paper evaluation</DialogTitle>
          <DialogDescription>
            Runs the selected use cases one after the other in the order of the protocol, each with its scorers and judges. A use case uses
            the experiment with its own ID: an existing one is resumed, a finished one is skipped. No dry run is shown here; check the
            estimates of single experiments first if the cost matters.
          </DialogDescription>
        </DialogHeader>
        <fieldset className="space-y-1.5" aria-label="Use cases">
          {ordered.map((t) => {
            const existing = byId.get(t.id);
            const finished = existing?.status === "finished";
            return (
              <label key={t.id} className="flex items-start gap-2 rounded-md px-2 py-1.5 text-sm hover:bg-muted/50">
                <input type="checkbox" className="mt-1" checked={selected.includes(t.id)} onChange={() => toggle(t.id)} aria-label={t.id} />
                <span className="flex-1">
                  <span className="font-medium">{t.id}</span>{" "}
                  <span className="text-muted-foreground">{t.title.replace(new RegExp(`^${t.id}:\\s*`), "")}</span>
                  <span className="block text-xs text-muted-foreground">
                    {finished ? "finished: skipped" : existing ? `exists (${existing.status}): resumed` : "created from the template"}
                  </span>
                </span>
              </label>
            );
          })}
        </fieldset>
        <div className="space-y-1.5 text-sm">
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={pilot} onChange={(e) => setPilot(e.target.checked)} /> Pilots only (one case, one repetition per use case)
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={fake} onChange={(e) => setFake(e.target.checked)} /> Offline: fake generators and judges (for new experiments; no key, no cost)
          </label>
          {!pilot && !fake && (
            <p className="rounded-md border border-warn/40 bg-warn/10 px-3 py-2 text-xs">
              The full batch calls real models for several hundred runs and costs money. The protocol recommends the pilots and their checks first.
            </p>
          )}
        </div>
        <DialogFooter>
          <Button variant="outline" disabled={busy} onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button disabled={busy || !selected.length} onClick={start}>
            <PlayCircle className="mr-1 h-4 w-4" /> {pilot ? "Start pilots" : "Start"} ({selected.length})
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** Progress of the paper evaluation above the experiment list; hidden until it was started once. */
export function SuiteBanner() {
  const suite = useSuite();
  const client = useQueryClient();
  const [busy, setBusy] = useState(false);
  const s: EvalSuite | undefined = suite.data;
  if (!s || s.status === "idle") return null;
  const done = s.steps.filter((x) => x.outcome === "finished" || x.outcome === "skipped").length;
  const stop = async () => {
    setBusy(true);
    try {
      await evalApi.stopSuite();
      toast.success("Paper evaluation stopped");
      await client.invalidateQueries({ queryKey: ["eval"] });
    } catch (error) {
      notifyError(error);
    } finally {
      setBusy(false);
    }
  };
  const label = { running: "running", finished: "finished", stopped: "stopped", interrupted: "interrupted", idle: "" }[s.status];
  return (
    <section className="space-y-2 rounded-lg border border-border bg-card p-4 text-sm" aria-label="Paper evaluation">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="font-semibold">Paper evaluation{s.pilot ? " (pilots)" : ""}{s.fake ? " · offline" : ""}</h2>
        <span className="text-muted-foreground">
          {label} · {done} / {s.steps.length} use cases{s.message ? ` · ${s.message}` : ""}
        </span>
        <span className="flex-1" />
        <span className="text-xs text-muted-foreground">started {formatTime(s.started_at)}</span>
        {s.status === "running" && (
          <Button size="sm" variant="outline" className="text-error" disabled={busy || s.stop_requested} onClick={stop}>
            <Square className="mr-1 h-4 w-4" /> {s.stop_requested ? "Stopping…" : "Stop"}
          </Button>
        )}
      </div>
      <ol className="flex flex-wrap gap-2" aria-label="Use cases of the paper evaluation">
        {s.steps.map((step) => (
          <li key={step.template}>
            <Link to={evalLink(step.experiment_id)} title={step.message || step.title} className="inline-flex items-center gap-1 rounded-md border border-border px-2 py-1 text-xs hover:bg-muted/50">
              <StepIcon step={step} /> {step.template}
            </Link>
          </li>
        ))}
      </ol>
      {(s.status === "stopped" || s.status === "interrupted") && (
        <p className="text-xs text-muted-foreground">Start it again to continue: finished use cases are skipped and finished units are not run again.</p>
      )}
    </section>
  );
}

function StepIcon({ step }: { step: EvalSuiteStep }) {
  switch (step.outcome) {
    case "running":
      return <Loader2 className="h-3.5 w-3.5 animate-spin" aria-label="running" />;
    case "finished":
      return <CheckCircle2 className="h-3.5 w-3.5 text-ok" aria-label="finished" />;
    case "skipped":
      return <MinusCircle className="h-3.5 w-3.5 text-muted-foreground" aria-label="skipped (already finished)" />;
    case "failed":
    case "stopped":
      return <XCircle className="h-3.5 w-3.5 text-error" aria-label={step.outcome} />;
    default:
      return <Circle className="h-3.5 w-3.5 text-muted-foreground" aria-label="pending" />;
  }
}
