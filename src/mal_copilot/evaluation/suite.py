"""The paper's evaluation in one go (D-080): every use case in the order of the protocol, one after the other.

The suite is a thin loop over the existing engine. For each selected template it creates the experiment with
the template's ID if it does not exist yet, skips it if it is ``finished``, and otherwise runs it (pilot or
full batch, then its scorers) exactly as the Start button of one experiment would. The run order is the one of
``docs/evaluation_protocol.md`` §5. A unit that is already done with the same manifest is not run again, so a
stopped or interrupted suite is resumed by starting it again.

The suite never changes a template and never decides on a result: the human checks of the protocol (manifest,
``judge_status.json``, applicability of the probes) stay with the owner, who reads them after the suite.
Its own state is one small JSON document (``eval_suite.json``); keys live only in the worker's memory.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, SecretStr

from mal_copilot.evaluation.conditions import redact
from mal_copilot.evaluation.experiments import ExperimentConflict, ExperimentEngine, ExperimentError
from mal_copilot.evaluation.provenance import WORKER_ID
from mal_copilot.lco.models import utcnow

log = logging.getLogger(__name__)

#: Run order of the protocol (§5): A-CAL needs no generation, B-OVR is read with B-ADH as companion; B-DOC and
#: B-DOC-OVR (D-085) repeat B-ADH and B-OVR with the reference language without user info.
PAPER_ORDER = ("A-CAL", "A-SYN", "A-ROLE", "A-SEM", "B-ADH", "B-OVR", "B-DOC", "B-DOC-OVR")
SUITE_KEY = "eval_suite.json"
FAKE_JUDGES = ["fake-a", "fake-b", "fake-c"]

SuiteStatus = Literal["idle", "running", "finished", "stopped", "interrupted"]
StepOutcome = Literal["pending", "running", "finished", "skipped", "stopped", "failed"]


class SuiteStep(BaseModel):
    template: str
    experiment_id: str
    outcome: StepOutcome = "pending"
    message: str = ""


class SuiteDoc(BaseModel):
    status: SuiteStatus = "idle"
    pilot: bool = False
    fake: bool = False
    project_id: str | None = None
    message: str = ""
    current: str | None = None
    worker: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    stop_requested: bool = False
    steps: list[SuiteStep] = Field(default_factory=list)


def fake_overrides(engine: ExperimentEngine, template_id: str) -> dict[str, Any]:
    """Offline variant of a template: fake generators and as many fake judges as it has judges."""
    spec = engine.template(template_id)
    data: dict[str, Any] = {"factors": {"provider": ["fake"]}}
    data["judges"] = FAKE_JUDGES[: len(spec.judges)]
    return data


class PaperSuite:
    """Runs the selected use cases one after the other (one worker thread per process)."""

    def __init__(self, engine: ExperimentEngine) -> None:
        self.engine = engine
        self._lock = threading.Lock()
        self._worker: threading.Thread | None = None
        self._running = False  # the loop executes in this process (background thread or inline)

    # ---- state ------------------------------------------------------------------------------------

    def _read(self) -> SuiteDoc:
        text = self.engine.store.kv.read(SUITE_KEY)
        return SuiteDoc.model_validate_json(text) if text else SuiteDoc()

    def _write(self, doc: SuiteDoc) -> SuiteDoc:
        self.engine.store.kv.write(SUITE_KEY, doc.model_dump_json(indent=1))
        return doc

    def _update(self, change: Any) -> SuiteDoc:
        with self._lock:
            doc = self._read()
            change(doc)
            return self._write(doc)

    def _alive(self) -> bool:
        return self._running

    def status(self) -> SuiteDoc:
        doc = self._read()
        if doc.status == "running" and not self._alive():
            # a worker of this process that ended without a final state, or one of a replaced process
            def gone(d: SuiteDoc) -> None:
                if d.status == "running":
                    d.status, d.message = "interrupted", "the suite worker ended (restart or new revision)"
                    d.current = None

            doc = self._update(gone)
        return doc

    # ---- start / stop -----------------------------------------------------------------------------

    def plan(self, templates: list[str] | None) -> list[str]:
        known = {t.id for t in self.engine.templates()}
        chosen = list(templates) if templates else [t for t in PAPER_ORDER if t in known]
        unknown = [t for t in chosen if t not in known]
        if unknown:
            raise ExperimentError(f"unknown template(s): {', '.join(unknown)}", "UNKNOWN_TEMPLATE")
        order = {t: i for i, t in enumerate(PAPER_ORDER)}
        return sorted(dict.fromkeys(chosen), key=lambda t: order.get(t, len(order)))

    def needed_providers(self, templates: list[str], fake: bool) -> set[str]:
        """Generator and judge providers of the selected templates (existing experiments: their manifest)."""
        needed: set[str] = set()
        for template_id in templates:
            existing = self.engine.store.get(template_id)
            if existing is not None:
                if existing.status == "finished":
                    continue
                conditions = existing.manifest.conditions
                judges = existing.manifest.spec.judges
            else:
                spec = self.engine.template(template_id)
                if fake:
                    data = spec.model_dump(mode="json")
                    fake_data = fake_overrides(self.engine, template_id)
                    data["factors"] = data["factors"] | fake_data["factors"]
                    data["judges"] = fake_data["judges"]
                    spec = type(spec).model_validate(data)
                conditions = self.engine.manifest(spec, template_id).conditions
                judges = spec.judges
            needed |= {c.provider for c in conditions}
            needed |= {"fake" if j.startswith("fake") else j for j in judges}
        return needed

    def start(
        self,
        templates: list[str] | None = None,
        pilot: bool = False,
        fake: bool = False,
        project_id: str | None = None,
        keys: dict[str, SecretStr] | None = None,
        background: bool = True,
    ) -> SuiteDoc:
        chosen = self.plan(templates)
        with self._lock:
            if self._alive():
                raise ExperimentConflict("the paper evaluation is already running", "SUITE_RUNNING")
            running = [
                d.id for d in self.engine.store.list() if d.id in chosen and self.engine.is_active(d.id)
            ]
            if running:
                raise ExperimentConflict(
                    f"experiment(s) {', '.join(running)} are running; wait or pause them first",
                    "EXPERIMENT_RUNNING",
                )
            doc = SuiteDoc(
                status="running",
                pilot=pilot,
                fake=fake,
                project_id=project_id,
                message="started",
                worker=WORKER_ID,
                started_at=utcnow(),
                steps=[SuiteStep(template=t, experiment_id=t) for t in chosen],
            )
            self._write(doc)
            self._running = True
            if background:
                self._worker = threading.Thread(target=self._run_safely, args=(keys,), daemon=True)
                self._worker.start()
                return doc
        self._run_safely(keys)
        return self._read()

    def stop(self) -> SuiteDoc:
        """Stop after pausing the current experiment; finished units and scores stay."""
        doc = self._update(lambda d: setattr(d, "stop_requested", True))
        if doc.current and self.engine.is_active(doc.current):
            self.engine.pause(doc.current)
        if not self._alive() and doc.status == "running":

            def stopped(d: SuiteDoc) -> None:
                d.status, d.message, d.current = "stopped", "stopped by the user", None

            doc = self._update(stopped)
        return doc

    # ---- the loop ---------------------------------------------------------------------------------

    def _run_safely(self, keys: dict[str, SecretStr] | None) -> None:
        try:
            self._run(keys)
        except Exception as exc:  # the UI shows the message; keys never appear in it
            log.exception("paper evaluation failed")
            message = redact(f"stopped: {type(exc).__name__}: {str(exc)[:500]}", keys)

            def failed(d: SuiteDoc) -> None:
                d.status, d.message, d.current = "stopped", message, None
                d.finished_at = utcnow()

            self._update(failed)
        finally:
            self._running = False

    def _step(self, template_id: str, outcome: StepOutcome, message: str = "") -> None:
        def change(d: SuiteDoc) -> None:
            for s in d.steps:
                if s.template == template_id:
                    s.outcome, s.message = outcome, message
            d.current = template_id if outcome == "running" else None
            if message:
                d.message = f"{template_id}: {message}"

        self._update(change)

    def _run(self, keys: dict[str, SecretStr] | None) -> None:
        suite = self._read()
        for step in suite.steps:
            if self._read().stop_requested:
                self._finish("stopped", "stopped by the user")
                return
            exp_id = step.experiment_id
            doc = self.engine.store.get(exp_id)
            if doc is None:
                overrides = fake_overrides(self.engine, step.template) if suite.fake else None
                doc = self.engine.create(step.template, overrides, exp_id, suite.project_id)
            if doc.status == "finished":
                self._step(step.template, "skipped", "already finished")
                continue
            self._step(step.template, "running", "pilot running" if suite.pilot else "running")
            try:
                result = self.engine.run(exp_id, pilot=suite.pilot, keys=keys)
            except Exception as exc:
                message = redact(f"{type(exc).__name__}: {str(exc)[:300]}", keys)
                self._step(step.template, "failed", message)

                def pause(d: Any, why: str = message) -> None:  # shown as after a single start
                    d.status, d.message, d.phase = "paused", f"stopped: {why}", None

                self.engine.store.update(exp_id, pause)
                self._finish("stopped", f"{exp_id} failed: {message}")
                return
            done = result.status == "finished" or (suite.pilot and result.status == "created")
            if not done:
                self._step(step.template, "stopped", result.status)
                self._finish("stopped", f"{exp_id} {result.status}")
                return
            self._step(step.template, "finished", "pilot finished" if suite.pilot else "finished")
        self._finish("finished", "pilots finished" if suite.pilot else "all use cases finished")

    def _finish(self, status: SuiteStatus, message: str) -> None:
        def change(d: SuiteDoc) -> None:
            d.status, d.message, d.current = status, message, None
            d.finished_at = utcnow()

        self._update(change)
