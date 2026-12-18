// Types of the backend API. They mirror the Pydantic models in src/mal_copilot/lco/models.py and the
// endpoint responses in src/mal_copilot/api/app.py; keep both in sync.

export type StageId = "dsl" | "instance" | "simulation";
export const STAGES: StageId[] = ["dsl", "instance", "simulation"];
export const STAGE_LABEL: Record<StageId, string> = { dsl: "Language", instance: "Instance model", simulation: "Simulation" };
export const STAGE_NUMBER: Record<StageId, number> = { dsl: 1, instance: 2, simulation: 3 };

export type StageStatus = "not_started" | "in_progress" | "ready_for_gate" | "approved" | "stale";
export type Severity = "error" | "warning" | "info";

export interface Diagnostic {
  severity: Severity;
  code: string;
  message: string;
  location: string | null;
}

export interface ValidationResult {
  validator: string;
  validator_version: string;
  passed: boolean;
  diagnostics: Diagnostic[];
  checked_artifact_sha256: string;
  checked_at: string;
}

export type ArtifactKind =
  | "mal_json"
  | "mal_source"
  | "instance_model"
  | "gap_report"
  | "sim_config"
  | "sim_results"
  | "metrics"
  | "analyst_report"
  | "change_request"
  | string;

export interface StageArtifact {
  artifact_id: string;
  run_id: string;
  stage: StageId;
  kind: ArtifactKind;
  version: number;
  blob_uri: string;
  sha256: string;
  size_bytes: number;
  media_type: string;
  created_by: "copilot" | "human";
  supersedes: string | null;
  validation: ValidationResult | null;
  created_at: string;
}

export interface DesignDecision {
  decision_id: string;
  run_id: string;
  stage: StageId;
  summary: string;
  rationale: string;
  assumptions: string[];
  affected_elements: string[];
  origin: "copilot_proposed" | "human_directed";
  rationale_drafted_by_llm: boolean;
  source_artifact_id: string | null;
  status: "active" | "invalidated" | "superseded";
  invalidated_by_event: string | null;
  invalidation_reason: string | null;
  /** gate event that retired the decision when an earlier stage was reopened (D-039) */
  superseded_by?: string | null;
  created_at: string;
}

export interface OpenQuestion {
  question_id: string;
  raised_in_stage: StageId;
  target_stage: StageId;
  text: string;
  status: "open" | "resolved" | "superseded" | "dismissed";
  resolution: string | null;
  resolved_by?: string | null;
  resolved_at?: string | null;
  about?: string | null;
  source_artifact_id?: string | null;
  /** gate event or artifact that retired the question (D-039) */
  superseded_by?: string | null;
  /** marked as not relevant by the supervisor (D-078) */
  dismissed_by?: string | null;
  dismissed_at?: string | null;
  dismissal_reason?: string | null;
  /** answer proposed by a copilot after a change; the supervisor accepts or ignores it (D-040) */
  proposed_resolution?: string | null;
  proposed_by?: string | null;
  created_at: string;
}

export interface GlossaryEntry {
  stage: StageId;
  element: string;
  kind: string;
  definition: string;
  source_artifact_id: string;
}

export interface StageDigest {
  stage: StageId;
  intent_summary: string;
  key_decision_ids: string[];
  open_question_ids: string[];
  glossary_elements: string[];
  based_on_artifact_id: string;
  based_on_artifact_sha256?: string;
  generated_by_model: string;
  seq: number;
  generated_at: string;
}

/** Time from "ready for gate" to a gate decision (UI spec §12, D-054). */
export interface GateTiming {
  event_id: string;
  stage: StageId;
  action: string;
  actor: string;
  ready_at: string | null;
  decided_at: string;
  seconds: number | null;
}

