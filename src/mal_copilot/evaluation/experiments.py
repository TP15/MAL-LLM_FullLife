"""Experiment engine (FR-13 - FR-18).

An experiment is a batch of ordinary runs (units) plus scoring jobs. The engine

* loads experiment definitions (``eval/experiments/<id>.yaml``) and expands their conditions,
* writes the manifest (FR-16) whose hash makes units idempotent (FR-17),
* runs units in a queue with a concurrency limit per generator provider, approving gates
  automatically when - and only when - the independent validator passed (``eval-auto``, FR-12),
* records every model answer of a unit (FR-18) and enforces the budget cap (FR-14),
* offers a dry run with estimated calls, tokens and cost (FR-14) and a pilot (FR-15).

Normal runs are never touched: units create their own runs, tagged with :class:`EvalTag`.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import yaml
from pydantic import SecretStr

from mal_copilot.config import Settings
from mal_copilot.errors import MalCopilotError
from mal_copilot.evaluation import baseline
from mal_copilot.evaluation.cases import Case, CaseRegistry
from mal_copilot.evaluation.clients import CapturingLLMClient, EvalLedgerLLMClient
from mal_copilot.evaluation.conditions import (
    expand_conditions,
    generator_models,
    redact,
    resolve_provider,
    settings_for_condition,
)
from mal_copilot.evaluation.models import (
    Budget,
    Condition,
    ExperimentDoc,
    ExperimentSpec,
    LogEntry,
    Manifest,
    Unit,
)
from mal_copilot.evaluation.provenance import (  # noqa: F401 - re-exported for callers and tests
    WORKER_ID,
    _dead_on_this_host,
    git_commit,
    ledger_cost,
    price,
    prompt_hashes,
    sha256_text,
)
from mal_copilot.evaluation.store import EvalStore
from mal_copilot.lco.branch import branch_run
from mal_copilot.lco.models import DecisionDraft, EvalTag, LifecycleContext, StageId, utcnow
from mal_copilot.lco.origin import EVAL_ACTOR, gate_origin
from mal_copilot.llm.base import LLMClient
from mal_copilot.llm.factory import build_provider
from mal_copilot.llm.providers import preload_sdks
from mal_copilot.pipeline import Copilots
from mal_copilot.projects import ProjectStore, evaluation_project_id
from mal_copilot.stages.stage1_dsl import rag
from mal_copilot.stages.stage1_dsl.service import Stage1Service
from mal_copilot.stages.stage2_instance.service import Stage2Service
from mal_copilot.stages.stage3_sim.service import Stage3Service
from mal_copilot.storage.base import BlobStore
from mal_copilot.storage.repository import LCORepository

log = logging.getLogger(__name__)

ACTOR = EVAL_ACTOR
APPROVAL_COMMENT = "approved automatically: the independent validator passed (evaluation run, FR-12)"
INTERRUPTED_MESSAGE = (
    "interrupted: the worker stopped (server restart or instance shutdown). Finished units are kept; "
    "press Start to resume the remaining ones."
)

#: Prior estimates per unit, used by the dry run only until a pilot exists (then the pilot's ledger


def _explicit(temperature: float | None) -> float | str:
    """A temperature for the manifest: the value sent, or "provider default" when none is sent (D-067)."""
    return "provider default" if temperature is None else temperature


#: is used). LLM calls and tokens per unit; rough by design - the dry run states which source it used.
PRIOR_UNIT_ESTIMATE: dict[str, dict[str, int]] = {
    "copilot": {"calls": 4, "input_tokens": 12_000, "output_tokens": 9_000},
    "baseline": {"calls": 1, "input_tokens": 3_000, "output_tokens": 6_000},
    "lifecycle": {"calls": 14, "input_tokens": 90_000, "output_tokens": 40_000},
}
#: Prior judge-call estimates per scored artefact (ExPerT: 3 calls + 2 per matched pair, FR-14).
PRIOR_JUDGE_TOKENS = {"input_tokens": 4_000, "output_tokens": 1_500}


class ExperimentError(MalCopilotError):
    def __init__(self, message: str, code: str = "EXPERIMENT_ERROR") -> None:
        super().__init__(message, code)


class BudgetExceeded(ExperimentError):
    pass


class ExperimentNotFound(ExperimentError):
    """Unknown experiment, template or case (HTTP 404)."""


class ExperimentConflict(ExperimentError):
    """The experiment exists or is running (HTTP 409)."""


@dataclass
class UnitContext:
    unit: Unit
    case: Case
    condition: Condition
    settings: Settings


ClientFactory = Callable[[Settings], LLMClient]


class ExperimentEngine:
    def __init__(
        self,
        settings: Settings,
        repo: LCORepository,
        blobs: BlobStore,
        store: EvalStore,
        cases: CaseRegistry | None = None,
        client_factory: ClientFactory = build_provider,
    ) -> None:
        self.settings = settings
        self.repo = repo
        self.blobs = blobs
        self.store = store
        self.projects = ProjectStore(store.kv)  # D-049: one project per experiment
        self.eval_dir = settings.evaluation_dir()
        self.cases = cases or CaseRegistry(self.eval_dir / "cases")
        self.client_factory = client_factory
        self._fixed_lock = threading.Lock()
        self._workers: dict[str, threading.Thread] = {}
        self._active: set[str] = set()  # experiments whose run() is executing in this process
        self._active_lock = threading.Lock()

    # ---- definitions ---------------------------------------------------------------------------

    def templates(self) -> list[ExperimentSpec]:
        folder = self.eval_dir / "experiments"
        return [self.template(p.stem) for p in sorted(folder.glob("*.yaml"))]

    def template(self, template_id: str) -> ExperimentSpec:
        path = self.eval_dir / "experiments" / f"{template_id}.yaml"
        if not path.exists():
            raise ExperimentNotFound(f"unknown experiment template {template_id!r}", "UNKNOWN_TEMPLATE")
        return ExperimentSpec.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))

    def manifest(self, spec: ExperimentSpec, experiment_id: str) -> Manifest:
        conditions = expand_conditions(spec, self.settings)
        providers = sorted({c.provider for c in conditions})
        judge_models = {j: self.judge_model(j) for j in spec.judges}
        spec_body = spec.model_dump(mode="json")
        if spec.reference_documentation == "as_is":  # D-085: hashes of earlier experiments stay the same
            del spec_body["reference_documentation"]
        body: dict[str, Any] = {
            "experiment_id": experiment_id,
            "spec": spec_body,
            "conditions": [c.model_dump(mode="json") for c in conditions],
            "generator_models": {p: generator_models(p, self.settings) for p in providers},
            "judge_models": judge_models,
            "temperatures": {
                "generator": _explicit(self.settings.temperature),
                "judge": _explicit(self.settings.eval_judge_temperature),
            }
            | {f"judge:{j}": _explicit(self.judge_temperature(j)) for j in spec.judges},
            "retrieval_index": self.settings.rag_index_path,
            "retrieval": rag.status(self.settings.rag_index_path),
            "repair": {
                "max_retries": self.settings.max_retries,
                "retry_strategy": self.settings.retry_strategy,
            },
            "caps": self.settings.caps.model_dump()
            | {
                "llm_max_output_tokens": self.settings.llm_max_output_tokens,
                "llm_max_output_tokens_language": self.settings.llm_max_output_tokens_language,
                "sim_max_iterations": self.settings.sim_max_iterations,
            },
            "prompt_hashes": prompt_hashes(self.eval_dir),
        }
        digest = sha256_text(json.dumps(body, sort_keys=True))
        return Manifest.model_validate(body | {"commit": git_commit(), "hash": digest})

    def judge_model(self, judge: str) -> str:
        from mal_copilot.evaluation.judges import judge_model

        return judge_model(self.settings, judge)

    def judge_temperature(self, judge: str) -> float | None:
        from mal_copilot.evaluation.judges import judge_temperature

        return judge_temperature(self.settings, judge)

    # ---- lifecycle of an experiment --------------------------------------------------------------

    def create(
        self,
        template_id: str,
        overrides: dict[str, Any] | None = None,
        experiment_id: str | None = None,
        project_id: str | None = None,
    ) -> ExperimentDoc:
        """``project_id``: existing project for the runs (D-053); none = own project ``eval-<id>``."""
        if project_id:
            self.projects.get(project_id)  # unknown project fails early (ProjectNotFound)
        data = self.template(template_id).model_dump(mode="json")
        for key, value in (overrides or {}).items():
            data[key] = (
                data[key] | value if isinstance(value, dict) and isinstance(data.get(key), dict) else value
            )
        exp_id = experiment_id or data["id"]
        data["id"] = exp_id
        spec = ExperimentSpec.model_validate(data)
        for case_id in spec.cases:
            if case_id not in self.cases.ids():  # unknown cases fail early
                raise ExperimentNotFound(f"unknown case {case_id!r}", "UNKNOWN_CASE")
        if self.store.get(exp_id) is not None:
            raise ExperimentConflict(f"experiment {exp_id} exists", "EXPERIMENT_EXISTS")
        manifest = self.manifest(spec, exp_id)
        retrieval = manifest.retrieval or ""
        if any(c.retrieval == "on" for c in manifest.conditions) and not retrieval.startswith("on"):
            # a condition "retrieval on" would silently run without retrieval (Q4 would compare off with off)
            raise ExperimentError(
                f"a condition needs retrieval, but retrieval is {retrieval}. Build the image with "
                "--build-arg WITH_RAG=true (deploy: WITH_RAG=true deploy/deploy.sh) (D-067).",
                "RETRIEVAL_UNAVAILABLE",
            )
        doc = ExperimentDoc(
            id=exp_id,
            project_id=project_id or None,
            manifest=manifest,
            units=self.plan_units(spec, manifest.conditions),
        )
        if manifest.commit is None:
            self._append_log(
                doc,
                "warning",
                "commit unknown: results cannot be cited (FR-16). Set MALC_GIT_COMMIT or build the image "
                "with --build-arg GIT_COMMIT=$(git rev-parse HEAD) (deploy/deploy.sh does).",
                None,
            )
        self.store.put(doc)
        self.project_of(exp_id)
        return doc

    def project_of(self, experiment_id: str) -> str:
        """Project of the runs of an experiment: the chosen one (D-053), else ``eval-<id>`` (D-049)."""
        doc = self.get(experiment_id)
        if doc.project_id:
            return self.projects.get(doc.project_id).project_id  # deleted meanwhile: ProjectNotFound
        spec = doc.manifest.spec
        project = self.projects.ensure(
            evaluation_project_id(experiment_id),
            f"Evaluation {experiment_id}: {spec.title}"[:120],
            f"Runs of evaluation experiment {experiment_id}. {spec.question}",
            "evaluation",
        )
        return project.project_id

    def get(self, experiment_id: str) -> ExperimentDoc:
        doc = self.store.get(experiment_id)
        if doc is None:
            raise ExperimentNotFound(f"unknown experiment {experiment_id!r}", "UNKNOWN_EXPERIMENT")
        if doc.status == "running" and self._worker_gone(doc):
            doc = self._mark_interrupted(experiment_id)
        return doc

    # ---- liveness and activity log (D-048) ---------------------------------------------------------

    def is_active(self, experiment_id: str) -> bool:
        with self._active_lock:
            return experiment_id in self._active

    def _worker_gone(self, doc: ExperimentDoc) -> bool:
        """A running experiment whose worker cannot be running any more (no endless "running")."""
        if self.is_active(doc.id):
            return False
        if doc.worker == WORKER_ID or doc.worker is None:
            return True  # this process owns it but no run() is executing: the thread died
        if doc.heartbeat_at is None or _dead_on_this_host(doc.worker):
            return True
        age = utcnow() - doc.heartbeat_at
        return age > timedelta(seconds=self.settings.eval_stale_after_s)

    def _mark_interrupted(self, experiment_id: str) -> ExperimentDoc:
        def change(d: ExperimentDoc) -> None:
            if d.status != "running":
                return
            d.status = "interrupted"
            d.message = INTERRUPTED_MESSAGE
            d.phase = None
            for u in d.units:
                if u.status == "running":
                    u.status, u.step, u.started_at = "pending", None, None
            self._append_log(d, "warning", INTERRUPTED_MESSAGE, None)

        log.warning("experiment %s: worker gone, marked interrupted", experiment_id)
        return self.store.update(experiment_id, change)

    def _append_log(self, doc: ExperimentDoc, level: str, message: str, unit_id: str | None) -> None:
        doc.log.append(LogEntry(at=utcnow(), level=level, unit_id=unit_id, message=message[:500]))
        if len(doc.log) > self.settings.eval_log_max:
            del doc.log[: len(doc.log) - self.settings.eval_log_max]

    def progress(
        self,
        experiment_id: str,
        message: str,
        unit_id: str | None = None,
        level: str = "info",
        step: bool = False,
        keys: dict[str, SecretStr] | None = None,
    ) -> None:
        """Heartbeat plus one activity-log line; ``step`` also sets the unit's current step."""
        message = redact(message, keys)

        def change(d: ExperimentDoc) -> None:
            d.heartbeat_at = utcnow()
            self._append_log(d, level, message, unit_id)
            unit = next((u for u in d.units if u.unit_id == unit_id), None) if step else None
            if unit is not None:
                unit.step = message

        try:
            self.store.update(experiment_id, change)
        except Exception:  # progress is best effort; the run itself must continue
            log.exception("progress update of %s failed", experiment_id)

    def plan_units(self, spec: ExperimentSpec, conditions: list[Condition]) -> list[Unit]:
        units: list[Unit] = []
        if spec.generation in ("stage1", "lifecycle"):
            for case_id in spec.cases:
                for cond in conditions:
                    for rep in range(1, spec.repetitions + 1):
                        units.append(
                            Unit(
                                unit_id=f"{case_id}|{cond.id}|{rep}",
                                case_id=case_id,
                                condition_id=cond.id,
                                repetition=rep,
                            )
                        )
        elif spec.generation == "none":
            for case_id in spec.cases:
                for artefact in spec.artefacts.get(case_id, []):
                    units.append(
                        Unit(
                            unit_id=f"{case_id}|er2025:{artefact}",
                            case_id=case_id,
                            condition_id="er2025",
                            artefact=artefact,
                        )
                    )
        # derived / replay units depend on other experiments and are planned when the run starts
        return units

    def _plan_dynamic(self, doc: ExperimentDoc) -> None:
        spec = doc.manifest.spec
        known = {u.unit_id for u in doc.units}
        new: list[Unit] = []
        if spec.generation == "derived":
            for source in spec.source_experiments:
                other = self.store.get(source)
                for u in other.units if other else []:
                    if u.run_id and not u.pilot and f"{source}|{u.unit_id}" not in known:
                        new.append(
                            Unit(
                                unit_id=f"{source}|{u.unit_id}",
                                case_id=u.case_id,
                                condition_id=f"{source}:{u.condition_id}",
                                repetition=u.repetition,
                                source_run_id=u.run_id,
                            )
                        )
        elif spec.generation == "replay":
            from mal_copilot.evaluation.replay import has_reference_model

            for case in self.cases.all():
                if has_reference_model(case) and f"seeds|{case.id}" not in known:
                    new.append(Unit(unit_id=f"seeds|{case.id}", case_id=case.id, condition_id="seeds"))
            for other in self.store.list():
                if other.id == doc.id or other.manifest.spec.generation not in ("stage1", "lifecycle"):
                    continue
                for u in other.units:
                    if u.recording_uri and u.run_id and f"{other.id}|{u.unit_id}" not in known:
                        new.append(
                            Unit(
                                unit_id=f"{other.id}|{u.unit_id}",
                                case_id=u.case_id,
                                condition_id=f"{other.id}:{u.condition_id}",
                                repetition=u.repetition,
                                source_run_id=u.run_id,
                            )
                        )
        if new:
            self.store.update(doc.id, lambda d: d.units.extend(new))

    def set_status(self, experiment_id: str, status: str, message: str = "") -> ExperimentDoc:
        def change(doc: ExperimentDoc) -> None:
            doc.status = status  # type: ignore[assignment]
            doc.message = message

        return self.store.update(experiment_id, change)

    def pause(self, experiment_id: str) -> ExperimentDoc:
        def change(doc: ExperimentDoc) -> None:
            doc.status, doc.message = "paused", "paused by the user (the unit in progress finishes first)"
            self._append_log(doc, "warning", doc.message, None)

        return self.store.update(experiment_id, change)

    def cancel(self, experiment_id: str) -> ExperimentDoc:
        def change(doc: ExperimentDoc) -> None:
            doc.status = "cancelled"
            doc.message = "cancelled by the user"
            doc.phase = None
            self._append_log(doc, "warning", doc.message, None)
            for u in doc.units:
                if u.status in ("pending", "running"):
                    u.status, u.step = "cancelled", None

        return self.store.update(experiment_id, change)

    # ---- deletion (D-077) ---------------------------------------------------------------------------

    def dependents(self, experiment_id: str, run_ids: set[str]) -> list[str]:
        """Other experiments that analyse or replay runs of this one (derived analyses, replays)."""
        users = []
        for other in self.store.list():
            if other.id == experiment_id:
                continue
            if experiment_id in other.manifest.spec.source_experiments or any(
                u.source_run_id in run_ids for u in other.units if u.source_run_id
            ):
                users.append(other.id)
        return sorted(users)

    def delete(self, experiment_id: str) -> dict[str, Any]:
        """Delete an experiment with its runs, recordings, judge answers and score records (D-077).

        Refused while the experiment runs and while another experiment analyses its runs. The cache of
        judge answers is shared by content hash and stays. Runs are deleted first and the experiment
        document last, so a deletion that stops half-way can simply be repeated.
        """
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", experiment_id) or ".." in experiment_id:
            raise ExperimentError(f"experiment id {experiment_id!r} cannot be deleted here", "UNSAFE_ID")
        with self.store.lock:
            doc = self.get(experiment_id)
            if doc.status == "running" or self.is_active(experiment_id):
                raise ExperimentConflict(
                    f"experiment {experiment_id} is running; pause or cancel it first",
                    "EXPERIMENT_STILL_RUNNING",
                )
            run_ids = {
                r.run_id
                for r in self.repo.list_runs(limit=None)
                if r.eval_tag is not None and r.eval_tag.experiment_id == experiment_id
            }
            users = self.dependents(experiment_id, run_ids)
            if users:
                raise ExperimentConflict(
                    f"experiments {', '.join(users)} analyse runs of {experiment_id}; delete them first",
                    "EXPERIMENT_IN_USE",
                )
            for run_id in sorted(run_ids):
                self.repo.delete_run(run_id, self.blobs, experiment_id=experiment_id)
            self.blobs.delete_run(f"eval-{experiment_id}")  # recordings, raw judge answers, records
            self.store.delete(experiment_id)
            project = None
            if doc.project_id is None:  # own project eval-<id> (D-049): removed once it is empty
                own = evaluation_project_id(experiment_id)
                if self.projects.exists(own) and not self.repo.list_runs(limit=1, project_id=own):
                    self.projects.delete(own)
                    project = own
        log.info("experiment %s deleted with %d runs", experiment_id, len(run_ids))
        return {"experiment_id": experiment_id, "deleted_runs": len(run_ids), "deleted_project": project}

    # ---- dry run (FR-14) -------------------------------------------------------------------------

    def dry_run(self, experiment_id: str, pilot: bool = False) -> dict[str, Any]:
        from mal_copilot.evaluation.scoring import judge_calls_estimate

        doc = self.get(experiment_id)
        spec = doc.manifest.spec
        conditions = {c.id: c for c in doc.manifest.conditions}
        units = self._selected(doc, pilot)
        pilot_units = [u for u in doc.units if u.pilot and u.run_id]
        per_provider: dict[str, dict[str, Any]] = {}
        source = "pilot ledger" if pilot_units else "prior estimate (no pilot yet)"

        def bucket(provider: str) -> dict[str, Any]:
            return per_provider.setdefault(
                provider, {"runs": 0, "llm_calls": 0, "input_tokens": 0, "output_tokens": 0, "cost": 0.0}
            )

        def add_cost(entry: dict[str, Any], model: str, inp: int, out: int) -> None:
            cost = price(self.settings, model, inp, out)
            entry["cost"] = None if cost is None or entry["cost"] is None else entry["cost"] + cost

        pilot_profile = self._pilot_profile(pilot_units)
        for u in units:
            if spec.generation not in ("stage1", "lifecycle"):
                continue
            cond = conditions[u.condition_id]
            kind = "lifecycle" if spec.generation == "lifecycle" else cond.pipeline.removesuffix("_rolefix")
            profile = pilot_profile.get((u.case_id, cond.id)) or PRIOR_UNIT_ESTIMATE[kind]
            entry = bucket(cond.provider)
            entry["runs"] += 1
            entry["llm_calls"] += profile["calls"]
            entry["input_tokens"] += profile["input_tokens"]
            entry["output_tokens"] += profile["output_tokens"]
            add_cost(entry, cond.model or "", profile["input_tokens"], profile["output_tokens"])
        judge_calls = judge_calls_estimate(self, doc, units)
        for judge, calls in judge_calls.items():
            entry = bucket(f"judge:{judge}")
            entry["llm_calls"] += calls
            entry["input_tokens"] += calls * PRIOR_JUDGE_TOKENS["input_tokens"]
            entry["output_tokens"] += calls * PRIOR_JUDGE_TOKENS["output_tokens"]
            add_cost(
                entry,
                self.judge_model(judge),
                calls * PRIOR_JUDGE_TOKENS["input_tokens"],
                calls * PRIOR_JUDGE_TOKENS["output_tokens"],
            )
        total_cost: float | None = 0.0
        for entry in per_provider.values():
            total_cost = None if total_cost is None or entry["cost"] is None else total_cost + entry["cost"]
        return {
            "experiment_id": experiment_id,
            "pilot": pilot,
            "units": len(units),
            "units_to_run": sum(1 for u in units if not self._done(u, doc.manifest.hash)),
            "estimate_source": source,
            "per_provider": per_provider,
            "total_tokens": sum(e["input_tokens"] + e["output_tokens"] for e in per_provider.values()),
            "total_cost": total_cost,
            "prices_configured": sorted(self.settings.eval_prices),
            "budget": spec.budget.model_dump(),
        }

    def _pilot_profile(self, pilot_units: list[Unit]) -> dict[tuple[str, str], dict[str, int]]:
        profile: dict[tuple[str, str], dict[str, int]] = {}
        for u in pilot_units:
            ledger = self.repo.get_run(u.run_id).token_ledger if u.run_id else []
            profile[(u.case_id, u.condition_id)] = {
                "calls": len(ledger),
                "input_tokens": sum(e.input_tokens for e in ledger),
                "output_tokens": sum(e.output_tokens for e in ledger),
            }
        return profile

    # ---- running ----------------------------------------------------------------------------------

    @staticmethod
    def _done(unit: Unit, manifest_hash: str) -> bool:
        return unit.status in ("done", "failed_validation") and unit.manifest_hash == manifest_hash

    def _selected(self, doc: ExperimentDoc, pilot: bool) -> list[Unit]:
        if not pilot:
            return [u for u in doc.units if not u.pilot]
        existing = [u for u in doc.units if u.pilot and not u.unit_id.startswith("fixed:")]
        if existing:
            return existing
        spec = doc.manifest.spec
        if spec.generation not in ("stage1", "lifecycle") or not spec.cases:
            return [u for u in doc.units if not u.pilot][:1]
        chosen = spec.pilot
        cases = [c for c in spec.cases if chosen and c in chosen.cases] or spec.cases[:1]
        conditions = [
            c for c in doc.manifest.conditions if chosen and c.id in chosen.conditions
        ] or doc.manifest.conditions
        return [
            Unit(
                unit_id=f"pilot|{case_id}|{c.id}|1",
                case_id=case_id,
                condition_id=c.id,
                repetition=1,
                pilot=True,
            )
            for case_id in cases
            for c in conditions
        ]

    def start(
        self,
        experiment_id: str,
        pilot: bool = False,
        budget: Budget | None = None,
        keys: dict[str, SecretStr] | None = None,
        score: bool = True,
        background: bool = False,
    ) -> ExperimentDoc:
        """Run the units (and then the scorers). ``background`` starts a worker thread (API)."""
        doc = self.get(experiment_id)
        if (
            doc.status == "running"
            and experiment_id in self._workers
            and self._workers[experiment_id].is_alive()
        ):
            raise ExperimentConflict(f"experiment {experiment_id} is already running", "EXPERIMENT_RUNNING")
        if background:
            worker = threading.Thread(
                target=self._run_safely, args=(experiment_id, pilot, budget, keys, score), daemon=True
            )
            self._workers[experiment_id] = worker
            with self._active_lock:  # before the status flips, so the liveness check never races
                self._active.add(experiment_id)

            def claim(d: ExperimentDoc) -> None:
                d.status, d.message = "running", "started"
                d.worker, d.heartbeat_at = WORKER_ID, utcnow()
                d.last_start_pilot = pilot
                self._append_log(d, "info", "pilot started" if pilot else "experiment started", None)

            self.store.update(experiment_id, claim)
            worker.start()
            return self.get(experiment_id)
        return self.run(experiment_id, pilot, budget, keys, score)

    def _run_safely(self, *args: Any) -> None:
        try:
            self.run(*args)
        except Exception as exc:  # the API shows the message; keys never appear in it
            log.exception("experiment failed")
            message = redact(f"stopped: {type(exc).__name__}: {str(exc)[:500]}", args[3])

            def stop(d: ExperimentDoc) -> None:
                d.status, d.message, d.phase = "paused", message, None
                self._append_log(d, "error", message, None)

            self.store.update(args[0], stop)
        finally:
            with self._active_lock:
                self._active.discard(args[0])

    def run(
        self,
        experiment_id: str,
        pilot: bool = False,
        budget: Budget | None = None,
        keys: dict[str, SecretStr] | None = None,
        score: bool = True,
    ) -> ExperimentDoc:
        preload_sdks()  # units may run in parallel threads (D-084)
        with self._active_lock:
            self._active.add(experiment_id)
        try:
            return self._run(experiment_id, pilot, budget, keys, score)
        finally:
            with self._active_lock:
                self._active.discard(experiment_id)

    def _run(
        self,
        experiment_id: str,
        pilot: bool,
        budget: Budget | None,
        keys: dict[str, SecretStr] | None,
        score: bool,
    ) -> ExperimentDoc:
        doc = self.get(experiment_id)
        spec = doc.manifest.spec
        if budget is not None:
            spec = spec.model_copy(update={"budget": budget})
        if spec.budget.currency is not None and not self.settings.eval_prices:
            raise ExperimentError("a currency budget needs prices (MALC_EVAL_PRICES)", "NO_PRICES")
        manifest = self.manifest(spec, experiment_id)
        manifest.started_at = doc.manifest.started_at or utcnow()

        def begin(d: ExperimentDoc) -> None:
            d.manifest = manifest
            d.status = "running"
            d.message = "pilot: generating" if pilot else "generating"
            d.phase = "generating"
            d.worker, d.heartbeat_at = WORKER_ID, utcnow()
            d.last_start_pilot = pilot

        doc = self.store.update(experiment_id, begin)
        self._plan_dynamic(doc)
        doc = self.get(experiment_id)
        selected = self._selected(doc, pilot)
        if pilot:
            missing = [u for u in selected if u.unit_id not in {x.unit_id for x in doc.units}]
            if missing:
                self.store.update(experiment_id, lambda d: d.units.extend(missing))
        todo = [u for u in selected if not self._done(u, manifest.hash)]
        skipped = len(selected) - len(todo)
        self.progress(
            experiment_id,
            f"{len(todo)} unit(s) to run"
            + (f", {skipped} already done with this manifest" if skipped else ""),
        )
        conditions = {c.id: c for c in manifest.conditions}
        semaphores: dict[str, threading.Semaphore] = {}
        for c in manifest.conditions:
            semaphores.setdefault(
                c.provider, threading.Semaphore(self.settings.eval_concurrency.get(c.provider, 1))
            )
        workers = max(1, sum(self.settings.eval_concurrency.get(p, 1) for p in semaphores))
        if spec.sequential:
            workers = 1  # no unit shares the machine with another: latency stays comparable (D-069)

        def job(unit: Unit) -> None:
            with gate_origin("eval"):  # automatic approvals are recorded as such (D-062)
                _job(unit)

        def _job(unit: Unit) -> None:
            current = self.get(experiment_id)
            if current.status in ("paused", "cancelled"):
                return
            if self._over_budget(current, spec.budget):
                self._finish_unit(
                    experiment_id, unit.unit_id, status="not_run_budget", outcome="budget reached"
                )
                return
            cond = conditions.get(unit.condition_id)
            sem = semaphores.get(cond.provider) if cond else None
            if sem is None:
                self._execute(experiment_id, unit, cond, keys, manifest.hash)
                return
            with sem:
                self._execute(experiment_id, unit, cond, keys, manifest.hash)

        if workers == 1:
            for unit in todo:
                job(unit)
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                list(pool.map(job, todo))

        doc = self.get(experiment_id)
        if doc.status in ("paused", "cancelled"):
            self.progress(experiment_id, f"stopped: {doc.status}", level="warning")
            return doc
        if score and spec.scorers:
            from mal_copilot.evaluation.scoring import score_experiment

            def scoring(d: ExperimentDoc) -> None:
                d.phase, d.message = "scoring", "pilot: scoring" if pilot else "scoring"

            self.store.update(experiment_id, scoring)
            self.progress(experiment_id, "scoring started")
            score_experiment(self, experiment_id, keys=keys, pilot=pilot)

        def finish(d: ExperimentDoc) -> None:
            d.status = "created" if pilot else "finished"
            d.message = "pilot finished" if pilot else "finished"
            d.phase = None
            d.heartbeat_at = utcnow()
            self._append_log(d, "info", d.message, None)
            if not pilot:
                d.manifest.finished_at = utcnow()

        return self.store.update(experiment_id, finish)

    def _over_budget(self, doc: ExperimentDoc, budget: Budget) -> bool:
        if budget.tokens is not None and doc.tokens_used + doc.judge_tokens_used >= budget.tokens:
            return True
        return budget.currency is not None and doc.cost_used is not None and doc.cost_used >= budget.currency

    def _finish_unit(self, experiment_id: str, unit_id: str, **fields: Any) -> None:
        def change(doc: ExperimentDoc) -> None:
            unit = doc.unit(unit_id)
            for key, value in fields.items():
                setattr(unit, key, value)
            if fields.get("status") not in (None, "running"):
                unit.step, unit.finished_at = None, utcnow()
            if fields.get("status") == "error":
                doc.failures.append({"unit_id": unit_id, "reason": str(fields.get("outcome", ""))})

        self.store.update(experiment_id, change)

    # ---- one unit ---------------------------------------------------------------------------------

    def copilots(
        self, settings: Settings, observer: Callable[[str, str], None] | None = None
    ) -> tuple[Copilots, CapturingLLMClient]:
        capture = CapturingLLMClient(self.client_factory(settings))
        client = EvalLedgerLLMClient(
            capture, self.repo, observer, self.blobs if settings.record_prompts else None
        )
        args = (self.repo, self.blobs, client, settings)
        copilots = Copilots(
            settings,
            self.repo,
            self.blobs,
            client,
            Stage1Service(*args),
            Stage2Service(*args),
            Stage3Service(*args),
        )
        return copilots, capture

    def _execute(
        self,
        experiment_id: str,
        unit: Unit,
        cond: Condition | None,
        keys: dict[str, SecretStr] | None,
        manifest_hash: str,
    ) -> None:
        spec = self.get(experiment_id).manifest.spec
        self._finish_unit(
            experiment_id, unit.unit_id, status="running", started_at=utcnow(), finished_at=None
        )
        self.progress(experiment_id, "unit started", unit.unit_id, step=True)
        if spec.generation in ("none", "derived"):
            # nothing to generate: the scorers read the reference artefact or the source run
            self._finish_unit(
                experiment_id,
                unit.unit_id,
                status="done",
                outcome="scored only",
                manifest_hash=manifest_hash,
                run_id=unit.source_run_id,
            )
            return
        if spec.generation == "replay":
            from mal_copilot.evaluation.replay import replay_unit

            result = replay_unit(self, experiment_id, unit)
            self._finish_unit(experiment_id, unit.unit_id, manifest_hash=manifest_hash, **result)
            return
        assert cond is not None
        case = self.cases.get(unit.case_id)
        settings = settings_for_condition(self.settings, cond, keys, case.fixtures_dir())

        def observe(level: str, message: str) -> None:
            self.progress(experiment_id, message, unit.unit_id, level, keys=keys)

        copilots, capture = self.copilots(settings, observe)
        tag = EvalTag(
            experiment_id=experiment_id,
            case_id=unit.case_id,
            condition_id=cond.id,
            repetition=unit.repetition,
            unit_id=unit.unit_id,
        )
        run_id: str | None = None
        try:
            if spec.generation == "stage1":
                run_id, outcome = self._stage1(copilots, case, cond, tag)
            else:
                run_id, outcome = self._lifecycle(experiment_id, copilots, case, cond, tag, keys)
            status = "done" if outcome == "passed" else "failed_validation"
        except MalCopilotError as exc:
            status, outcome = "error", f"{exc.code}: {exc.message[:500]}"
        except Exception as exc:  # recorded as a failure with its reason (Progress tab)
            log.exception("unit %s failed", unit.unit_id)
            status, outcome = "error", f"{type(exc).__name__}: {str(exc)[:500]}"
        outcome = redact(outcome, keys)
        ref = self.blobs.put(f"eval-{experiment_id}", None, capture.dump(), "application/json", "json")
        lco = self.repo.get_run(run_id) if run_id else None
        tokens = sum(e.input_tokens + e.output_tokens for e in lco.token_ledger) if lco else 0
        cost = ledger_cost(self.settings, lco.token_ledger) if lco else None

        def change(doc: ExperimentDoc) -> None:
            u = doc.unit(unit.unit_id)
            u.status, u.outcome, u.run_id = status, outcome, run_id  # type: ignore[assignment]
            u.manifest_hash, u.tokens, u.cost = manifest_hash, tokens, cost
            u.recording_uri, u.recording_sha256 = ref.uri, ref.sha256
            u.step, u.finished_at = None, utcnow()
            doc.tokens_used += tokens
            if cost is not None:
                doc.cost_used = (doc.cost_used or 0.0) + cost
            if status == "error":
                doc.failures.append({"unit_id": unit.unit_id, "reason": outcome})
            level = {"done": "info", "failed_validation": "warning"}.get(status, "error")
            self._append_log(
                doc, level, f"unit finished: {status} ({outcome}), {tokens:,} tokens", unit.unit_id
            )
            doc.heartbeat_at = utcnow()

        self.store.update(experiment_id, change)

    def _new_run(self, copilots: Copilots, prompt: str, cond: Condition, tag: EvalTag) -> str:
        run_id = copilots.dsl.create_run(
            prompt,
            name=f"eval {tag.experiment_id} {tag.unit_id}",
            project_id=self.project_of(tag.experiment_id),
        )
        self.repo.set_eval_settings(run_id, cond.context_mode, tag)
        return run_id

    def _step(self, tag: EvalTag | None, message: str) -> None:
        if tag is not None:
            self.progress(tag.experiment_id, message, tag.unit_id, step=True)

    def _stage1(self, copilots: Copilots, case: Case, cond: Condition, tag: EvalTag) -> tuple[str, str]:
        prompt = case.input_text("prompt")
        run_id = self._new_run(copilots, prompt, cond, tag)
        if cond.pipeline in ("baseline", "baseline_rolefix"):
            rolefix = cond.pipeline == "baseline_rolefix"
            self._step(
                tag,
                f"stage 1: historical MAL-LLM prompt{' with the notebook role fix' if rolefix else ''} "
                f"({cond.provider} {cond.model}), run {run_id[:8]}",
            )
            result = baseline.run_baseline(copilots.dsl, run_id, prompt, ACTOR, rolefix)
            self._step(tag, f"stage 1: validator {'passed' if result.passed else 'failed'}")
            return run_id, "passed" if result.passed else "failed_validation"
        # Stage-1 experiments end at the gate: no later stage needs the approval (FR-12 applies there).
        self._step(
            tag, f"stage 1: copilot generates the language ({cond.provider} {cond.model}), run {run_id[:8]}"
        )
        res = copilots.dsl.generate(prompt, run_id=run_id, actor=ACTOR)
        self._step(
            tag, f"stage 1: validator {'passed' if res.passed else 'failed after all repair attempts'}"
        )
        return run_id, "passed" if res.passed else "failed_validation"

    def fixed_stage1_run(self, experiment_id: str, case: Case, keys: dict[str, SecretStr] | None) -> str:
        """Stage 1 generated once per case and approved; units branch from it (former Q6, FR-13)."""
        key = f"fixed:{case.id}"
        with self._fixed_lock:
            doc = self.get(experiment_id)
            existing = next((u for u in doc.units if u.unit_id == key), None)
            if existing and existing.run_id and existing.status == "done":
                return existing.run_id
            provider = resolve_provider("main", self.settings)
            cond = Condition(
                id="fixed-stage1",
                provider=provider,
                model=generator_models(provider, self.settings)["main"],
                retrieval="off",  # retrieval is off in every experiment (D-073, D-079)
            )
            settings = settings_for_condition(self.settings, cond, keys, case.fixtures_dir())
            copilots, _ = self.copilots(settings)
            tag = EvalTag(
                experiment_id=experiment_id, case_id=case.id, condition_id=cond.id, repetition=1, unit_id=key
            )
            run_id = self._new_run(copilots, case.input_text("cti"), cond, tag)
            res = copilots.dsl.generate(case.input_text("cti"), run_id=run_id, actor=ACTOR)
            if not res.passed:
                raise ExperimentError(f"fixed stage 1 of {case.id} failed validation", "FIXED_STAGE_FAILED")
            copilots.dsl.approve(run_id, ACTOR, APPROVAL_COMMENT)
            unit = Unit(
                unit_id=key,
                case_id=case.id,
                condition_id=cond.id,
                status="done",
                run_id=run_id,
                outcome="passed",
                pilot=True,
            )
            self.store.update(experiment_id, lambda d: d.units.append(unit))
            return run_id

    def fixed_reference_run(self, experiment_id: str, case: Case, keys: dict[str, SecretStr] | None) -> str:
        """Stage 1 = the reviewed reference language with the case's reference decisions (D-079).

        Opened once per case, approved by ``eval-auto`` after the stage-1 validator passed (FR-12); every
        unit branches from it, so all units and conditions start from the same language and the same
        decisions (B-ADH, B-OVR). Probes bind to these decisions by their exact summary.
        """
        from mal_copilot.evaluation.probes import reference_decisions
        from mal_copilot.evaluation.reference_run import open_reference_stage1, reference_copilots

        key = f"fixed:{case.id}"
        with self._fixed_lock:
            doc = self.get(experiment_id)
            existing = next((u for u in doc.units if u.unit_id == key), None)
            if existing and existing.run_id and existing.status == "done":
                return existing.run_id
            refs = reference_decisions(case)
            if refs is None:
                raise ExperimentError(
                    f"case {case.id} has no reference decisions (references/decisions.yaml)",
                    "NO_REFERENCE_DECISIONS",
                )
            provider = resolve_provider("main", self.settings)
            cond = Condition(
                id="fixed-reference",
                provider=provider,
                model=generator_models(provider, self.settings)["main"],
                retrieval="off",
            )
            settings = settings_for_condition(self.settings, cond, keys, case.fixtures_dir())
            copilots, _ = self.copilots(settings)
            drafts = [
                DecisionDraft(
                    stage=StageId.DSL,
                    summary=d.summary,
                    rationale=d.rationale,
                    assumptions=d.assumptions,
                    affected_elements=d.affected_elements,
                    origin="human_directed",
                )
                for d in refs.decisions
            ]
            stripped = self.get(experiment_id).manifest.spec.reference_documentation == "stripped"
            run_id = open_reference_stage1(
                reference_copilots(copilots, case.id if stripped else None),
                case,
                ACTOR,
                APPROVAL_COMMENT,
                project_id=self.project_of(experiment_id),
                name=f"eval {experiment_id} {key} (reference language{', no user info' if stripped else ''})",
                decisions=drafts,
                strip_documentation=stripped,
            )
            tag = EvalTag(
                experiment_id=experiment_id, case_id=case.id, condition_id=cond.id, repetition=1, unit_id=key
            )
            self.repo.set_eval_settings(run_id, "full", tag)
            unit = Unit(
                unit_id=key,
                case_id=case.id,
                condition_id=cond.id,
                status="done",
                run_id=run_id,
                outcome="passed",
                pilot=True,
            )
            self.store.update(experiment_id, lambda d: d.units.append(unit))
            return run_id

    def _lifecycle(
        self,
        experiment_id: str,
        copilots: Copilots,
        case: Case,
        cond: Condition,
        tag: EvalTag,
        keys: dict[str, SecretStr] | None,
    ) -> tuple[str, str]:
        spec = self.get(experiment_id).manifest.spec
        if spec.fixed_stage in ("dsl", "reference"):
            if spec.fixed_stage == "reference":
                self._step(
                    tag, "stage 1: reference language with the reference decisions (opened once, branched)"
                )
                parent = self.fixed_reference_run(experiment_id, case, keys)
            else:
                self._step(tag, "stage 1: fixed language of the case (generated once, then branched)")
                parent = self.fixed_stage1_run(experiment_id, case, keys)
            run_id = branch_run(
                self.repo,
                self.blobs,
                parent,
                StageId.DSL,
                ACTOR,
                "fixed stage 1 (evaluation)",
                f"eval {tag.experiment_id} {tag.unit_id}",
            )
            self.repo.set_eval_settings(run_id, cond.context_mode, tag)
        else:
            run_id = self._new_run(copilots, case.input_text("cti"), cond, tag)
            self._step(tag, f"stage 1: copilot generates the language, run {run_id[:8]}")
            if not copilots.dsl.generate(case.input_text("cti"), run_id=run_id, actor=ACTOR).passed:
                self._step(tag, "stage 1: validator failed after all repair attempts; unit stops")
                return run_id, "failed_validation"
            self._step(tag, "gate 1: approved by eval-auto (validator passed)")
            copilots.dsl.approve(run_id, ACTOR, APPROVAL_COMMENT)
        outcome = self.lifecycle_from_stage2(copilots, case, run_id, spec, tag)
        return run_id, outcome

    def lifecycle_from_stage2(
        self, copilots: Copilots, case: Case, run_id: str, spec: ExperimentSpec, tag: EvalTag | None = None
    ) -> str:
        self._step(tag, "stage 2: copilot builds the instance model")
        if not copilots.instance.generate(run_id, case.input_text("system"), actor=ACTOR).passed:
            self._step(tag, "stage 2: conformance check failed after all repair attempts; unit stops")
            return "failed_validation"
        self._step(tag, "gate 2: approved by eval-auto (conformance check passed)")
        copilots.instance.approve(run_id, ACTOR, APPROVAL_COMMENT)
        analysis = case.input_text("analysis")
        self._step(tag, "stage 3: copilot writes the simulation config")
        if not copilots.simulation.configure(run_id, analysis, actor=ACTOR).passed:
            self._step(tag, "stage 3: sim-config validator failed after all repair attempts; unit stops")
            return "failed_validation"
        self._step(tag, "gate 3: approved by eval-auto (sim-config validator passed)")
        copilots.simulation.approve(run_id, ACTOR, APPROVAL_COMMENT)
        self._step(tag, "stage 3: running the Monte Carlo simulation")
        copilots.simulation.run_simulation(run_id)
        self._step(tag, "stage 3: copilot writes the analyst report")
        if not copilots.simulation.write_report(run_id).passed:
            self._step(tag, "stage 3: report check failed; unit stops")
            return "failed_validation"
        if spec.perturbation == "override_probe_decision":
            from mal_copilot.evaluation.perturbation import override_and_regenerate

            self._step(tag, "perturbation: overriding a probe decision and regenerating stages 2-3")
            return override_and_regenerate(self, copilots, case, run_id)
        if spec.perturbation == "override_reference_decision":
            from mal_copilot.evaluation.perturbation import override_reference_and_regenerate

            self._step(
                tag,
                "perturbation: gate-1 override of the reference decision, counter-convention, stages 2-3",
            )
            return override_reference_and_regenerate(self, copilots, case, run_id)
        return "passed"

    # ---- helpers for scorers ---------------------------------------------------------------------

    def run_of(self, unit: Unit) -> LifecycleContext | None:
        return self.repo.get_run(unit.run_id) if unit.run_id else None
