// HTTP client for the MAL Copilot API. All paths are relative: in production the same container
// serves API and UI (D-030); in development Vite proxies /v1 to the API.

import type {
  CallRecord,
  JudgeCallRef,
  PromptCatalog,
  AssembledContext,
  EvalCase,
  EvalDryRun,
  EvalExperiment,
  EvalJudges,
  EvalSuite,
  EvalTable,
  EvalTemplate,
  BaseLanguagePreview,
  Findings,
  GateEvent,
  GateStatus,
  GoBackResult,
  ImageDescription,
  LCO,
  Metrics,
  ModelCatalogue,
  Project,
  ProjectList,
  RunSummary,
  SendBackPreview,
  SimulationStatus,
  StageDigest,
  StageId,
  StageRunResult,
  TokenLedgerEntry,
  ToolboxReport,
} from "./types";

/** Plain-language messages for the protocol's error codes (UI spec §9). */
export const ERROR_MESSAGES: Record<string, string> = {
  RUN_IN_EXPERIMENT: "This run belongs to an evaluation experiment and cannot be deleted on its own. Delete the experiment instead.",
  QUESTION_DISMISSED: "This question was marked as not relevant. Restore it first to answer it.",
  EXPERIMENT_STILL_RUNNING: "The experiment is running. Pause or cancel it before you delete it.",
  EXPERIMENT_IN_USE: "Another experiment analyses the runs of this one. Delete that experiment first.",
  ANSWER_SOURCE_MIXED: "This run already has answers from another source (live model or replay set). Switch the replay mode back, or start a new run or a branch.",
  PROVIDER_NOT_CONFIGURED: "A provider of this experiment has no key: enter one in the settings (gear icon).",
  EXPERIMENT_EXISTS: "An experiment with this ID exists already.",
  EXPERIMENT_RUNNING: "The experiment is already running.",
  NO_CALL_RECORD: "This call was recorded before prompts were stored, or prompt recording is switched off.",
  NO_REFERENCE_MODEL: "Only the lifecycle cases L1–L3 have a complete reference model.",
  PROJECT_NOT_EMPTY: "The project still contains runs. Move them to another project first.",
  UNKNOWN_PROJECT: "This project does not exist (any more).",
  PROJECT_NAME_REQUIRED: "A project needs a name.",
  NO_PRICES: "A currency budget needs prices on the server (MALC_EVAL_PRICES).",
  PREV_STAGE_NOT_APPROVED: "Approve the previous gate first.",
  DIGEST_MISSING: "The previous stage has no digest yet. Regenerate it at its gate.",
  DIGEST_OUTDATED: "The previous stage's digest is outdated. Regenerate it at its gate.",
  STAGE_LOCKED: "This stage is approved. Reopen it to make changes.",
  NO_PRIMARY_ARTIFACT: "Nothing has been generated in this stage yet.",
  NOT_VALIDATED: "The latest version has not been validated.",
  VALIDATION_FAILED: "The latest version did not pass validation.",
  WRONG_STATUS: "This action is not possible in the current stage status.",
  UNKNOWN_DECISION: "Unknown decision.",
  DECISION_OTHER_STAGE: "The decision belongs to another stage.",
  ALREADY_INVALIDATED: "The decision is already invalidated.",
  IMAGE_REJECTED: "Only PNG, JPEG, GIF and WEBP images up to the size limit are supported.",
  QUESTION_RESOLVED: "This question has already been answered.",
  QUESTION_SUPERSEDED: "This question belongs to outdated work and was superseded.",
  SEND_BACK_EMPTY: "There are no gaps or errors to send back.",
  SEND_BACK_DIRECTION: "Findings can only be sent back to an earlier gate.",
  ACTOR_REQUIRED: "Enter your supervisor name first.",
  ACCESS_REQUIRED: "Please enter the access code.",
  ACCESS_DENIED: "Wrong access code.",
  RUN_NOT_FOUND: "The run does not exist.",
  LLM_NOT_CONFIGURED: "No API key for this provider: enter one in the settings (gear icon).",
  LLM_SELECTION_REJECTED: "The selected provider or model is not allowed on this server.",
  LLM_TRANSPORT: "The LLM provider could not be reached. Try again later.",
  GOOGLE_CLOUD_ERROR: "Google Cloud refused the request (check the bucket name and the service account's permissions).",
  VERTEX_AI_DISABLED: "No Gemini API key was sent and the server's Vertex AI fallback is not enabled. Enter your Gemini key in the settings (gear icon).",
  LLM_PROVIDER_ERROR: "The LLM provider rejected the request (check key and model).",
  LLM_OUTPUT: "The model's answer did not fit the expected format.",
  STAGE_FAILED: "The stage could not complete.",
};

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public details: unknown = null,
  ) {
    super(message);
  }

  /** Friendly text for toasts: the mapped message, the server's message as detail. */
  get friendly(): string {
    return ERROR_MESSAGES[this.code] ?? this.message;
  }
}

