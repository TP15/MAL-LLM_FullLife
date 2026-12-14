/** Runs created from a lifecycle use case (L1–L3): the case is remembered per run in this browser, so stage 2
 * and 3 can insert its system description and analysis question with one click. */
import type { StageId } from "./types";

const KEY = (runId: string) => `malc.usecase.${runId}`;

/** The case file that is the input of a stage (stage 1 uses `cti` as the run intent). */
export const USE_CASE_INPUT: Partial<Record<StageId, { file: string; label: string }>> = {
  dsl: { file: "cti", label: "threat report" },
  instance: { file: "system", label: "system description" },
  simulation: { file: "analysis", label: "analysis question" },
};

export function rememberUseCase(runId: string, caseId: string): void {
  try {
    localStorage.setItem(KEY(runId), caseId);
  } catch {
    /* storage unavailable: the buttons just do not appear */
  }
}

export function forgetUseCase(runId: string): void {
  try {
    localStorage.removeItem(KEY(runId));
  } catch {
    /* storage unavailable */
  }
}

export function useCaseOf(runId: string): string | null {
  try {
    return localStorage.getItem(KEY(runId));
  } catch {
    return null;
  }
}

/** Default run name for a use case, e.g. "L3 19:42". */
export function useCaseRunName(caseId: string, now = new Date()): string {
  return `${caseId} ${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}`;
}
