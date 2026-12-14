import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Lock, PanelRightClose, PanelRightOpen } from "lucide-react";
import { AppShell } from "@/components/layout/AppHeader";
import { Stepper, stepperNodes, type StepKey } from "@/components/layout/Stepper";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Banner } from "@/components/common/Feedback";
import { LcoPanel } from "@/components/lco/LcoPanel";
import { ContextSummary } from "@/components/lco/ContextSummary";
import { StageView } from "@/components/stage/StageView";
import { ResultsView } from "@/components/simulation/ResultsView";
import { useRun } from "@/hooks/useRun";
import { useSettings } from "@/hooks/useSettings";
import { WorkspaceProvider, type LcoTab } from "@/hooks/useWorkspace";
import { api, ApiError } from "@/lib/api";
import { formatTime } from "@/lib/format";
import { evalLink } from "@/lib/evalContext";
import { modelsUsed } from "@/lib/attribution";
import { STAGES, type StageId } from "@/lib/types";
import NotFound from "./NotFound";

const PANEL_KEY = "mal-copilot-lco-panel";

/** Workspace (UI spec §4, redesign D-064): run header with the lifecycle line, stage area, context summary. */
export default function WorkspacePage() {
  const { runId = "", stage = "dsl" } = useParams();
  const { data: lco, error, isLoading } = useRun(runId);
  const { provider, mainModel } = useSettings();
  const [panel, setPanel] = useState(() => {
    try {
      return localStorage.getItem(PANEL_KEY) !== "closed";
    } catch {
      return true;
    }
  });
  const [sheet, setSheet] = useState(false);
  const [tab, setTab] = useState<LcoTab>("overview");
  const [focus, setFocus] = useState<string | null>(null);
  const [highlighted, setHighlighted] = useState<string | null>(null);
  // another run: the LCO panel starts at its overview, without a focus or highlight of the previous run
  useEffect(() => {
    setTab("overview");
    setFocus(null);
    setHighlighted(null);
  }, [runId]);

  const togglePanel = () => {
    setPanel((p) => {
      try {
        localStorage.setItem(PANEL_KEY, p ? "closed" : "open");
      } catch {
        /* ignore */
      }
      return !p;
    });
  };
  // the side column shows a summary; the full LCO (all nine views) opens in a drawer
  const openLco = useCallback((t: LcoTab, f?: string) => {
    setTab(t);
    setFocus(f ?? null);
    setSheet(true);
  }, []);
  const { data: projects } = useQuery({ queryKey: ["projects"], queryFn: api.projects });

  if (error instanceof ApiError && error.status === 404) return <NotFound />;
  if (isLoading || !lco) {
    return (
      <AppShell runId={runId}>
        <p className="p-8 text-muted-foreground">{error ? "The run could not be loaded." : "Loading run…"}</p>
      </AppShell>
    );
  }

  const active: StepKey = stage === "report" ? "report" : (stage as StageId);
  const node = stepperNodes(lco).find((n) => n.key === active);
  const used = modelsUsed(lco);
  const current = provider && mainModel ? `${provider.id} · ${mainModel}` : null;
  const switched = used.length > 0 && current !== null && !used.some((u) => u === current) && lco.token_ledger.some((e) => e.purpose === "generation");

  const project = projects?.projects.find((p) => p.project_id === lco.project_id);
  const lcoToggle = (
    <>
      <Button variant="outline" size="sm" className="hidden xl:inline-flex" onClick={togglePanel} aria-pressed={panel}>
        {panel ? <PanelRightClose className="h-4 w-4" /> : <PanelRightOpen className="h-4 w-4" />} Context
      </Button>
      <Button variant="outline" size="sm" className="xl:hidden" onClick={() => setSheet(true)}>
        LCO
      </Button>
    </>
  );

  const stageArea = !node ? (
    <NotFound />
  ) : !node.reachable ? (
    <div className="mx-auto max-w-xl space-y-2 py-10 text-center">
      <Lock className="mx-auto h-6 w-6 text-locked" aria-hidden />
      <h1 className="text-lg font-semibold">This step is not reachable yet</h1>
      <p className="text-sm text-muted-foreground">{node.reason}. Approve the previous gate to continue.</p>
      <Button variant="outline" asChild>
        <Link to={`/runs/${runId}/${STAGES.find((s) => lco.stage_status[s] !== "approved") ?? "dsl"}`}>Go to the current stage</Link>
      </Button>
    </div>
  ) : stage === "report" ? (
    <ResultsView key={lco.run_id} lco={lco} />
  ) : (
    // keyed: inputs, comments, dialogs and version choices of one stage or run never carry over to another
    <StageView key={`${lco.run_id}:${stage}`} lco={lco} stage={stage as StageId} />
  );

  return (
    <WorkspaceProvider value={{ runId, lco, openLco, highlightElement: setHighlighted, highlighted }}>
      <AppShell runId={runId}>
        <header className="border-b border-border px-6 pt-5 lg:px-8">
          <div className="flex flex-wrap items-start justify-between gap-4 pb-3">
            <div className="min-w-0">
              <div className="label-quiet">
                <Link to={project ? `/?project=${encodeURIComponent(project.project_id)}` : "/"} className="hover:text-foreground">
                  {project ? project.name : "Runs"}
                </Link>{" "}
                / Run
              </div>
              <h1 className="mt-0.5 truncate text-[22px] font-semibold tracking-tight">{lco.name || lco.user_intent.text.split("\n")[0].slice(0, 80) || "Untitled run"}</h1>
              <p className="text-[12.5px] text-muted-foreground">
                <span className="font-mono">{lco.run_id.slice(0, 8)}</span> · created {formatTime(lco.created_at)}
                {lco.forked_from && <> · branch of <span className="font-mono">{lco.forked_from.run_id.slice(0, 8)}</span></>}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">{lcoToggle}</div>
          </div>
          <Stepper lco={lco} active={active} />
        </header>
        <div className="flex">
          <main className="min-w-0 flex-1 space-y-4 px-6 py-6 lg:px-8">
            {lco.eval_tag && (
              <Banner tone="info" title={`Evaluation run (experiment ${lco.eval_tag.experiment_id}, unit ${lco.eval_tag.unit_id})`}>
                This run was created by the evaluation module. Any gate it passed was approved by eval-auto only after a passing validator result. Treat it as read-only so the experiment stays reproducible.{" "}
                <Link className="link" to={evalLink(lco.eval_tag.experiment_id, "progress", lco.eval_tag.unit_id)}>Back to the experiment</Link>
              </Banner>
            )}
            {switched && (
              <Banner tone="info" title={`The active model (${current}) differs from the one that produced this run's artifacts (${used.join(", ")}).`}>
                Switching models mid-run is allowed; the token ledger records which model produced each artifact. Keep it in mind for reproducibility and the evaluation.
              </Banner>
            )}
            {stageArea}
          </main>
          {panel && (
            <aside className="hidden w-[340px] shrink-0 border-l border-border xl:block" aria-label="Lifecycle context">
              <div className="sticky top-0 max-h-screen overflow-y-auto px-6 py-6">
                <ContextSummary lco={lco} />
              </div>
            </aside>
          )}
        </div>
        <Sheet open={sheet} onOpenChange={setSheet}>
          <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-xl">
            <SheetHeader>
              <SheetTitle>Lifecycle Context Object</SheetTitle>
            </SheetHeader>
            <div className="mt-3">
              <LcoPanel key={lco.run_id} lco={lco} tab={tab} onTab={setTab} focus={focus} />
            </div>
          </SheetContent>
        </Sheet>
      </AppShell>
    </WorkspaceProvider>
  );
}
