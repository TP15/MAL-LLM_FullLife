"""LLM judges (FR-21 - FR-24, D-043).

A judge is an LLM provider used only for scoring. Each judged scorer runs with every judge of the
experiment; results are stored per (generator, judge). Judges run at temperature 0 and every raw
answer is stored as a content-addressed blob, indexed by a hash of (judge model, prompt, schema), so
scores can be recomputed later without new calls (NFR-2).

``fake-a`` / ``fake-b`` / ``fake-c`` are deterministic offline judges for tests and the offline demo:
they answer from simple string rules (three slightly different rules, so that agreement is not
trivially perfect). Their scores say nothing about any language.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, TypeVar

from pydantic import BaseModel, Field, SecretStr

from mal_copilot.config import DEFAULT_MODELS, Settings
from mal_copilot.evaluation.conditions import key_update
from mal_copilot.evaluation.models import JudgeUsage
from mal_copilot.evaluation.store import EvalStore
from mal_copilot.llm.base import (
    CallContext,
    ImageInput,
    LLMClient,
    LLMUsage,
    StructuredResult,
    TextResult,
    parse_structured,
)
from mal_copilot.llm.call_record import build_record, put_record
from mal_copilot.llm.factory import build_provider
from mal_copilot.storage.base import BlobRef, BlobStore

T = TypeVar("T", bound=BaseModel)
FAKE_JUDGES = ("fake-a", "fake-b", "fake-c")


def judge_provider(judge: str) -> str:
    return "fake" if judge.startswith("fake") else judge


def judge_family(judge: str) -> str:
    """Model family of a judge (the homologous-bias comparison is per family, FR-23)."""
    return judge


def judge_model(settings: Settings, judge: str) -> str:
    if judge.startswith("fake"):
        return f"{judge}-judge"
    return settings.eval_judge_models.get(judge) or DEFAULT_MODELS[judge][0]


def judge_temperature(settings: Settings, judge: str) -> float | None:
    """Temperature of one judge: its override if configured (D-067), else the common judge temperature."""
    if judge in settings.eval_judge_temperatures:
        return settings.eval_judge_temperatures[judge]
    return settings.eval_judge_temperature


# ---- structured answers ------------------------------------------------------------------------------


class RequirementVerdict(BaseModel):
    requirement_id: str
    present: bool
    evidence_quote: str
    identifier: str


class RequirementsAnswer(BaseModel):
    verdicts: list[RequirementVerdict]


class Aspect(BaseModel):
    aspect_description: str
    evidence_code: str


class AspectList(BaseModel):
    aspects: list[Aspect]


class MatchedPair(BaseModel):
    reference_aspect_id: str
    generated_aspect_id: str
    match_reason: str
    confidence_score: float


class MatchResult(BaseModel):
    matched_pairs: list[MatchedPair]
    unmatched_list_a: list[str] = Field(default_factory=list)
    unmatched_list_b: list[str] = Field(default_factory=list)


class ContentAlignment(BaseModel):
    content_alignment_score: str
    justification: str


class StyleAlignment(BaseModel):
    style_alignment_score: str
    justification: str


# ---- calling a judge -------------------------------------------------------------------------------


@dataclass
class JudgeAnswer:
    value: Any
    raw: str
    usage: JudgeUsage
    blob_uri: str
    sha256: str
    #: the whole call (system prompt, prompt, schema, answer) for the prompt viewer (D-050)
    call_uri: str | None = None
    call_sha256: str | None = None


class JudgeCaller:
    """Calls one judge, with the stored raw answers as cache (no second call for the same prompt)."""

    def __init__(
        self,
        settings: Settings,
        judge: str,
        store: EvalStore,
        blobs: BlobStore,
        experiment_id: str,
        keys: dict[str, SecretStr] | None = None,
        client: LLMClient | None = None,
        offline: bool = False,
    ) -> None:
        self.judge = judge
        self.model = judge_model(settings, judge)
        self.temperature = judge_temperature(settings, judge)
        self.store = store
        self.blobs = blobs
        self.experiment_id = experiment_id
        self.offline = offline  # True: only stored answers (recompute scores without calls)
        self._client = client
        self._settings = settings
        self._keys = keys or {}
        self._lock = threading.Lock()

    @property
    def client(self) -> LLMClient:
        with self._lock:
            if self._client is None:
                if self.judge.startswith("fake"):
                    self._client = FakeJudgeClient(self.judge)
                else:
                    settings = self._settings.model_copy(
                        update={
                            "llm_provider": self.judge,
                            "model_main": self.model,
                            "temperature": self.temperature,
                            "record_fixtures_dir": None,
                        }
                        | key_update(self.judge, self._keys.get(self.judge))
                    )
                    self._client = build_provider(settings)
            return self._client

    def key(self, system: str, prompt: str, schema: type[BaseModel]) -> str:
        body = json.dumps([self.model, self.temperature, system, prompt, schema.__name__])
        return hashlib.sha256(body.encode()).hexdigest()

    def ask(self, scorer: str, system: str, prompt: str, schema: type[T], call: int = 1) -> JudgeAnswer:
        call_no = call
        key = self.key(system, prompt, schema)
        purpose = f"eval_judge_{scorer}"
        cached = self.store.get_answer(key)
        if cached is not None:
            entry = json.loads(cached)
            raw = self.blobs.get(entry["uri"], entry["sha256"]).decode("utf-8")
            usage = JudgeUsage(
                purpose=purpose,
                provider=judge_provider(self.judge),
                model=self.model,
                input_tokens=0,
                output_tokens=0,
                latency_ms=0,
                cached=True,
            )
            rec = self._call_record(purpose, call_no, system, prompt, schema, raw)
            value = parse_structured(raw, schema)
            return JudgeAnswer(value, raw, usage, entry["uri"], entry["sha256"], rec.uri, rec.sha256)
        if self.offline:
            raise LookupError(f"no stored answer of {self.judge} for this prompt (offline recompute)")
        result = self.client.generate_structured(
            system=system,
            prompt=prompt,
            schema=schema,
            ctx=CallContext(None, None, purpose, call),
            model=self.model,
            temperature=self.temperature,
        )
        ref = self.blobs.put(
            f"eval-{self.experiment_id}", None, result.raw_text.encode(), "application/json", "json"
        )
        self.store.put_answer(key, json.dumps({"uri": ref.uri, "sha256": ref.sha256}))
        u = result.usage
        usage = JudgeUsage(
            purpose=purpose,
            provider=u.provider,
            model=u.model,
            input_tokens=u.input_tokens,
            output_tokens=u.output_tokens,
            latency_ms=u.latency_ms,
        )
        rec = self._call_record(purpose, call_no, system, prompt, schema, result.raw_text)
        return JudgeAnswer(result.value, result.raw_text, usage, ref.uri, ref.sha256, rec.uri, rec.sha256)

    def _call_record(
        self, purpose: str, call: int, system: str, prompt: str, schema: type[BaseModel], raw: str
    ) -> BlobRef:
        record = build_record(
            provider=judge_provider(self.judge),
            ctx=CallContext(None, None, purpose, call),
            kwargs={
                "system": system,
                "prompt": prompt,
                "schema": schema,
                "model": self.model,
                "temperature": self.temperature,
            },
            response=raw,
            error=None,
        )
        return put_record(self.blobs, f"eval-{self.experiment_id}", record)


# ---- offline judges ----------------------------------------------------------------------------------

_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_MAL_KEYWORDS = {
    "asset",
    "abstract",
    "extends",
    "category",
    "associations",
    "info",
    "include",
    "id",
    "version",
}


def _section(prompt: str, start: str, end: str | None = None) -> str:
    head = prompt.split(start, 1)[1] if start in prompt else ""
    return head.split(end, 1)[0] if end and end in head else head


def _idents(text: str) -> set[str]:
    return {w for w in _IDENT.findall(text) if w.lower() not in _MAL_KEYWORDS and len(w) > 2}


def _code_lines(code: str) -> list[str]:
    out = []
    for line in code.splitlines():
        text = line.strip()
        if (
            not text
            or text.startswith("//")
            or text in ("{", "}")
            or text.startswith("#id")
            or text.startswith("#version")
        ):
            continue
        out.append(text)
    return out


class FakeJudgeClient:
    """Deterministic offline judge. Variant ``a`` matches names case-insensitively, ``b`` also by a
    common 5-letter stem, ``c`` only exact names."""

    def __init__(self, judge: str) -> None:
        self.judge = judge
        self.variant = judge.rsplit("-", 1)[-1]
        self.provider = "fake"

    def _same(self, a: str, b: str) -> bool:
        if self.variant == "c":
            return a == b
        if a.lower() == b.lower():
            return True
        return self.variant == "b" and len(a) >= 5 and len(b) >= 5 and a[:5].lower() == b[:5].lower()

    def _requirements(self, prompt: str) -> dict[str, Any]:
        catalogue = json.loads(_section(prompt, "### CATALOGUE (JSON)\n", "\n### MAL LANGUAGE"))
        code = _section(prompt, "```mal\n", "\n```")
        lines = [ln for ln in code.splitlines() if ln.strip()]
        verdicts = []
        for req in catalogue:
            words = [w for w in _IDENT.findall(str(req["item"])) if len(w) > 3] or _IDENT.findall(
                str(req["item"])
            )
            hit = next(
                (ln for ln in lines for w in words for token in _IDENT.findall(ln) if self._same(token, w)),
                None,
            )
            verdicts.append(
                {
                    "requirement_id": req["id"],
                    "present": hit is not None,
                    "evidence_quote": (hit or "").strip(),
                    "identifier": words[0] if hit and words else "",
                }
            )
        return {"verdicts": verdicts}

    def _aspects(self, prompt: str) -> dict[str, Any]:
        code = prompt.split("```mal\n", 1)[1] if "```mal\n" in prompt else ""
        aspects = []
        for line in _code_lines(code):
            names = sorted(_idents(line))
            if names:
                aspects.append({"aspect_description": f"Declaration of {names[0]}", "evidence_code": line})
        return {"aspects": aspects}

    def _match(self, prompt: str) -> dict[str, Any]:
        def array(after: str) -> list[dict[str, Any]]:
            text = prompt.split(after, 1)[1]
            data, _ = json.JSONDecoder().raw_decode(text[text.index("[") :])
            return list(data)

        a, b = array("List A (Reference MAL Aspects)"), array("List B (Generated MAL Aspects)")
        used: set[str] = set()
        pairs = []
        for x in a:
            xs = _idents(x["evidence_code"])
            for y in b:
                if y["id"] in used:
                    continue
                if any(self._same(p, q) for p in xs for q in _idents(y["evidence_code"])):
                    pairs.append(
                        {
                            "reference_aspect_id": x["id"],
                            "generated_aspect_id": y["id"],
                            "match_reason": "shared element name",
                            "confidence_score": 0.8,
                        }
                    )
                    used.add(y["id"])
                    break
        matched_a = {p["reference_aspect_id"] for p in pairs}
        return {
            "matched_pairs": pairs,
            "unmatched_list_a": [x["id"] for x in a if x["id"] not in matched_a],
            "unmatched_list_b": [y["id"] for y in b if y["id"] not in used],
        }

    def _level(self, prompt: str, field: str) -> dict[str, Any]:
        ref = _idents(_section(prompt, "Reference Evidence", "Generated Evidence"))
        gen = _idents(_section(prompt, "Generated Evidence", "Evaluation"))
        overlap = len(ref & gen) / max(1, len(ref | gen))
        cut = {"a": (0.5, 0.2), "b": (0.4, 0.15), "c": (0.6, 0.3)}.get(self.variant, (0.5, 0.2))
        level = "High" if overlap >= cut[0] else "Medium" if overlap >= cut[1] else "Low"
        return {field: level, "justification": f"offline judge: name overlap {overlap:.2f}"}

    def generate_structured(
        self,
        *,
        system: str,
        prompt: str,
        schema: type[T],
        ctx: CallContext,
        model: str | None = None,
        temperature: float | None = None,
    ) -> StructuredResult[T]:
        handlers = {
            "RequirementsAnswer": self._requirements,
            "AspectList": self._aspects,
            "MatchResult": self._match,
            "ContentAlignment": lambda p: self._level(p, "content_alignment_score"),
            "StyleAlignment": lambda p: self._level(p, "style_alignment_score"),
        }
        raw = json.dumps(handlers[schema.__name__](prompt), ensure_ascii=False)
        usage = LLMUsage("fake", model or self.judge, len(system + prompt) // 4, len(raw) // 4, 0, 0)
        return StructuredResult(parse_structured(raw, schema), raw, usage)

    def generate_text(
        self,
        *,
        system: str,
        prompt: str,
        ctx: CallContext,
        model: str | None = None,
        temperature: float | None = None,
        images: Sequence[ImageInput] = (),
    ) -> TextResult:
        raise NotImplementedError("judges answer structured only")


# ---- judge matrix and agreement (FR-23, FR-24) -------------------------------------------------------

#: Decision types and their measurement level for Krippendorff's alpha.
DECISION_LEVELS = {
    "requirement_present": "nominal",
    "requirement_present_strict": "nominal",
    "aspect_matched": "nominal",
    "content_level": "ordinal",
    "style_level": "ordinal",
}
LEVEL_ORDER = ("LOW", "MEDIUM", "HIGH")


@dataclass
class MatrixValue:
    """Headline = mean over the judges of other families; self = the generator's own family (FR-23)."""

    headline: float | None
    self_judged: float | None
    homologous_bias: float | None
    per_judge: dict[str, float | None]


