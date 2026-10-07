import { createContext, useContext, type ReactNode } from "react";
import type { LCO } from "@/lib/types";

export type LcoTab = "overview" | "decisions" | "questions" | "glossary" | "artifacts" | "digests" | "gates" | "tokens" | "context";

interface WorkspaceValue {
  runId: string;
  lco: LCO;
  /** open the LCO panel on a tab; ``focus`` selects a decision/element */
  openLco: (tab: LcoTab, focus?: string) => void;
  highlightElement: (element: string | null) => void;
  highlighted: string | null;
}

const WorkspaceContext = createContext<WorkspaceValue | null>(null);

export function WorkspaceProvider({ value, children }: { value: WorkspaceValue; children: ReactNode }) {
  return <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>;
}

/** Null outside a run workspace (e.g. the runs list); chips then render without popovers. */
export function useWorkspace(): WorkspaceValue | null {
  return useContext(WorkspaceContext);
}
