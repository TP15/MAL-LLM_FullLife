"""EvaluationService: the evaluation as used by the API and the CLI (FR-36, FR-37).

Per-request API keys of generators and judges (``X-Eval-Key-<Provider>`` headers, FR-35) are passed through
to the engine for one start or scoring call and never stored; they are removed from every stored message.
"""

from __future__ import annotations

import tempfile
from collections import Counter
from typing import IO, Any

from pydantic import SecretStr

from mal_copilot.config import Settings
from mal_copilot.evaluation.conditions import redact
from mal_copilot.evaluation.experiments import ExperimentEngine
from mal_copilot.evaluation.judges import agreement
from mal_copilot.evaluation.models import Budget, ExperimentDoc
from mal_copilot.evaluation.scoring import current_records, score_experiment
from mal_copilot.evaluation.store import EvalStore, build_kv
from mal_copilot.evaluation.suite import PaperSuite
from mal_copilot.evaluation.tables import Format, TableId, build_table
from mal_copilot.llm.call_record import read_record
from mal_copilot.llm.factory import has_credentials
from mal_copilot.projects import evaluation_project_id
from mal_copilot.storage.base import BlobStore
from mal_copilot.storage.repository import LCORepository

PROVIDERS = ("gemini", "anthropic", "openai", "fake")
KEY_HEADER = "x-eval-key-"


def keys_from_headers(headers: Any) -> dict[str, SecretStr]:
    """``X-Eval-Key-Gemini: ...`` -> ``{"gemini": SecretStr(...)}`` (one entry per provider)."""
    keys = {}
    for provider in PROVIDERS[:3]:
        value = (headers.get(f"{KEY_HEADER}{provider}") or "").strip()
        if value:
            keys[provider] = SecretStr(value)
    return keys


#: Activity-log lines returned with the status (the stored log keeps ``eval_log_max``).
LOG_LINES = 1000