export async function toApiError(response: Response): Promise<ApiError> {
  let body: { code?: string; message?: string; details?: unknown; detail?: unknown } = {};
  try {
    body = await response.json();
  } catch {
    /* not JSON */
  }
  const message = body.message ?? (typeof body.detail === "string" ? body.detail : `Request failed (${response.status})`);
  return new ApiError(response.status, body.code ?? `HTTP_${response.status}`, message, body.details ?? null);
}

export const ACCESS_REQUIRED_EVENT = "malc-access-required";

let headerSource: () => Record<string, string> = () => ({});

/** The settings provider registers how the LLM headers are built (keeps keys out of call sites). */
export function setLLMHeaderSource(source: () => Record<string, string>): void {
  headerSource = source;
}

interface RequestOptions {
  method?: string;
  json?: unknown;
  form?: FormData;
  llm?: boolean; // send the X-LLM-* headers
  headers?: Record<string, string>; // explicit headers (e.g. the key check of a non-active provider)
  signal?: AbortSignal;
  raw?: boolean; // return the Response
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = { ...(options.llm ? headerSource() : {}), ...options.headers };
  let body: BodyInit | undefined;
  if (options.json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.json);
  } else if (options.form) {
    body = options.form;
  }
  const response = await fetch(path, {
    method: options.method ?? (body ? "POST" : "GET"),
    headers,
    body,
    signal: options.signal,
  });
  if (!response.ok) {
    const error = await toApiError(response);
    // a public deployment protected by an access code (D-033): show the sign-in screen
    if (error.code === "ACCESS_REQUIRED") window.dispatchEvent(new Event(ACCESS_REQUIRED_EVENT));
    throw error;
  }
  if (options.raw) return response as unknown as T;
  if (response.status === 204) return undefined as T; // no body (DELETE), even if a JSON content type is sent
  const type = response.headers.get("content-type") ?? "";
  return (type.includes("application/json") ? response.json() : response.text()) as Promise<T>;
}

const run = (id: string) => `/v1/runs/${encodeURIComponent(id)}`;
const exp = (id: string) => `/v1/eval/experiments/${encodeURIComponent(id)}`;

/** Per-request keys of all providers for evaluation starts and scoring (WP7 FR-35); never stored server-side. */
export function evalKeyHeaders(providers: Record<string, { apiKey: string }>): Record<string, string> {
  const headers: Record<string, string> = {};
  for (const name of ["gemini", "anthropic", "openai"]) {
    const key = providers[name]?.apiKey;
    if (key) headers[`X-Eval-Key-${name[0].toUpperCase()}${name.slice(1)}`] = key;
  }
  return headers;
}