export interface GateEvent {
  event_id: string;
  stage: StageId;
  action: "approve" | "override" | "reopen" | "send_back" | string;
  actor: string;
  comment: string | null;
  artifact_id: string | null;
  invalidated_decision_ids: string[];
  stale_stages: StageId[];
  superseded_decision_ids?: string[];
  superseded_question_ids?: string[];
  source_stage?: StageId | null;
  origin?: "api" | "cli" | "eval" | null; // code path that produced the event (D-062)
  timestamp: string;
}

export interface TokenLedgerEntry {
  stage: StageId | null;
  purpose: string;
  provider: string;
  model: string;
  input_tokens: number;
  output_tokens: number;
  cached_tokens: number;
  latency_ms: number;
  attempt: number;
  succeeded: boolean;
  timestamp: string;
  /** the stored call: system prompt, prompt, schema, answer (D-050) */
  call_blob_uri?: string | null;
  call_sha256?: string | null;
}

/** One model call as sent and answered (D-050). */
export interface CallRecord {
  kind: string;
  provider: string;
  model: string | null;
  purpose: string;
  stage: string | null;
  attempt: number;
  temperature: number | null;
  max_output_tokens: number | null;
  system: string;
  prompt: string;
  schema_name: string | null;
  response_schema: Record<string, unknown> | null;
  images: { media_type: string; size_bytes: number }[];
  response: string | null;
  error: string | null;
}

export interface PromptEntry {
  id: string;
  title: string;
  used_for: string;
  kind: "system" | "template" | "instruction" | "judge";
  purposes: string[];
  stage: string | null;
  text: string;
  placeholders: string[];
  source: string;
  note: string;
}

export interface PromptCatalog {
  note: string;
  recording: boolean;
  groups: { id: string; title: string; description: string; prompts: PromptEntry[] }[];
}

export interface JudgeCallRef {
  unit_id: string;
  artefact: string;
  scorer: string;
  judge: string | null;
  call: string;
  call_sha256: string;
}

/** Existing MAL language the stage-1 language extends (D-042). */
export interface BaseLanguageRef {
  source_url: string;
  repository: string;
  ref: string;
  commit_sha: string | null;
  entry_path: string;
  language_id: string;
  version: string;
  files: { path: string; blob_uri: string; sha256: string; size_bytes: number }[];
  flattened_blob_uri: string;
  flattened_sha256: string;
  asset_count: number;
  association_count: number;
  imported_at: string;
}

export interface BaseLanguagePreview {
  repository: string;
  ref: string;
  commit_sha: string | null;
  entry_path: string;
  files: string[];
  language_id: string;
  version: string;
  assets: string[];
  association_count: number;
}

export interface AttachmentRef {
  filename: string;
  blob_uri: string;
  sha256: string;
  size_bytes: number;
  media_type: string;
}

/** Text that stands for an uploaded image (D-037); a human correction supersedes the model's text. */
export interface ImageDescription {
  image_id: string;
  stage: StageId;
  filename: string;
  media_type: string;
  blob_uri: string;
  sha256: string;
  size_bytes: number;
  text: string;
  created_by: "copilot" | "human";
  actor: string | null;
  provider: string | null;
  model: string | null;
  supersedes: string | null;
  created_at: string;
}

/** Where a branch run came from (D-041). */
export interface ForkOrigin {
  run_id: string;
  run_name: string | null;
  stage: StageId;
  actor: string;
  reason: string;
  created_at: string;
}

export interface LCO {
  schema_version: string;
  run_id: string;
  name: string | null;
  created_at: string;
  user_intent: { text: string; attachments: AttachmentRef[]; base_language?: BaseLanguageRef | null; created_at: string };
  stage_status: Record<StageId, StageStatus>;
  artifacts: StageArtifact[];
  decisions: DesignDecision[];
  open_questions: OpenQuestion[];
  glossary: GlossaryEntry[];
  digests: StageDigest[];
  gate_events: GateEvent[];
  token_ledger: TokenLedgerEntry[];
  image_descriptions?: ImageDescription[];
  forked_from?: ForkOrigin | null;
  /** D-045: context mode (evaluation runs only differ from "full"). */
  context_mode?: string;
  /** WP7: set on runs created by the evaluation (shown read-only). */
  eval_tag?: EvalTag | null;
  project_id?: string | null;
}