class EvaluationService:
    def __init__(
        self, settings: Settings, repo: LCORepository, blobs: BlobStore, store: EvalStore | None = None
    ):
        self.engine = ExperimentEngine(settings, repo, blobs, store or EvalStore(build_kv(settings)))
        self.suite = PaperSuite(self.engine)

    @property
    def settings(self) -> Settings:
        return self.engine.settings

    # ---- cases and templates --------------------------------------------------------------------

    def cases(self) -> list[dict[str, Any]]:
        templates = self.engine.templates()
        out = []
        for case in self.engine.cases.all():
            used = [t.id for t in templates if case.id in t.cases or case.id in t.artefacts]
            out.append(case.summary() | {"used_by": used})
        return out

    def case(self, case_id: str) -> dict[str, Any]:
        case = self.engine.cases.get(case_id)
        return [c for c in self.cases() if c["id"] == case_id][0] | {"files": case.files()}

    def case_file(self, case_id: str, name: str) -> str:
        path = self.engine.cases.get(case_id).file_path(name)
        if path.is_dir():
            return "\n".join(sorted(p.name for p in path.iterdir()))
        return path.read_text(encoding="utf-8")

    def case_download(self, case_id: str, name: str | None = None) -> tuple[str, bytes]:
        """(file name, bytes) of one case file, a zip of one folder, or a zip of the whole case."""
        case = self.engine.cases.get(case_id)
        if name is None:
            return f"case_{case_id}.zip", case.zip_bytes()
        path = case.file_path(name)
        if path.is_dir():
            return f"case_{case_id}_{name}.zip", case.zip_bytes(name)
        return f"{case_id}_{path.name}", path.read_bytes()

    def templates(self) -> list[dict[str, Any]]:
        return [t.model_dump(mode="json") for t in self.engine.templates()]

    def providers(self, keys: dict[str, SecretStr] | None = None) -> dict[str, bool]:
        """Which generator / judge providers can be used (server credentials or a request key, FR-35)."""
        return {p: has_credentials(self.settings, p) or p in (keys or {}) for p in PROVIDERS}

    # ---- experiments ----------------------------------------------------------------------------

    def experiments(self, project_id: str | None = None) -> list[dict[str, Any]]:
        """All experiments, or those whose runs go to ``project_id`` (D-053)."""
        docs = sorted(self.engine.store.list(), key=lambda d: d.id)
        out = [self.status_of(d, brief=True) for d in docs]
        return [x for x in out if not project_id or x["project_id"] == project_id]

    def create(
        self,
        template: str,
        overrides: dict[str, Any] | None,
        experiment_id: str | None,
        project_id: str | None = None,
    ) -> dict[str, Any]:
        return self.status_of(self.engine.create(template, overrides, experiment_id, project_id))

    def log_text(self, experiment_id: str) -> str:
        """The stored activity log (``MALC_EVAL_LOG_MAX`` newest lines), oldest first, one line per entry."""
        doc = self.engine.get(experiment_id)
        return "".join(f"{e.at.isoformat()}\t{e.level}\t{e.unit_id or '-'}\t{e.message}\n" for e in doc.log)

    def dry_run(self, experiment_id: str, pilot: bool = False) -> dict[str, Any]:
        return self.engine.dry_run(experiment_id, pilot)

    def start(
        self,
        experiment_id: str,
        pilot: bool = False,
        budget: Budget | None = None,
        keys: dict[str, SecretStr] | None = None,
        background: bool = True,
    ) -> dict[str, Any]:
        missing = self._missing_providers(experiment_id, keys)
        if missing:
            from mal_copilot.evaluation.experiments import ExperimentError

            raise ExperimentError(f"no credentials for {', '.join(missing)}", "PROVIDER_NOT_CONFIGURED")
        doc = self.engine.start(experiment_id, pilot=pilot, budget=budget, keys=keys, background=background)
        return self.status_of(doc)

    def _missing_providers(self, experiment_id: str, keys: dict[str, SecretStr] | None) -> list[str]:
        doc = self.engine.get(experiment_id)
        needed = {c.provider for c in doc.manifest.conditions}
        needed |= {"fake" if j.startswith("fake") else j for j in doc.manifest.spec.judges}
        available = self.providers(keys)
        return sorted(p for p in needed if not available.get(p, False))

    # ---- the paper's evaluation in one go (D-080) ------------------------------------------------------

    def suite_status(self) -> dict[str, Any]:
        doc = self.suite.status()
        out = doc.model_dump(mode="json", exclude={"worker"})
        templates = {t.id: t for t in self.engine.templates()}
        for step in out["steps"]:
            t = templates.get(step["template"])
            step["title"] = t.title if t else step["template"]
        return out

    def suite_start(
        self,
        templates: list[str] | None = None,
        pilot: bool = False,
        fake: bool = False,
        project_id: str | None = None,
        keys: dict[str, SecretStr] | None = None,
        background: bool = True,
    ) -> dict[str, Any]:
        """Run the selected use cases (default: all six) in protocol order; finished ones are skipped."""
        chosen = self.suite.plan(templates)
        if project_id:
            self.engine.projects.get(project_id)  # unknown project fails before anything starts
        available = self.providers(keys)
        missing = sorted(p for p in self.suite.needed_providers(chosen, fake) if not available.get(p, False))
        if missing:
            from mal_copilot.evaluation.experiments import ExperimentError

            raise ExperimentError(f"no credentials for {', '.join(missing)}", "PROVIDER_NOT_CONFIGURED")
        self.suite.start(chosen, pilot, fake, project_id, keys, background)
        return self.suite_status()

    def suite_stop(self) -> dict[str, Any]:
        self.suite.stop()
        return self.suite_status()

    def pause(self, experiment_id: str) -> dict[str, Any]:
        return self.status_of(self.engine.pause(experiment_id))

    def cancel(self, experiment_id: str) -> dict[str, Any]:
        return self.status_of(self.engine.cancel(experiment_id))

    def delete(self, experiment_id: str) -> dict[str, Any]:
        return self.engine.delete(experiment_id)

    def score(
        self,
        experiment_id: str,
        judges: list[str] | None = None,
        keys: dict[str, SecretStr] | None = None,
        force: bool = False,
        offline: bool = False,
        scorers: list[str] | None = None,
    ) -> dict[str, Any]:
        """``scorers``: only these scorers (e.g. ``legacy_defects`` on an experiment run before D-079)."""
        records = score_experiment(
            self.engine,
            experiment_id,
            keys=keys,
            judges=judges,
            scorers=scorers,
            force=force,
            offline=offline,
        )
        errors = [redact(r.error, keys) for r in records if r.error]
        return {"records": len(records), "errors": len(errors), "first_errors": errors[:5]}

    def status(self, experiment_id: str) -> dict[str, Any]:
        return self.status_of(self.engine.get(experiment_id))

    def status_of(self, doc: ExperimentDoc, brief: bool = False) -> dict[str, Any]:
        spec = doc.manifest.spec
        counts = Counter(u.status for u in doc.units if not u.pilot)
        pilot = Counter(u.status for u in doc.units if u.pilot and not u.unit_id.startswith("fixed:"))
        out: dict[str, Any] = {
            "id": doc.id,
            "project_id": doc.project_id or evaluation_project_id(doc.id),
            "title": spec.title,
            "question": spec.question,
            "generation": spec.generation,
            "status": doc.status,
            "message": doc.message,
            "phase": doc.phase,
            "heartbeat_at": doc.heartbeat_at.isoformat() if doc.heartbeat_at else None,
            "worker_alive": self.engine.is_active(doc.id),
            "last_start_pilot": doc.last_start_pilot,
            "units": dict(sorted(counts.items())),
            "pilot_units": dict(sorted(pilot.items())),
            "tokens_used": doc.tokens_used,
            "judge_tokens_used": doc.judge_tokens_used,
            "cost_used": doc.cost_used,
            "budget": spec.budget.model_dump(),
            "conditions": [c.model_dump() for c in doc.manifest.conditions],
            "cases": spec.cases,
            "judges": spec.judges,
            "scorers": spec.scorers,
        }
        if not brief:
            out["manifest"] = doc.manifest.model_dump(mode="json", exclude={"spec", "conditions"})
            out["failures"] = doc.failures
            out["unit_list"] = [u.model_dump(mode="json") for u in doc.units]
            out["log"] = [e.model_dump(mode="json") for e in doc.log[-LOG_LINES:]]
        return out

    # ---- results --------------------------------------------------------------------------------

    def table(
        self,
        experiment_id: str,
        table: TableId,
        fmt: Format | None,
        rescored: str | None,
        pilot: bool = False,
        also: list[str] | None = None,
    ) -> Any:
        """``rescored``: A-CAL (tables A, B); ``also``: companion experiments (A-ROLE for A, B-ADH for D)."""
        t = build_table(self.engine, table, experiment_id, rescored, pilot, also)
        if fmt is None:
            return {"id": t.id, "title": t.title, "columns": t.columns, "rows": t.rows, "footer": t.footer}
        return t.render(fmt)

    def records(self, experiment_id: str) -> list[dict[str, Any]]:
        return [
            r.model_dump(mode="json", exclude={"raw_answers", "usage"})
            for r in current_records(self.engine, experiment_id)
        ]

    def judge_calls(self, experiment_id: str) -> list[dict[str, Any]]:
        """Every judge call of the experiment with the reference of its call record (D-050)."""
        out = []
        for r in current_records(self.engine, experiment_id):
            for a in r.raw_answers:
                if a.get("call_sha256"):
                    out.append(
                        {
                            "unit_id": r.unit_id,
                            "artefact": r.artefact,
                            "scorer": r.scorer,
                            "judge": r.judge,
                            "call": a.get("call", ""),
                            "call_sha256": a["call_sha256"],
                        }
                    )
        return out

    def judge_call(self, experiment_id: str, sha256: str) -> dict[str, Any]:
        """One judge call record; only references of this experiment's records can be read."""
        for r in current_records(self.engine, experiment_id):
            for a in r.raw_answers:
                if a.get("call_sha256") == sha256 and a.get("call_uri"):
                    record = read_record(self.engine.blobs, a["call_uri"], sha256)
                    return record.model_dump(mode="json")
        raise KeyError(sha256)

    def judges(self, experiment_id: str) -> dict[str, Any]:
        """Agreement per decision type, uncertain decisions with the answers side by side, self vs. other."""
        from mal_copilot.evaluation.scoring import judge_status

        records = current_records(self.engine, experiment_id)
        spec_judges = self.engine.get(experiment_id).manifest.spec.judges
        alpha = agreement(records)
        side: dict[str, dict[str, Any]] = {}
        for r in records:
            if r.judge in (None, "majority") or r.error:
                continue
            for d in r.decisions:
                key = f"{r.unit_id}|{r.artefact}|{d.type}|{d.key}"
                side.setdefault(
                    key,
                    {
                        "unit_id": r.unit_id,
                        "artefact": r.artefact,
                        "type": d.type,
                        "key": d.key,
                        "answers": {},
                    },
                )["answers"][r.judge] = d.value
        uncertain = []
        for item in side.values():
            values = [v for v in item["answers"].values() if v is not None]
            if values and max(values.count(v) for v in values) * 2 <= len(values):
                uncertain.append(item)
        matrix = [
            {
                "unit_id": r.unit_id,
                "scorer": r.scorer,
                "judge": r.judge,
                "judge_family": r.judge_family,
                "generator_family": r.generator_family,
                "self": r.judge_family == r.generator_family,
                "f1": r.values.get("f1"),
                "semantic_errors_lenient": r.values.get("semantic_errors_lenient"),
            }
            for r in records
            if r.judge not in (None, "majority")
        ]
        status = judge_status(records, spec_judges)
        return {
            "agreement": alpha,
            "uncertain": uncertain[:500],
            "matrix": matrix,
            "judges": sorted(status),
            "judge_status": status,
        }

    def export(self, experiment_id: str) -> bytes:
        from mal_copilot.evaluation.export import export_experiment

        return export_experiment(self.engine, experiment_id)

    def export_file(self, experiment_id: str) -> IO[bytes]:
        """The export archive in a temporary file, rewound (D-083): spills to disk above 8 MiB."""
        from mal_copilot.evaluation.export import write_experiment_zip

        out = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024)  # noqa: SIM115 - closed by the caller
        try:
            write_experiment_zip(self.engine, experiment_id, out)
        except BaseException:
            out.close()
            raise
        out.seek(0)
        return out