def matrix_value(per_judge: dict[str, float | None], generator_family: str | None) -> MatrixValue:
    others = [v for j, v in per_judge.items() if judge_family(j) != generator_family and v is not None]
    own = [v for j, v in per_judge.items() if judge_family(j) == generator_family and v is not None]
    headline = sum(others) / len(others) if others else None
    self_value = own[0] if own else None
    bias = self_value - headline if self_value is not None and headline is not None else None
    return MatrixValue(headline, self_value, bias, per_judge)


def agreement(records: Sequence[Any]) -> dict[str, dict[str, Any]]:
    """Krippendorff's alpha per decision type over the judges, plus ``uncertain`` counts (FR-24).

    ``records`` are :class:`ScoreRecord`s of one experiment; the cross-judge records (``majority``) and
    records without a judge are ignored.
    """
    from mal_copilot.evaluation.metrics import krippendorff_alpha, majority

    table: dict[str, dict[tuple[str, str, str], dict[str, Any]]] = {}
    judges: set[str] = set()
    for r in records:
        if r.judge in (None, "majority") or r.error:
            continue
        for d in r.decisions:
            if d.type in DECISION_LEVELS:
                judges.add(r.judge)  # only judges that gave at least one answer (D-067)
                table.setdefault(d.type, {}).setdefault((r.unit_id, r.artefact, d.key), {})[r.judge] = d.value
    ordered = sorted(judges)
    result: dict[str, dict[str, Any]] = {}
    for kind, units in sorted(table.items()):
        rows = [[unit.get(j) for j in ordered] for unit in units.values()]
        level = DECISION_LEVELS[kind]
        alpha = krippendorff_alpha(rows, level, LEVEL_ORDER if level == "ordinal" else ())
        uncertain = [key for key, unit in units.items() if majority([unit.get(j) for j in ordered]) is None]
        result[kind] = {
            "level": level,
            "alpha": alpha,
            "decisions": len(rows),
            "uncertain": len(uncertain),
            "uncertain_keys": [list(k) for k in sorted(uncertain)[:200]],
            "judges": ordered,
        }
    return result