export interface EvalTag {
  experiment_id: string;
  case_id: string;
  condition_id: string;
  repetition: number;
  unit_id: string;
}

/** D-049: a project groups runs and their branches. */
export interface Project {
  project_id: string;
  name: string;
  description: string;
  kind: "user" | "evaluation";
  created_at: string;
  updated_at: string;
  run_count: number;
  branch_count: number;
  last_activity: string | null;
}

export interface ProjectList {
  projects: Project[];
  unassigned: { run_count: number; branch_count: number; last_activity: string | null };
}

export interface RunSummary {
  run_id: string;
  name: string | null;
  forked_from?: ForkOrigin | null;
  /** The parent in `forked_from` was deleted (D-063); the branch itself is complete. */
  parent_deleted?: boolean;
  eval_tag?: EvalTag | null;
  project_id?: string | null;
  created_at: string;
  stage_status: Record<StageId, StageStatus>;
  intent_preview: string;
  total_tokens: number;
  last_activity: string | null;
}

export interface StageRunResult {
  run_id: string;
  stage: StageId;
  status: StageStatus;
  passed: boolean;
  attempts: number;
  primary_artifact_id: string | null;
  diagnostics: Diagnostic[];
  decision_ids: string[];
  question_ids: string[];
  message: string;
}

export interface GateCondition {
  id: string;
  label: string;
  status: "ok" | "fail" | "warn" | "pending";
  required: boolean;
  reason: string;
}

export interface GateStatus {
  stage: StageId;
  status: StageStatus;
  artifact: StageArtifact | null;
  conditions: GateCondition[];
  can_approve: boolean;
  can_override: boolean;
  can_reopen: boolean;
  can_regenerate_digest: boolean;
  active_decision_ids: string[];
  stale_on_override_or_reopen: StageId[];
  superseded_on_override_or_reopen?: { decision_ids: string[]; question_ids: string[] };
  digest: StageDigest | null;
}

export interface ContextSection {
  name: string;
  tier: 0 | 1 | 9;
  content: string;
  est_tokens: number;
}

export interface AssembledContext {
  target_stage: StageId;
  sections: ContextSection[];
  total_est_tokens: number;
}

export interface ProviderInfo {
  id: string;
  label: string;
  models: string[];
  default_main: string;
  default_light: string;
  server_credentials: boolean;
  key_help_url: string | null;
}

export interface ModelCatalogue {
  client_selection: boolean;
  default: { provider: string; main_model: string; light_model: string };
  providers: ProviderInfo[];
}

// ---- stage 2 ----------------------------------------------------------------------------------

export interface AssetSpec {
  id: string;
  name: string;
  type: string;
  source_component: string;
  defenses: { name: string; enabled: boolean }[];
}
export interface LinkSpec {
  source_id: string;
  field: string;
  target_id: string;
}
export interface InstanceSpec {
  assets: AssetSpec[];
  links: LinkSpec[];
}
export interface Component {
  component_id: string;
  name: string;
  description: string;
  source_quote: string;
}
export interface GapReport {
  inventory: Component[];
  gaps: { component: string; reason: string; closest_type: string | null }[];
  mapping_notes: { asset_id: string; note: string }[];
}

// ---- stage 3 ----------------------------------------------------------------------------------

export interface StepRef {
  asset_id: string;
  attack_step: string;
}
export interface SimulationConfig {
  scenario_name: string;
  attackers: { name: string; entry_points: StepRef[] }[];
  targets: StepRef[];
  defense_states: { asset_id: string; defense: string; enabled: boolean }[];
  ttc_overrides: {
    asset_id: string | null;
    asset_type: string | null;
    attack_step: string;
    distribution: { distribution: string; parameters: number[] };
  }[];
  variants: { name: string; description: string; defense_states: { asset_id: string; defense: string; enabled: boolean }[] }[];
  monte_carlo: { iterations: number; seed: number; time_horizon: number };
  rationale_notes: { about: string; note: string }[];
}

