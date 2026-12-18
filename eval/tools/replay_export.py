"""Offline replay of an exported experiment on the checked-out code (D-082).

Confirms which code produced an experiment whose manifest has no commit. Run it with the package of the
commit under test (e.g. a ``git worktree`` of that commit and its own ``uv run``); it reads only the export
archive (unpacked) and makes no model call:

1. **Generation** (``generation: stage1``): the recorded model answers of every unit (``recordings/``) are
   written back as fixtures and the unit runs again with the ``fake`` provider under its condition. The
   sha256 of the final stage-1 artifacts is compared with the LCO in ``runs/``.
2. **Scoring:** all scorers of the spec run again on the replayed runs (or, for ``generation: none``, on the
   stored ER 2025 outputs). Judge calls are answered with the stored answers (``judge_answers/``) of the
   same unit, scorer, judge and call; the call record of every call (system prompt, prompt, schema, model,
   temperature, answer) is hashed as in a live run, so an equal ``call_sha256`` shows that the current code
   sent byte-identical prompts. Values, decisions and answer hashes of every score record are compared.

The scorer ``cost`` measures latency and tokens of the live call and is not reproducible by a replay; it is
reported as skipped.

Usage (from the checkout of the commit under test)::

    uv run python /path/to/replay_export.py /tmp/A-ROLE --malc /path/to/malc [--json out.json]
"""

from __future__ import annotations

import argparse
import contextvars
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

from mal_copilot.config import Settings
from mal_copilot.evaluation import judges as judges_mod
from mal_copilot.evaluation.clients import restore_fixtures
from mal_copilot.evaluation.conditions import settings_for_condition
from mal_copilot.evaluation.experiments import ExperimentEngine
from mal_copilot.evaluation.models import Condition, ExperimentDoc
from mal_copilot.evaluation.replay import final_hashes
from mal_copilot.evaluation.scorers import SCORERS
from mal_copilot.evaluation.scoring import score_experiment
from mal_copilot.evaluation.store import EvalStore, MemoryKV
from mal_copilot.lco.models import EvalTag, LifecycleContext
from mal_copilot.llm.base import LLMUsage, StructuredResult, parse_structured
from mal_copilot.storage.local import LocalBlobStore, MemoryDocumentStore
from mal_copilot.storage.repository import LCORepository

NOT_REPLAYABLE = {"cost"}  # live latency and tokens
_CURRENT: contextvars.ContextVar[tuple[str, str, str]] = contextvars.ContextVar("replay_target")


def _safe(unit_id: str) -> str:
    return unit_id.replace("|", "__").replace("/", "_").replace(":", "_")


def _settings(manifest: dict[str, Any], data_dir: Path, malc: str | None) -> Settings:
    temps = manifest.get("temperatures", {})
    per_judge = {
        j: (None if temps.get(f"judge:{j}") in (None, "provider default") else float(temps[f"judge:{j}"]))
        for j in manifest.get("judge_models", {})
    }
    judge_temp = temps.get("judge")
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        storage_backend="memory",
        local_data_dir=str(data_dir),
        llm_provider="fake",
        malc_path=malc,
        max_retries=manifest.get("repair", {}).get("max_retries", 3),
        retry_strategy=manifest.get("repair", {}).get("retry_strategy", "patch"),
        rag_index_path=None,
        eval_judge_models=manifest.get("judge_models", {}),
        eval_judge_temperature=None if judge_temp in (None, "provider default") else float(judge_temp),
        eval_judge_temperatures=per_judge,
        eval_synchronous=True,
    )


class _StoredAnswers:
    """Answers every judge call with the stored answer of the same unit, scorer, judge and call index."""

    def __init__(self, export: Path, records: list[dict[str, Any]]) -> None:
        self.export = export
        self.calls: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
        for r in records:
            if r.get("judge") and r["judge"] != "majority":
                self.calls[(r["unit_id"], r["scorer"], r["judge"])] = r["raw_answers"]
        self.used: Counter[tuple[str, str, str]] = Counter()

    def client(self, judge: str) -> Any:
        outer = self

        class _Client:
            provider = judges_mod.judge_provider(judge)

            def generate_structured(self, *, system: str, prompt: str, schema: Any, **_: Any) -> Any:
                key = _CURRENT.get()
                index = outer.used[key]
                outer.used[key] += 1
                entry = outer.calls[key][index]
                raw = (outer.export / "judge_answers" / f"{entry['sha256']}.json").read_text(encoding="utf-8")
                usage = LLMUsage(self.provider, "replay", 0, 0, 0, 0)
                return StructuredResult(parse_structured(raw, schema), raw, usage)

        return _Client()


def _wrap_scorers() -> None:
    for scorer in SCORERS.values():
        if getattr(scorer, "_replay_wrapped", False):
            continue
        original = scorer.score

        def score(target: Any, env: Any, judge: Any, _orig: Any = original, _name: str = scorer.name) -> Any:
            who = judge.caller.judge if judge is not None else ""
            _CURRENT.set((target.unit.unit_id, _name, who))
            return _orig(target, env, judge)

        scorer.score = score  # type: ignore[method-assign]
        scorer._replay_wrapped = True  # type: ignore[attr-defined]


def _comparable(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "values": r["values"],
        "decisions": r["decisions"],
        "answers": [(a.get("call"), a.get("sha256"), a.get("call_sha256")) for a in r.get("raw_answers", [])],
        "error": r.get("error"),
    }


