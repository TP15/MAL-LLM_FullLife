import type { ArtifactKind, ImageDescription, LCO, StageArtifact, StageId } from "@/lib/types";

export const PRIMARY_KIND: Record<StageId, ArtifactKind> = { dsl: "mal_source", instance: "instance_model", simulation: "sim_config" };

export const STAGE_TEXT: Record<StageId, { generate: string; inputLabel?: string; placeholder?: string; refinePlaceholder: string }> = {
  dsl: {
    generate: "Generate language",
    refinePlaceholder: "Ask the copilot to change something, e.g. “add a Router asset that firewalls the network”…",
  },
  instance: {
    generate: "Generate instance model",
    inputLabel: "System description",
    placeholder: "Describe the concrete system: hosts, networks, users, credentials, data – and which defenses are in place…",
    refinePlaceholder: "Ask the copilot to change something, e.g. “the database server also belongs to the DMZ”…",
  },
  simulation: {
    generate: "Generate simulation config",
    inputLabel: "Analysis intent",
    placeholder: "e.g. Internet attacker with access to the DMZ – which paths reach the database, and what changes if MFA is enabled?",
    refinePlaceholder: "Ask the copilot to change something, e.g. “add a variant with the database server patched”…",
  },
};

export function versions(lco: LCO, stage: StageId, kind: ArtifactKind = PRIMARY_KIND[stage]): StageArtifact[] {
  return lco.artifacts.filter((a) => a.stage === stage && a.kind === kind).sort((a, b) => b.version - a.version);
}

export function latestPrimary(lco: LCO, stage: StageId): StageArtifact | undefined {
  return versions(lco, stage)[0];
}

/** Locally remembered instructions per artifact (the LCO stores decisions, not chat turns). */
const KEY = "mal-copilot-turns";
export function rememberTurn(runId: string, artifactId: string, text: string): void {
  try {
    const all = JSON.parse(sessionStorage.getItem(KEY) ?? "{}") as Record<string, string>;
    all[`${runId}:${artifactId}`] = text;
    sessionStorage.setItem(KEY, JSON.stringify(all));
  } catch {
    /* storage unavailable */
  }
}
export function recalledTurn(runId: string, artifactId: string): string | undefined {
  try {
    return (JSON.parse(sessionStorage.getItem(KEY) ?? "{}") as Record<string, string>)[`${runId}:${artifactId}`];
  } catch {
    return undefined;
  }
}

/**
 * The last input text of stage 2/3 per run, kept in this browser so that "Regenerate" after a reopen
 * or "Generate again" after a reload does not need the whole system description again.
 */
const INPUT_KEY = "mal-copilot-inputs";
export function rememberInput(runId: string, stage: StageId, text: string): void {
  try {
    const all = JSON.parse(localStorage.getItem(INPUT_KEY) ?? "{}") as Record<string, string>;
    all[`${runId}:${stage}`] = text;
    localStorage.setItem(INPUT_KEY, JSON.stringify(all));
  } catch {
    /* storage unavailable or full */
  }
}
/** Drop the remembered inputs of a deleted run (D-063). */
export function forgetInputs(runId: string): void {
  try {
    const all = JSON.parse(localStorage.getItem(INPUT_KEY) ?? "{}") as Record<string, string>;
    for (const key of Object.keys(all)) if (key.startsWith(`${runId}:`)) delete all[key];
    localStorage.setItem(INPUT_KEY, JSON.stringify(all));
  } catch {
    /* storage unavailable */
  }
}
export function recalledInput(runId: string, stage: StageId): string {
  try {
    return (JSON.parse(localStorage.getItem(INPUT_KEY) ?? "{}") as Record<string, string>)[`${runId}:${stage}`] ?? "";
  } catch {
    return "";
  }
}

/** A branch run starts with the remembered inputs of its parent (D-041). */
export function carryInputs(fromRun: string, toRun: string): void {
  for (const stage of ["instance", "simulation"] as StageId[]) {
    const text = recalledInput(fromRun, stage);
    if (text && !recalledInput(toRun, stage)) rememberInput(toRun, stage, text);
  }
}

/** A change request of stage 1 the copilot has not worked on yet (D-040). */
export function pendingChangeRequest(lco: LCO): StageArtifact | undefined {
  const request = versions(lco, "dsl", "change_request")[0];
  const source = latestPrimary(lco, "dsl");
  if (!request || lco.stage_status.dsl === "approved") return undefined;
  return !source || source.created_at < request.created_at ? request : undefined;
}

/** How an image description is inserted into a stage input (D-037): marked, so it is checked. */
export function imageBlock(d: ImageDescription): string {
  return `--- Image ${d.filename} (${d.image_id}, described by ${d.model ?? "a vision model"}; check it against the image) ---\n${d.text}`;
}