export interface TargetMetrics {
  iterations: number;
  successes: number;
  p_success: number;
  ttc_mean?: number;
  ttc_median?: number;
  ttc_p10?: number;
  ttc_p90?: number;
  delta_p_success?: number;
  delta_ttc_mean?: number;
  top_paths: { path: string[]; frequency: number }[];
}
export interface Metrics {
  engine: string;
  horizon: number;
  variants: Record<string, Record<string, TargetMetrics>>;
  flat: Record<string, number>;
}
export interface Findings {
  [target: string]: {
    paths: { variant: string; path: string[]; frequency: number; decisions: string[] }[];
    decisions: string[];
  };
}
export interface SimulationStatus {
  state: "done" | "not_run";
  config_approved: boolean;
  sim_results: StageArtifact | null;
  metrics: StageArtifact | null;
  report: StageArtifact | null;
}
/** One replayed Monte Carlo iteration (GET /simulation/trace, D-064). Visualisation only. */
export interface TraceStep {
  step: string;
  time: number;
  via: string | null;
}
export interface TraceResult {
  engine: string;
  variant: string;
  iteration: number;
  iterations: number;
  horizon: number;
  targets: string[];
  attackers: { name: string; entry_points: string[]; steps: TraceStep[] }[];
  combined: { entry_points: string[]; steps: TraceStep[] };
}
export interface RawResults {
  engine: string;
  seed: number;
  iterations: number;
  variants: Record<string, Record<string, number | null>[]>;
}

// ---- mal-toolbox analysis (WP4b) ----------------------------------------------------------------

export interface ToolboxReport {
  passed: boolean;
  diagnostics: Diagnostic[];
  analysis: {
    entry_points: string[];
    targets: string[];
    target_findings: { target: string; reached: boolean; depth: number | null; witness: string[] }[];
    warnings: string[];
    variants: { name: string; reached_steps: number; reached_targets: string[] }[];
    reachability: { attack_steps_total: number; reached_steps: number };
  } | null;
}

/** One finding of stage 2 that is sent back to gate 1 (D-040). */
export interface ChangeItem {
  kind: "gap" | "diagnostic";
  component_id?: string | null;
  name?: string | null;
  description?: string | null;
  source_quote?: string | null;
  reason?: string | null;
  closest_type?: string | null;
  code?: string | null;
  message?: string | null;
  location?: string | null;
}

export interface SendBackPreview {
  items: ChangeItem[];
  instruction: string;
  dsl_status?: StageStatus;
  stale_stages: StageId[];
  superseded_decision_ids?: string[];
  superseded_question_ids?: string[];
}

/** Result of going back to an earlier gate, in place or in a branch run (D-040, D-041). */
export interface GoBackResult {
  run_id: string;
  source_run_id: string;
  branched: boolean;
  event: GateEvent;
  change_request_artifact_id: string | null;
}

// ---- evaluation (WP7) ------------------------------------------------------------------------------

export interface EvalCase {
  id: string;
  title: string;
  kind: "stage1_requirements" | "stage1_reference" | "lifecycle";
  description: string;
  purpose: string;
  sources: { title: string; url: string | null; files: string[]; note: string }[];
  scorers: string[];
  inputs: string[];
  references: string[];
  probes_frozen: boolean | null;
  used_by: string[];
  files?: { name: string; role: "input" | "reference" | "probes"; path: string; size_bytes: number | null; dir: boolean; note: string }[];
}

export interface EvalTemplate {
  id: string;
  title: string;
  question: string;
  generation: string;
  cases: string[];
  repetitions: number;
  scorers: string[];
  judges: string[];
  factors: Record<string, string[]>;
}

export interface EvalUnit {
  unit_id: string;
  case_id: string;
  condition_id: string;
  repetition: number;
  status: string;
  run_id: string | null;
  outcome: string | null;
  tokens: number;
  cost: number | null;
  pilot: boolean;
  step?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
}

