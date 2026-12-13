import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Lock, Maximize2, PanelRightClose, PanelRightOpen } from "lucide-react";
import { AppHeader } from "@/components/layout/AppHeader";
import { Stepper, stepperNodes, type StepKey } from "@/components/layout/Stepper";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Banner } from "@/components/common/Feedback";
import { LcoPanel } from "@/components/lco/LcoPanel";
import { StageView } from "@/components/stage/StageView";
import { ResultsView } from "@/components/simulation/ResultsView";
import { useRun } from "@/hooks/useRun";
import { useSettings } from "@/hooks/useSettings";
import { WorkspaceProvider, type LcoTab } from "@/hooks/useWorkspace";
import { ApiError } from "@/lib/api";
import { evalLink } from "@/lib/evalContext";
import { modelsUsed } from "@/lib/attribution";
import { STAGES, type StageId } from "@/lib/types";
import NotFound from "./NotFound";

const PANEL_KEY = "mal-copilot-lco-panel";

/** Workspace (UI spec §4): stepper, stage area (~65 %) and LCO context panel (~35 %). */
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
  const openLco = useCallback((t: LcoTab, f?: string) => {
    setTab(t);
    setFocus(f ?? null);
    setPanel(true);
    if (window.matchMedia("(max-width: 1023px)").matches) setSheet(true);
  }, []);

  if (error instanceof ApiError && error.status === 404) return <NotFound />;
  if (isLoading || !lco) {
    return (
      <div className="min-h-screen">
        <AppHeader runId={runId} />
        <p className="p-8 text-muted-foreground">{error ? "The run could not be loaded." : "Loading run…"}</p>
      </div>
    );
  }

  const active: StepKey = stage === "report" ? "report" : (stage as StageId);
  const node = stepperNodes(lco).find((n) => n.key === active);
  const used = modelsUsed(lco);
  const current = provider && mainModel ? `${provider.id} · ${mainModel}` : null;
  const switched = used.length > 0 && current !== null && !used.some((u) => u === current) && lco.token_ledger.some((e) => e.purpose === "generation");

  const lcoToggle = (
    <>
      <Button variant="outline" size="sm" className="hidden lg:inline-flex" onClick={togglePanel} aria-pressed={panel}>
        {panel ? <PanelRightClose className="mr-1 h-4 w-4" /> : <PanelRightOpen className="mr-1 h-4 w-4" />} LCO
      </Button>
      <Button variant="outline" size="sm" className="lg:hidden" onClick={() => setSheet(true)}>
        LCO
      </Button>
    </>
  );

  const stageArea = !node ? (
    <NotFound />
  ) : !node.reachable ? (
    <div className="glass-card mx-auto max-w-xl space-y-2 p-6 text-center">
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
      <div className="min-h-screen">
        <AppHeader runId={runId} runName={lco.name ?? undefined} extra={lcoToggle} />
        <div className="border-b border-border/50">
          <div className="mx-auto max-w-workspace px-4 py-2">
            <Stepper lco={lco} active={active} />
          </div>
        </div>
        <div className="mx-auto flex max-w-workspace gap-6 px-4 py-6">
          <main className="min-w-0 flex-1 space-y-4">
            {lco.eval_tag && (
              <Banner tone="info" title={`Evaluation run (experiment ${lco.eval_tag.experiment_id}, unit ${lco.eval_tag.unit_id})`}>
                This run was created by the evaluation module. Any gate it passed was approved by eval-auto only after a passing validator result. Treat it as read-only so the experiment stays reproducible.{" "}
                <Link className="text-primary underline" to={evalLink(lco.eval_tag.experiment_id, "progress", lco.eval_tag.unit_id)}>Back to the experiment</Link>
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
            <aside className="hidden w-[35%] shrink-0 lg:block" aria-label="Lifecycle Context Object">
              <div className="sticky top-24 max-h-[calc(100vh-7rem)] space-y-2 overflow-y-auto rounded-xl border border-border bg-card/60 p-3">
                <div className="flex items-center justify-between">
                  <h2 className="text-sm font-semibold">Lifecycle Context Object</h2>
                  <Button variant="ghost" size="sm" asChild aria-label="Open the LCO full screen">
                    <Link to={`/runs/${runId}/lco`}>
                      <Maximize2 className="h-4 w-4" />
                    </Link>
                  </Button>
                </div>
                <LcoPanel key={lco.run_id} lco={lco} tab={tab} onTab={setTab} focus={focus} />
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
      </div>
    </WorkspaceProvider>
  );
}
