"""Data model of the evaluation (FR-7 - FR-18, FR-27).

* :class:`ExperimentSpec` - the YAML definition of an experiment (``eval/experiments/<id>.yaml``),
* :class:`Condition` - one combination of factor levels, expanded from the spec,
* :class:`Unit` - one case x condition x repetition, with its status and the run it produced,
* :class:`Manifest` - everything needed to reproduce an experiment (FR-16),
* :class:`ExperimentDoc` - the stored JSON document of an experiment (manifest, units, status),
* :class:`ScoreRecord` - one scorer applied to one artefact with one judge (or none).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ProviderName = Literal["gemini", "anthropic", "openai", "fake"]
#: What the units of an experiment do (FR-13):
#: ``stage1`` - generate a language (copilot or historical baseline, per condition),
#: ``lifecycle`` - all stages (stage 1 optionally fixed per case), ``none`` - score stored ER 2025
#: outputs (A-CAL), ``derived`` - analyse the runs of other experiments, ``replay`` - replay recorded runs
#: offline (no template since D-079, kept for stored experiments).
Generation = Literal["stage1", "lifecycle", "none", "derived", "replay"]
UnitStatus = Literal[
    "pending", "running", "done", "failed_validation", "error", "not_run_budget", "cancelled"
]
#: ``baseline_rolefix``: the historical baseline with the association line of the ER 2025 notebook, i.e. the
#: role names on the side the legacy prompt describes (A-ROLE, D-079); nothing else changes.
Pipeline = Literal["copilot", "baseline", "baseline_rolefix"]
Retrieval = Literal["default", "on", "off"]
Mode = Literal["full", "artifact_only", "no_decisions"]
Tier = Literal["main", "cheap"]
#: ``interrupted``: the worker that ran the experiment is gone (server restart, instance shutdown);
#: finished units are kept and Start resumes the rest (D-048).
ExperimentStatus = Literal["created", "running", "paused", "interrupted", "cancelled", "finished"]
LogLevel = Literal["info", "warning", "error"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Budget(_Model):
    """Per-experiment cap (FR-14): tokens and/or currency (needs ``MALC_EVAL_PRICES``)."""

    tokens: int | None = None
    currency: float | None = None


class Factors(_Model):
    """Factor levels; the conditions are their cartesian product (in this field order)."""

    provider: list[str] = Field(default_factory=lambda: ["main"])  # "main" = MALC_LLM_PROVIDER
    #: the provider's main or cheap model as generator (D-068: Q3 needs first-attempt failures)
    model: list[Tier] = Field(default_factory=lambda: list[Tier](["main"]))
    pipeline: list[Pipeline] = Field(default_factory=lambda: list[Pipeline](["copilot"]))
    #: "default" | "0" | "<n>-patch" | "<n>-full"
    repair: list[str] = Field(default_factory=lambda: ["default"])
    retrieval: list[Retrieval] = Field(default_factory=lambda: list[Retrieval](["default"]))
    context_mode: list[Mode] = Field(default_factory=lambda: list[Mode](["full"]))


class PilotSpec(_Model):
    """Pilot selection (FR-15): cases and condition IDs, one repetition each (B-ADH: L1-L3 x {full,
    artifact_only}, D-079). Empty lists mean the defaults (first case, every condition)."""

    cases: list[str] = Field(default_factory=list)
    conditions: list[str] = Field(default_factory=list)


class ExperimentSpec(_Model):
    """Content of ``eval/experiments/<id>.yaml`` (FR-13)."""

    id: str
    title: str
    question: str = ""
    generation: Generation
    cases: list[str] = Field(default_factory=list)
    factors: Factors = Field(default_factory=Factors)
    repetitions: int = Field(default=5, ge=1)
    scorers: list[str] = Field(default_factory=list)
    judges: list[str] = Field(default_factory=list)
    #: one unit at a time across all providers: the time per method is a result (Q1, ER 2025 Table 1; D-069)
    sequential: bool = False
    #: provider -> pinned main model of the generator for this experiment (A-SEM: a fixed Gemini version,
    #: D-079); providers not listed use the configured model
    models: dict[str, str] = Field(default_factory=dict)
    #: hypotheses written down before the first run (B-ADH, D-079); part of the manifest hash
    hypotheses: list[str] = Field(default_factory=list)
    #: what the pilot runs (default: the first case, every condition, one repetition)
    pilot: PilotSpec | None = None
    #: lifecycle: ``reference`` = stage 1 is the reviewed reference language with the case's fixed reference
    #: decisions, opened once per case and shared by all units (B-ADH, B-OVR, D-079); ``dsl`` = stage 1 is
    #: generated once per case (old Q6, kept for stored experiments)
    fixed_stage: Literal["dsl", "reference"] | None = None
    #: ``fixed_stage: reference`` only: ``stripped`` = the reference language without its own documentation
    #: (every ``user info`` emptied), so the language no longer carries its rationale (B-DOC, D-085)
    reference_documentation: Literal["as_is", "stripped"] = "as_is"
    #: lifecycle: ``override_reference_decision`` = override the case's designated stage-1 reference
    #: decision at gate 1, record the counter-convention and regenerate stages 2-3 (B-OVR, D-079);
    #: ``override_probe_decision`` = old Q7 (a stage-2 decision), kept for stored experiments
    perturbation: Literal["override_probe_decision", "override_reference_decision"] | None = None
    #: none (A-CAL): reference artefacts of each case that are scored
    artefacts: dict[str, list[str]] = Field(default_factory=dict)
    #: derived (Q8): experiments whose runs are analysed
    source_experiments: list[str] = Field(default_factory=list)
    #: replay (Q10): seeds per reference model
    seeds: int = 20
    budget: Budget = Field(default_factory=Budget)


class Condition(_Model):
    """One combination of factor levels with the settings it overrides (FR-7 - FR-11)."""

    id: str
    provider: str
    model: str | None = None  # main model ID (resolved from Settings when the experiment is created)
    pipeline: Pipeline = "copilot"
    repair_budget: int | None = None  # None = server default (MALC_MAX_RETRIES)
    repair_strategy: Literal["patch", "full"] | None = None
    retrieval: Literal["default", "on", "off"] = "default"
    context_mode: Literal["full", "artifact_only", "no_decisions"] = "full"


class Unit(_Model):
    unit_id: str  # "<case>|<condition>|<repetition>" or "<case>|<artefact>" for generation none
    case_id: str
    condition_id: str
    repetition: int = 1
    artefact: str | None = None  # generation none: reference artefact scored (e.g. "mal_llm")
    source_run_id: str | None = None  # derived / replay: run that is analysed or replayed
    status: UnitStatus = "pending"
    run_id: str | None = None
    outcome: str | None = None  # passed | failed_validation (FR-12) | reason of an error
    manifest_hash: str | None = None
    recording_uri: str | None = None  # blob of the recorded model answers (FR-18)
    recording_sha256: str | None = None
    tokens: int = 0
    cost: float | None = None
    pilot: bool = False
    step: str | None = None  # what the unit is doing right now (progress view)
    started_at: datetime | None = None
    finished_at: datetime | None = None


class Manifest(_Model):
    """Reproduction record of an experiment (FR-16)."""

    experiment_id: str
    spec: ExperimentSpec
    conditions: list[Condition]
    commit: str | None
    generator_models: dict[str, dict[str, str]]  # provider -> {main, cheap}
    judge_models: dict[str, str]  # judge id -> model
    #: generator / judge / judge:<id>; "provider default" where no temperature is sent (D-067)
    temperatures: dict[str, float | str | None]
    retrieval_index: str | None
    repair: dict[str, Any]
    caps: dict[str, Any]
    prompt_hashes: dict[str, str]
    #: "on: <index>" or "off: <reason>" - retrieval as available to the conditions with retrieval on (D-067)
    retrieval: str | None = None
    hash: str  # sha256 over everything above except the commit (idempotency key, FR-17)
    started_at: datetime | None = None
    finished_at: datetime | None = None


class LogEntry(_Model):
    """One line of the activity log of an experiment (progress view, D-048)."""

    at: datetime
    level: LogLevel = "info"
    unit_id: str | None = None
    message: str


class ExperimentDoc(_Model):
    """Stored document ``eval_experiments/<id>.json`` (FR-27)."""

    id: str
    status: ExperimentStatus = "created"
    #: Project that holds the runs of the experiment, chosen at creation (D-053); ``None`` for experiments
    #: created before D-053, whose runs go to their own project ``eval-<id>`` (D-049).
    project_id: str | None = None
    manifest: Manifest
    units: list[Unit] = Field(default_factory=list)
    failures: list[dict[str, str]] = Field(default_factory=list)
    tokens_used: int = 0
    judge_tokens_used: int = 0
    cost_used: float | None = None
    message: str = ""
    phase: str | None = None  # generating | scoring | None
    worker: str | None = None  # process that runs the experiment (liveness check, D-048)
    heartbeat_at: datetime | None = None
    last_start_pilot: bool = False  # what Start resumes after an interruption
    log: list[LogEntry] = Field(default_factory=list)

    def unit(self, unit_id: str) -> Unit:
        return next(u for u in self.units if u.unit_id == unit_id)


class JudgeUsage(_Model):
    """Token usage of one judge call (judge calls belong to no run; their ledger is the record)."""

    purpose: str  # eval_judge_<scorer>
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: int
    cached: bool = False  # answer taken from the stored raw answers (no new call)


class Decision(_Model):
    """One judge decision used for agreement (FR-24)."""

    type: str  # requirement_present | aspect_matched | content_level | style_level
    key: str  # unit of the decision, e.g. "REQ-15" or "line:12"
    value: str | int | bool | None


class ScoreRecord(_Model):
    """One scorer x artefact x judge (FR-27). No timestamps: same input -> identical record (NFR-2)."""

    record_id: str
    experiment_id: str
    unit_id: str
    case_id: str
    condition_id: str
    repetition: int
    artefact: str
    run_id: str | None = None  # run that produced the scored language (None: stored reference artefact)
    scorer: str
    judge: str | None = None  # None: no judge; "majority": cross-judge record
    judge_family: str | None = None
    generator_family: str | None = None
    values: dict[str, float | int | str | bool | None] = Field(default_factory=dict)
    decisions: list[Decision] = Field(default_factory=list)
    raw_answers: list[dict[str, str]] = Field(default_factory=list)  # {call, uri, sha256}
    usage: list[JudgeUsage] = Field(default_factory=list)
    error: str | None = None