export interface EvalLogEntry {
  at: string;
  level: "info" | "warning" | "error";
  unit_id: string | null;
  message: string;
}

/** One use case of the paper's evaluation run (D-080). */
export interface EvalSuiteStep {
  template: string;
  experiment_id: string;
  title: string;
  outcome: "pending" | "running" | "finished" | "skipped" | "stopped" | "failed";
  message: string;
}

/** The paper's evaluation in one go: every use case in protocol order (GET /v1/eval/suite, D-080). */
export interface EvalSuite {
  status: "idle" | "running" | "finished" | "stopped" | "interrupted";
  pilot: boolean;
  fake: boolean;
  project_id: string | null;
  message: string;
  current: string | null;
  started_at: string | null;
  finished_at: string | null;
  stop_requested: boolean;
  steps: EvalSuiteStep[];
}

export interface EvalExperiment {
  id: string;
  /** Project that holds the runs of this experiment (D-049). */
  project_id?: string;
  title: string;
  question: string;
  generation: string;
  status: "created" | "running" | "paused" | "interrupted" | "cancelled" | "finished";
  message: string;
  phase?: "generating" | "scoring" | null;
  heartbeat_at?: string | null;
  worker_alive?: boolean;
  last_start_pilot?: boolean;
  log?: EvalLogEntry[];
  units: Record<string, number>;
  pilot_units: Record<string, number>;
  tokens_used: number;
  judge_tokens_used: number;
  cost_used: number | null;
  budget: { tokens: number | null; currency: number | null };
  conditions: { id: string; provider: string; pipeline: string; context_mode: string }[];
  cases: string[];
  judges: string[];
  scorers: string[];
  failures?: { unit_id: string; reason: string }[];
  unit_list?: EvalUnit[];
  manifest?: { hash: string; commit: string | null; generator_models: Record<string, Record<string, string>>; judge_models: Record<string, string> };
}

export interface EvalDryRun {
  units: number;
  units_to_run: number;
  estimate_source: string;
  per_provider: Record<string, { runs: number; llm_calls: number; input_tokens: number; output_tokens: number; cost: number | null }>;
  total_tokens: number;
  total_cost: number | null;
  prices_configured: string[];
}

export interface EvalTable {
  id: string;
  title: string;
  columns: string[];
  rows: string[][];
  footer: string[];
}

export interface EvalJudges {
  agreement: Record<string, { level: string; alpha: number | null; decisions: number; uncertain: number; judges: string[] }>;
  uncertain: { unit_id: string; artefact: string; type: string; key: string; answers: Record<string, unknown> }[];
  matrix: { unit_id: string; scorer: string; judge: string; judge_family: string | null; generator_family: string | null; self: boolean; f1: number | null; semantic_errors_lenient: number | null }[];
  /** Configured judges plus any that scored (D-067). */
  judges: string[];
  /** Valid and failed records per judge; a failed judge drops out of the majority and the headline (D-067). */
  judge_status: Record<string, JudgeStatus>;
}

export interface JudgeStatus {
  valid: number;
  failed: number;
  first_error: string | null;
}

/** One document of the Documentation page (GET /v1/docs, D-065). */
export interface DocEntry {
  path: string;
  title: string;
  group: "README" | "Documentation";
}

/** One setting that can be changed in the running tool (D-074, ``GET /v1/settings``). */
export interface ServerSetting {
  key: string;
  group: string;
  label: string;
  help: string;
  kind: "bool" | "int" | "float" | "str" | "choice" | "json";
  nullable: boolean;
  choices: (string | number)[] | null;
  minimum: number | null;
  maximum: number | null;
  value: unknown;
  start_value: unknown;
  overridden: boolean;
}

export interface ServerSettings {
  fields: ServerSetting[];
  updated_at: string | null;
  updated_by: string | null;
  environment_only: { key: string; env: string; reason: string }[];
}
