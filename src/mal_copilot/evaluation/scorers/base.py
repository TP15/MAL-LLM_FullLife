"""Common types of the scorers (FR-19 - FR-26).

A scorer is a pure function over one :class:`Target` (a stored artefact plus, for generated units, its
run) and, for judged scorers, one judge. It returns a :class:`ScoreOutput`; :mod:`..scoring` turns it into
a :class:`ScoreRecord`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar, TypeVar

from pydantic import BaseModel

from mal_copilot.config import Settings
from mal_copilot.evaluation.cases import Case
from mal_copilot.evaluation.judges import JudgeCaller
from mal_copilot.evaluation.models import Decision, JudgeUsage, Unit
from mal_copilot.lco.models import ArtifactKind, LifecycleContext, StageArtifact, StageId
from mal_copilot.storage.base import BlobStore

T = TypeVar("T", bound=BaseModel)
Value = float | int | str | bool | None


@dataclass
class Target:
    """What is scored: a generated language (with its run) or a stored reference artefact."""

    experiment_id: str
    unit: Unit
    case: Case
    artefact: str  # "language" for generated units, else the reference name (e.g. "mal_llm")
    source: str | None  # the .mal text (None: no language was produced)
    run: LifecycleContext | None = None
    generator_family: str | None = None
    seeds: int = 20  # Q10: seeds per reference model

    def dsl_versions(self) -> list[StageArtifact]:
        if self.run is None:
            return []
        found = [
            a for a in self.run.artifacts if a.stage == StageId.DSL and a.kind == ArtifactKind.MAL_SOURCE
        ]
        return sorted(found, key=lambda a: a.version)


@dataclass
class ScoringEnv:
    settings: Settings
    blobs: BlobStore
    eval_dir: Path

    def prompt(self, relative: str) -> str:
        return (self.eval_dir / "prompts" / relative).read_text(encoding="utf-8")


@dataclass
class ScoreOutput:
    values: dict[str, Value] = field(default_factory=dict)
    decisions: list[Decision] = field(default_factory=list)
    raw_answers: list[dict[str, str]] = field(default_factory=list)
    usage: list[JudgeUsage] = field(default_factory=list)


class JudgeSession:
    """Calls one judge for one record and collects the raw-answer references and usage."""

    def __init__(self, caller: JudgeCaller, scorer: str, out: ScoreOutput) -> None:
        self.caller = caller
        self.scorer = scorer
        self.out = out

    def ask(self, system: str, prompt: str, schema: type[T], label: str) -> T:
        answer = self.caller.ask(self.scorer, system, prompt, schema, call=len(self.out.raw_answers) + 1)
        entry = {"call": label, "uri": answer.blob_uri, "sha256": answer.sha256}
        if answer.call_uri and answer.call_sha256:
            entry |= {"call_uri": answer.call_uri, "call_sha256": answer.call_sha256}
        self.out.raw_answers.append(entry)
        self.out.usage.append(answer.usage)
        value: T = answer.value
        return value


class Scorer:
    name: ClassVar[str]
    judged: ClassVar[bool] = False

    def applies(self, target: Target) -> bool:
        return True

    def score(self, target: Target, env: ScoringEnv, judge: JudgeSession | None) -> ScoreOutput:
        raise NotImplementedError

    def judge_calls(self, case: Case, settings: Settings) -> int:
        """Estimated judge calls per artefact and judge (dry run, FR-14)."""
        return 0

    def combine(self, case: Case, outputs: dict[str, ScoreOutput]) -> ScoreOutput | None:
        """Cross-judge record (``judge="majority"``), or ``None``."""
        return None


def as_value(x: Any) -> Value:
    return x if isinstance(x, (float, int, str, bool)) or x is None else str(x)