def replay(export: Path, malc: str | None) -> dict[str, Any]:
    doc_raw = json.loads((export / "experiment.json").read_text())
    manifest = doc_raw["manifest"]
    exp_id = doc_raw["id"]
    stored = [json.loads(p.read_text()) for p in sorted((export / "scores").glob("*.json"))]
    tmp = Path(tempfile.mkdtemp(prefix="mal-replay-export-"))
    settings = _settings(manifest, tmp, malc)
    blobs = LocalBlobStore(tmp / "blobs")
    engine = ExperimentEngine(settings, LCORepository(MemoryDocumentStore()), blobs, EvalStore(MemoryKV()))
    doc = ExperimentDoc.model_validate(doc_raw)
    conditions = {c.id: c for c in doc.manifest.conditions}

    doc.project_id = None  # the project lives in the original deployment; runs go to eval-<id> here
    engine.store.put(doc)  # the runs need the experiment (project of the run)
    generation: list[dict[str, Any]] = []
    if doc.manifest.spec.generation == "stage1":
        for unit in doc.units:
            safe = _safe(unit.unit_id)
            recorded = LifecycleContext.model_validate(
                json.loads((export / "runs" / f"{safe}.json").read_text())["lco"]
            )
            recording = (export / "recordings" / f"{safe}.json").read_bytes()
            with tempfile.TemporaryDirectory(prefix="mal-replay-fx-") as fx:
                fixtures = restore_fixtures(recording, Path(fx))
                cond = Condition.model_validate(
                    conditions[unit.condition_id].model_dump() | {"provider": "fake", "model": "fake-model"}
                )
                unit_settings = settings_for_condition(settings, cond, None, str(fixtures))
                copilots, _ = engine.copilots(unit_settings)
                tag = EvalTag(
                    experiment_id=exp_id,
                    case_id=unit.case_id,
                    condition_id=unit.condition_id,
                    repetition=unit.repetition,
                    unit_id=unit.unit_id,
                )
                run_id, outcome = engine._stage1(copilots, engine.cases.get(unit.case_id), cond, tag)
            before, after = final_hashes(recorded), final_hashes(engine.repo.get_run(run_id))
            generation.append(
                {
                    "unit_id": unit.unit_id,
                    "outcome_recorded": unit.outcome,
                    "outcome_replayed": outcome,
                    "artifact_sha256_recorded": before,
                    "artifact_sha256_replayed": after,
                    "identical": before == after and unit.outcome == outcome,
                }
            )
            unit.run_id = run_id
            # scorers that read the recording (legacy_defects) need it in this store
            ref = blobs.put(f"eval-{exp_id}", None, recording, "application/json", "json")
            if ref.sha256 != unit.recording_sha256:
                raise SystemExit(f"{unit.unit_id}: recording does not match its sha256 in experiment.json")
            unit.recording_uri = ref.uri
    engine.store.put(doc)

    answers = _StoredAnswers(export, stored)
    original_client = judges_mod.JudgeCaller.client
    judges_mod.JudgeCaller.client = property(lambda self: answers.client(self.judge))  # type: ignore[assignment]
    _wrap_scorers()
    try:
        scorers = [s for s in doc.manifest.spec.scorers if s not in NOT_REPLAYABLE]
        new = [
            r.model_dump(mode="json") for r in score_experiment(engine, exp_id, scorers=scorers, force=True)
        ]
    finally:
        judges_mod.JudgeCaller.client = original_client  # type: ignore[method-assign]

    def key(r: dict[str, Any]) -> tuple[str, str, str, str]:
        return (r["unit_id"], r["artefact"], r["scorer"], r.get("judge") or "")

    old_by = {key(r): r for r in stored if r["scorer"] not in NOT_REPLAYABLE}
    new_by = {key(r): r for r in new}
    differing = sorted(
        "|".join(k) for k in old_by.keys() & new_by.keys() if _comparable(old_by[k]) != _comparable(new_by[k])
    )
    calls = [a for r in new for a in r.get("raw_answers", [])]
    return {
        "experiment_id": exp_id,
        "manifest_hash": doc.manifest.hash,
        "generation_units": len(generation),
        "generation_identical": sum(g["identical"] for g in generation),
        "generation": generation,
        "score_records_stored": len(old_by),
        "score_records_replayed": len(new_by),
        "score_records_identical": len(old_by.keys() & new_by.keys()) - len(differing),
        "score_records_missing": sorted("|".join(k) for k in old_by.keys() - new_by.keys()),
        "score_records_extra": sorted("|".join(k) for k in new_by.keys() - old_by.keys()),
        "score_records_differing": differing,
        "judge_calls_replayed": len(calls),
        # stored judge answers that no replayed record references (a cache hit still references its answer)
        "judge_answers_unused": sum(len(v) for v in answers.calls.values())
        - sum(len(r.get("raw_answers", [])) for r in new if r.get("judge") not in (None, "majority")),
        "skipped_scorers": sorted(NOT_REPLAYABLE & set(doc.manifest.spec.scorers)),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("export", type=Path, help="unpacked export folder (contains experiment.json)")
    parser.add_argument("--malc", default=None, help="path to the reference malc binary (as in the run)")
    parser.add_argument("--json", type=Path, default=None, help="write the full result to this file")
    args = parser.parse_args()
    result = replay(args.export, args.malc)
    if args.json:
        args.json.write_text(json.dumps(result, indent=1, sort_keys=True))
    summary = {k: v for k, v in result.items() if k != "generation"}
    print(json.dumps(summary, indent=1, sort_keys=True))
    ok = (
        result["generation_identical"] == result["generation_units"]
        and not result["score_records_differing"]
        and not result["score_records_missing"]
        and not result["score_records_extra"]
    )
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
