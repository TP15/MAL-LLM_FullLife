import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ArrowLeft } from "lucide-react";
import { AppHeader } from "@/components/layout/AppHeader";
import { Button } from "@/components/ui/button";
import { LcoPanel } from "@/components/lco/LcoPanel";
import { useRun } from "@/hooks/useRun";
import { WorkspaceProvider, type LcoTab } from "@/hooks/useWorkspace";

/** Full-screen LCO explorer (UI spec §4, §8). */
export default function LcoPage() {
  const { runId = "" } = useParams();
  const { data: lco } = useRun(runId);
  const [tab, setTab] = useState<LcoTab>("overview");
  const [focus, setFocus] = useState<string | null>(null);
  const [highlighted, setHighlighted] = useState<string | null>(null);
  return (
    <div className="min-h-screen">
      <AppHeader runId={runId} runName={lco?.name ?? undefined} />
      <main className="mx-auto max-w-workspace space-y-4 px-4 py-6">
        <div className="flex items-center gap-2">
          <Button variant="ghost" size="sm" asChild>
            <Link to={`/runs/${runId}/dsl`}>
              <ArrowLeft className="mr-1 h-4 w-4" /> Workspace
            </Link>
          </Button>
          <h1 className="text-xl font-semibold">Lifecycle Context Object</h1>
        </div>
        {!lco ? (
          <p className="text-muted-foreground">Loading…</p>
        ) : (
          <WorkspaceProvider
            value={{
              runId,
              lco,
              openLco: (t, f) => {
                setTab(t);
                setFocus(f ?? null);
              },
              highlightElement: setHighlighted,
              highlighted,
            }}
          >
            <LcoPanel lco={lco} tab={tab} onTab={setTab} focus={focus} />
          </WorkspaceProvider>
        )}
      </main>
    </div>
  );
}
