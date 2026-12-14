import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ArrowLeft } from "lucide-react";
import { AppShell, PageHeader } from "@/components/layout/AppHeader";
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
    <AppShell runId={runId} >
      <PageHeader
        crumb={
          <Link className="link" to={`/runs/${runId}/dsl`}>
            <ArrowLeft className="mr-1 inline h-3.5 w-3.5" aria-hidden />
            Workspace
          </Link>
        }
        title="Lifecycle Context Object"
        description="Everything the copilots may use: intent, decisions, glossary, artifacts with their sha256, digests, gate log and the context the next stage receives."
      />
      <main className="mx-auto max-w-workspace space-y-4 px-6 py-6 lg:px-8">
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
    </AppShell>
  );
}