/** Evaluation endpoints (WP7 FR-36). */
export const evalApi = {
  cases: () => request<EvalCase[]>("/v1/eval/cases"),
  case: (id: string) => request<EvalCase>(`/v1/eval/cases/${encodeURIComponent(id)}`),
  openCaseAsRun: (id: string, actor: string) =>
    request<{ run_id: string; project_id: string | null }>(`/v1/eval/cases/${encodeURIComponent(id)}/open-as-run`, {
      json: { actor },
      llm: true,
    }),
  judgeCalls: (id: string) => request<JudgeCallRef[]>(`${exp(id)}/judge-calls`),
  judgeCall: (id: string, sha: string) => request<CallRecord>(`${exp(id)}/judge-calls/${encodeURIComponent(sha)}`),
  caseDownloadUrl: (id: string, name?: string) =>
    `/v1/eval/cases/${encodeURIComponent(id)}/download${name ? `/${encodeURIComponent(name)}` : ""}`,
  caseFile: (id: string, name: string) => request<string>(`/v1/eval/cases/${encodeURIComponent(id)}/files/${encodeURIComponent(name)}`),
  templates: () => request<EvalTemplate[]>("/v1/eval/templates"),
  providers: (headers: Record<string, string>) => request<Record<string, boolean>>("/v1/eval/providers", { headers }),
  experiments: (project?: string) =>
    request<EvalExperiment[]>(project ? `/v1/eval/experiments?project=${encodeURIComponent(project)}` : "/v1/eval/experiments"),
  create: (template: string, experimentId: string | null, overrides: Record<string, unknown>, projectId: string | null = null) =>
    request<EvalExperiment>("/v1/eval/experiments", { json: { template, experiment_id: experimentId, overrides, project_id: projectId } }),
  /** The paper's evaluation: all use cases in protocol order, finished ones skipped (D-080). */
  suite: () => request<EvalSuite>("/v1/eval/suite"),
  startSuite: (body: { templates: string[]; pilot: boolean; fake: boolean; project_id: string | null }, headers: Record<string, string>) =>
    request<EvalSuite>("/v1/eval/suite/start", { json: body, headers }),
  stopSuite: () => request<EvalSuite>("/v1/eval/suite/stop", { method: "POST" }),
  logUrl: (id: string) => `${exp(id)}/log`,
  dryRun: (id: string, pilot: boolean) => request<EvalDryRun>(`${exp(id)}/dry-run`, { json: { pilot } }),
  start: (id: string, pilot: boolean, budget: { tokens: number | null; currency: number | null } | null, headers: Record<string, string>) =>
    request<EvalExperiment>(`${exp(id)}/start`, { json: { pilot, budget }, headers }),
  pause: (id: string) => request<EvalExperiment>(`${exp(id)}/pause`, { method: "POST" }),
  cancel: (id: string) => request<EvalExperiment>(`${exp(id)}/cancel`, { method: "POST" }),
  /** Delete an experiment with all its runs, recordings and scores (D-077). */
  remove: (id: string) =>
    request<{ experiment_id: string; deleted_runs: number; deleted_project: string | null }>(exp(id), { method: "DELETE" }),
  status: (id: string) => request<EvalExperiment>(`${exp(id)}/status`),
  score: (id: string, headers: Record<string, string>, offline = false) =>
    request<{ records: number; errors: number; first_errors: string[] }>(`${exp(id)}/score`, { json: { offline, force: offline }, headers }),
  /** ``also``: companion experiments (A-ROLE rows in table A, B-ADH level in table D; D-079). */
  table: (id: string, table: EvalTableId, rescored: string | null, pilot = false, also: string[] = []) =>
    request<EvalTable>(`${exp(id)}/results?table=${table}${tableQuery(rescored, pilot, also)}`),
  tableUrl: (id: string, table: EvalTableId, format: "csv" | "md" | "tex", rescored: string | null, pilot = false, also: string[] = []) =>
    `${exp(id)}/results?table=${table}&format=${format}${tableQuery(rescored, pilot, also)}`,
  judges: (id: string) => request<EvalJudges>(`${exp(id)}/judges`),
  exportUrl: (id: string) => `${exp(id)}/export`,
};

export type EvalTableId = "A" | "B" | "C" | "P" | "D";

function tableQuery(rescored: string | null, pilot: boolean, also: string[]): string {
  return (
    (rescored ? `&rescored=${encodeURIComponent(rescored)}` : "") +
    (pilot ? "&pilot=true" : "") +
    (also.length ? `&also=${encodeURIComponent(also.join(","))}` : "")
  );
}

