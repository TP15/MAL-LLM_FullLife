import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Button } from "@/components/ui/button";
import { Banner } from "@/components/common/Feedback";
import { StageStatusChip } from "@/components/common/StatusChip";
import { GatePanel } from "@/components/gate/GatePanel";
import { Diamond } from "lucide-react";
import { STAGE_LABEL, STAGE_NUMBER, STAGES, type LCO, type StageId } from "@/lib/types";
import { ValidationChip } from "@/components/common/StatusChip";
import { CopilotPanel } from "./CopilotPanel";
import { ArtifactPanel } from "./ArtifactPanel";
import { ValidationPanel } from "./ValidationPanel";
import { DecisionsPanel } from "./DecisionsPanel";
import { latestPrimary, STAGE_TEXT } from "./stageConfig";

const TABS = ["copilot", "artifact", "validation", "decisions", "gate"] as const;
type Tab = (typeof TABS)[number];

/** One stage screen; all three stages share the same tabs (UI spec §6). */
export function StageView({ lco, stage }: { lco: LCO; stage: StageId }) {
  const [params, setParams] = useSearchParams();
  const tab = (TABS as readonly string[]).includes(params.get("tab") ?? "") ? (params.get("tab") as Tab) : "copilot";
  const setTab = (t: string) => setParams((p) => ({ ...Object.fromEntries(p), tab: t }), { replace: true });
  const [pendingLine, setPendingLine] = useState<number | null>(null);
  const status = lco.stage_status[stage];
  const latest = latestPrimary(lco, stage);
  const failed = latest?.validation && !latest.validation.passed;
  const errors = latest?.validation?.diagnostics.filter((d) => d.severity === "error").length ?? 0;
  // "Regenerate": show the generate form (input prefilled from this browser) and put the focus on it
  const regenerate = () => {
    setTab("copilot");
    window.setTimeout(() => {
      const target = document.getElementById(stage === "dsl" ? "stage-generate" : "stage-input");
      target?.scrollIntoView({ behavior: "smooth", block: "center" });
      target?.focus();
    }, 50);
  };
  const upstreamReopened = STAGES.slice(0, STAGES.indexOf(stage)).find((s) => lco.stage_status[s] !== "approved");

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="text-[17px] font-semibold tracking-tight">
          Stage {STAGE_NUMBER[stage]} · {STAGE_LABEL[stage]}
        </h2>
        <StageStatusChip status={status} />
        {latest && <span className="text-xs text-muted-foreground">latest version v{latest.version}</span>}
      </div>

      {/* the next step, said once at the top (D-064): a passing validator result waits for the human gate */}
      {latest?.validation?.passed && status === "ready_for_gate" && tab !== "gate" && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-card px-4 py-3">
          <div className="flex min-w-0 flex-1 flex-wrap items-center gap-3 text-[13.5px]">
            <ValidationChip result={latest.validation} />
            <span className="min-w-0 flex-1">
              Version {latest.version} passed the independent validator and waits for your decision at gate {STAGE_NUMBER[stage]}.
            </span>
          </div>
          <Button size="sm" onClick={() => setTab("gate")}>
            Review at gate {STAGE_NUMBER[stage]}
          </Button>
        </div>
      )}

      {status === "stale" && (
        <Banner
          tone="stale"
          title={`An upstream stage was reopened${upstreamReopened ? ` (stage ${STAGE_NUMBER[upstreamReopened]} is ${lco.stage_status[upstreamReopened].replace(/_/g, " ")})` : ""}. This stage must be regenerated.`}
          actions={
            <Button size="sm" variant="outline" onClick={regenerate}>
              Regenerate
            </Button>
          }
        >
          {stage === "dsl" ? "Click “Generate language” below." : `Check the ${STAGE_TEXT[stage].inputLabel?.toLowerCase()} below and click “${STAGE_TEXT[stage].generate}”.`}
        </Banner>
      )}
      {failed && status !== "approved" && (
        <Banner
          tone="error"
          title={`The latest version v${latest!.version} did not pass validation (${errors} ${errors === 1 ? "error" : "errors"}).`}
          actions={
            <>
              <Button size="sm" variant="outline" onClick={() => setTab("validation")}>
                Diagnostics
              </Button>
              <Button size="sm" variant="outline" onClick={() => setTab("copilot")}>
                Refine / Retry
              </Button>
              <Button size="sm" variant="outline" onClick={() => setTab("artifact")}>
                Edit
              </Button>
            </>
          }
        >
          All automatic repair attempts were used. Refine with an instruction, edit the artifact, or generate again.
        </Banner>
      )}

      <Tabs value={tab} onValueChange={setTab}>
        <TabsList className="flex-wrap">
          <TabsTrigger value="copilot">Copilot</TabsTrigger>
          <TabsTrigger value="artifact">Artifact</TabsTrigger>
          <TabsTrigger value="validation">Validation</TabsTrigger>
          <TabsTrigger value="decisions">Decisions</TabsTrigger>
          <TabsTrigger value="gate" className="ml-auto">
            <Diamond className={status === "approved" ? "h-3 w-3 fill-ok text-ok" : "h-3 w-3"} aria-hidden />
            Gate
          </TabsTrigger>
        </TabsList>
        <TabsContent value="copilot" className="mt-5">
          <CopilotPanel lco={lco} stage={stage} onShowArtifact={() => setTab("artifact")} />
        </TabsContent>
        <TabsContent value="artifact" className="mt-4">
          <ArtifactPanel lco={lco} stage={stage} pendingLine={pendingLine} onLineShown={() => setPendingLine(null)} />
        </TabsContent>
        <TabsContent value="validation" className="mt-4">
          <ValidationPanel
            lco={lco}
            stage={stage}
            onLocateLine={(line) => {
              setPendingLine(line);
              setTab("artifact");
            }}
          />
        </TabsContent>
        <TabsContent value="decisions" className="mt-4">
          <DecisionsPanel lco={lco} stage={stage} />
        </TabsContent>
        <TabsContent value="gate" className="mt-4">
          <GatePanel lco={lco} stage={stage} />
        </TabsContent>
      </Tabs>
    </div>
  );
}