export const api = {
  session: () => request<{ required: boolean; authenticated: boolean }>("/v1/session"),
  login: (token: string) => request<{ required: boolean; authenticated: boolean }>("/v1/session", { json: { token } }),
  logout: () => request<{ required: boolean; authenticated: boolean }>("/v1/session", { method: "DELETE" }),
  models: () => request<ModelCatalogue>("/v1/llm/models"),
  checkKey: (headers: Record<string, string>) =>
    request<{ ok: boolean; provider: string; model: string; message: string }>("/v1/llm/check", { method: "POST", headers }),

  runs: (project?: string) => request<RunSummary[]>(project ? `/v1/runs?project=${encodeURIComponent(project)}` : "/v1/runs"),
  projects: () => request<ProjectList>("/v1/projects"),
  project: (id: string) => request<Project>(`/v1/projects/${encodeURIComponent(id)}`),
  createProject: (name: string, description: string) => request<Project>("/v1/projects", { json: { name, description } }),
  updateProject: (id: string, name: string, description: string) =>
    request<Project>(`/v1/projects/${encodeURIComponent(id)}`, { method: "PATCH", json: { name, description } }),
  deleteProject: (id: string) => request<void>(`/v1/projects/${encodeURIComponent(id)}`, { method: "DELETE" }),
  deleteRun: (runId: string) => request<void>(run(runId), { method: "DELETE" }),
  moveRun: (runId: string, projectId: string | null) =>
    request<{ run_id: string; project_id: string | null }>(`${run(runId)}/project`, { method: "PUT", json: { project_id: projectId } }),
  createRun: (name: string, prompt: string, files: File[], baseLanguageUrl = "", projectId = "") => {
    const form = new FormData();
    form.append("prompt", prompt);
    if (name) form.append("name", name);
    if (projectId) form.append("project_id", projectId);
    if (baseLanguageUrl.trim()) form.append("base_language_url", baseLanguageUrl.trim());
    files.forEach((f) => form.append("files", f));
    return request<{ run_id: string }>("/v1/runs", { form });
  },
  previewBaseLanguage: (url: string) => request<BaseLanguagePreview>("/v1/base-languages/preview", { json: { url } }),
  importRun: (file: File, projectId = "") => {
    const form = new FormData();
    form.append("file", file);
    if (projectId) form.append("project_id", projectId);
    return request<{ run_id: string }>("/v1/runs/import", { form });
  },
  run: (id: string) => request<LCO>(run(id)),
  artifactContent: async (id: string, artifactId: string) =>
    (await request<Response>(`${run(id)}/artifacts/${artifactId}/content`, { raw: true })).text(),
  context: (id: string, stage: StageId, task = "") =>
    request<AssembledContext>(`${run(id)}/context?stage=${stage}&task=${encodeURIComponent(task)}`),
  ledger: (id: string) => request<TokenLedgerEntry[]>(`${run(id)}/ledger`),
  ledgerCsvUrl: (id: string) => `${run(id)}/ledger?format=csv`,
  gateTimes: (id: string) => request<import("./types").GateTiming[]>(`${run(id)}/gate-times`),
  gateTimesCsvUrl: (id: string) => `${run(id)}/gate-times?format=csv`,
  ledgerCall: (id: string, index: number) => request<CallRecord>(`${run(id)}/ledger/${index}/call`),
  prompts: () => request<PromptCatalog>("/v1/prompts"),
  exportUrl: (id: string, withBlobs = true) => `${run(id)}/export?with_blobs=${withBlobs}`,
  handoffUrl: (id: string, stage: StageId) => `${run(id)}/handoff/${stage}`,

  generate: (id: string, stage: StageId, text: string, signal?: AbortSignal) =>
    stage === "dsl"
      ? request<StageRunResult>(`${run(id)}/dsl/generate`, { method: "POST", llm: true, signal })
      : request<StageRunResult>(`${run(id)}/${stage}/generate`, { json: { text }, llm: true, signal }),
  refine: (id: string, stage: StageId, instruction: string, actor: string, signal?: AbortSignal) =>
    request<StageRunResult>(`${run(id)}/${stage}/refine`, { json: { instruction, actor }, llm: true, signal }),
  edit: (id: string, stage: StageId, content: unknown, rationale: string | null, actor: string) =>
    request<StageRunResult>(`${run(id)}/${stage}/edit`, { json: { content, rationale, actor }, llm: true }),

  instance: (id: string) => request<{ instance: import("./types").InstanceSpec; gap_report: import("./types").GapReport }>(`${run(id)}/instance`),
  analysis: (id: string) => request<ToolboxReport>(`${run(id)}/instance/analysis`),

  gate: (id: string, stage: StageId) => request<GateStatus>(`${run(id)}/gates/${stage}`),
  approve: (id: string, stage: StageId, actor: string, comment: string | null) =>
    request<GateEvent>(`${run(id)}/gates/${stage}/approve`, { json: { actor, comment }, llm: true }),
  override: (id: string, stage: StageId, actor: string, decisionIds: string[], reason: string) =>
    request<GateEvent>(`${run(id)}/gates/${stage}/override`, { json: { actor, decision_ids: decisionIds, reason } }),
  reopen: (id: string, stage: StageId, actor: string, reason: string) =>
    request<GateEvent>(`${run(id)}/gates/${stage}/reopen`, { json: { actor, reason } }),
  /** Reopen a stage in a new branch run; the run itself stays unchanged (D-041). */
  branch: (id: string, stage: StageId, actor: string, reason: string, name: string | null) =>
    request<GoBackResult>(`${run(id)}/branches`, { json: { stage, actor, reason, name } }),
  sendBackPreview: (id: string) => request<SendBackPreview>(`${run(id)}/instance/send-back`),
  sendBack: (id: string, body: { actor: string; components: string[] | null; include_diagnostics: boolean; note: string | null; branch: boolean; name: string | null }) =>
    request<GoBackResult>(`${run(id)}/instance/send-back`, { json: body }),
  applyChangeRequest: (id: string, actor: string, artifactId: string | null, signal?: AbortSignal) =>
    request<StageRunResult>(`${run(id)}/dsl/apply-change-request`, { json: { actor, artifact_id: artifactId }, llm: true, signal }),
  regenerateDigest: (id: string, stage: StageId) =>
    request<StageDigest>(`${run(id)}/gates/${stage}/regenerate-digest`, { method: "POST", llm: true }),

  describeImage: (id: string, stage: StageId, file: File, signal?: AbortSignal) => {
    const form = new FormData();
    form.append("stage", stage);
    form.append("file", file);
    return request<ImageDescription>(`${run(id)}/images`, { form, llm: true, signal });
  },
  describeAttachment: (id: string, sha256: string) => {
    const form = new FormData();
    form.append("stage", "dsl");
    form.append("attachment_sha256", sha256);
    return request<ImageDescription>(`${run(id)}/images`, { form, llm: true });
  },
  correctImage: (id: string, imageId: string, text: string, actor: string) =>
    request<ImageDescription>(`${run(id)}/images/${encodeURIComponent(imageId)}/correct`, { json: { text, actor } }),
  imageUrl: (id: string, imageId: string) => `${run(id)}/images/${encodeURIComponent(imageId)}/content`,
  attachmentUrl: (id: string, sha256: string) => `${run(id)}/attachments/${sha256}/content`,

  answerQuestion: (id: string, questionId: string, actor: string, resolution: string) =>
    request<import("./types").OpenQuestion>(`${run(id)}/questions/${encodeURIComponent(questionId)}/answer`, { json: { actor, resolution } }),
  /** Mark an open question as not relevant (D-078); restore undoes it. */
  dismissQuestion: (id: string, questionId: string, actor: string, reason: string) =>
    request<import("./types").OpenQuestion>(`${run(id)}/questions/${encodeURIComponent(questionId)}/dismiss`, { json: { actor, reason: reason || null } }),
  restoreQuestion: (id: string, questionId: string) =>
    request<import("./types").OpenQuestion>(`${run(id)}/questions/${encodeURIComponent(questionId)}/restore`, { method: "POST" }),

  docs: () => request<import("./types").DocEntry[]>("/v1/docs"),
  docContent: (path: string) => request<string>(`/v1/docs/content?path=${encodeURIComponent(path)}`),
  serverSettings: () => request<import("./types").ServerSettings>("/v1/settings"),
  saveServerSettings: (values: Record<string, unknown>, actor?: string) =>
    request<import("./types").ServerSettings>("/v1/settings", { method: "PUT", json: { values, actor } }),
  resetServerSettings: () => request<import("./types").ServerSettings>("/v1/settings", { method: "DELETE" }),

  simulationStatus: (id: string) => request<SimulationStatus>(`${run(id)}/simulation/status`),
  runSimulation: (id: string, signal?: AbortSignal) =>
    request<Metrics>(`${run(id)}/simulation/run`, { method: "POST", llm: true, signal }),
  metrics: (id: string) => request<{ metrics: Metrics; findings: Findings }>(`${run(id)}/simulation/metrics`),
  simulationTrace: (id: string, variant: string, iteration: number) =>
    request<import("./types").TraceResult>(`${run(id)}/simulation/trace?variant=${encodeURIComponent(variant)}&iteration=${iteration}`),
  writeReport: (id: string, signal?: AbortSignal) =>
    request<StageRunResult>(`${run(id)}/simulation/report`, { method: "POST", llm: true, signal }),
  report: (id: string, links = true) => request<string>(`${run(id)}/simulation/report${links ? "" : "?links=false"}`),
};
