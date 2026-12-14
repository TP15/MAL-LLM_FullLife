"""ExPerT scorer for the MITRE technique cases (FR-22).

Prompts 3a - 3d are used verbatim (``eval/prompts/expert``); the scorer only fills the placeholders and asks
for a structured answer. 3a extracts aspects of the reference and of the generated language, 3b matches
them, 3c / 3d rate content and style alignment of the matched evidence - once over all matched evidence
(``combined``, default, as in ER 2025, D-066) or per matched pair (``per_pair``, FR-22), see
``MALC_EVAL_EXPERT_ALIGNMENT``.

Counting (D-043): ``matched`` = number of matched pairs whose IDs exist (pairs as reported, a generated
aspect may match several reference aspects, as in ER 2025); ``reference_only`` / ``generated_only`` =
aspects of list A / B that occur in no valid pair. The counts reported by the judge (its unmatched lists)
are stored as ``*_reported`` next to them. Precision, recall, F1 and the level medians are code.

Decisions for the agreement (FR-24) must be comparable across judges, but every judge extracts its own
aspects. The unit of the ``aspect_matched`` decision is therefore a line of the reference language: covered
(true) when the evidence of a matched reference aspect contains the line.
"""

from __future__ import annotations

import json
from typing import Any

from mal_copilot.config import Settings
from mal_copilot.evaluation.cases import Case
from mal_copilot.evaluation.judges import AspectList, ContentAlignment, MatchResult, StyleAlignment
from mal_copilot.evaluation.metrics import median_level, normalise_level, prf
from mal_copilot.evaluation.models import Decision
from mal_copilot.evaluation.scorers.base import JudgeSession, ScoreOutput, Scorer, ScoringEnv, Target

REFERENCE = "reference_language"
SYSTEM = "You are an expert evaluator of MAL languages. Answer with the requested JSON structure only."
TECHNIQUE = "[MITRE_TECHNIQUE_ID_AND_NAME]"
#: Prior for the dry run when no ER 2025 count exists: matched pairs per artefact.
PRIOR_PAIRS = 40


def _fill(template: str, **values: str) -> str:
    for key, value in values.items():
        template = template.replace(key, value)
    return template


def reference_lines(source: str) -> list[tuple[int, str]]:
    out = []
    for i, line in enumerate(source.splitlines(), 1):
        text = line.strip()
        if text and not text.startswith("//") and text not in ("{", "}"):
            out.append((i, " ".join(text.split())))
    return out


class ExpertScorer(Scorer):
    name = "expert"
    judged = True

    def applies(self, target: Target) -> bool:
        return target.case.spec.kind == "stage1_reference" and target.case.has_reference(REFERENCE)

    def judge_calls(self, case: Case, settings: Settings) -> int:
        pairs = PRIOR_PAIRS
        er = next((t for t in case_er(case)), None)
        if er is not None:
            pairs = int(er.get("matched", PRIOR_PAIRS))
        alignment = 2 * pairs if settings.eval_expert_alignment == "per_pair" else 2
        return 3 + alignment  # 3a reference (cached after the first artefact) + 3a generated + 3b

    def score(self, target: Target, env: ScoringEnv, judge: JudgeSession | None) -> ScoreOutput:
        assert judge is not None and target.case.spec.technique is not None
        out = judge.out
        if not target.source:
            out.values = {"produced": False}
            return out
        technique = target.case.spec.technique.label()
        reference = target.case.reference_text(REFERENCE)
        p3a = env.prompt("expert/3a.txt")
        aspects_a = judge.ask(
            SYSTEM,
            _fill(p3a, **{TECHNIQUE: technique, "[MAL_CODE_TO_ANALYZE_HERE]": reference}),
            AspectList,
            "3a_reference",
        ).aspects
        aspects_b = judge.ask(
            SYSTEM,
            _fill(p3a, **{TECHNIQUE: technique, "[MAL_CODE_TO_ANALYZE_HERE]": target.source}),
            AspectList,
            "3a_generated",
        ).aspects
        list_a = [{"id": f"A_{i}"} | a.model_dump() for i, a in enumerate(aspects_a)]
        list_b = [{"id": f"B_{i}"} | b.model_dump() for i, b in enumerate(aspects_b)]
        prompt_3b = _fill(
            env.prompt("expert/3b.txt"),
            **{
                TECHNIQUE: technique,
                "[REFERENCE_MAL_ASPECTS_JSON_HERE]": json.dumps(list_a, indent=1, ensure_ascii=False),
                "[GENERATED_MAL_ASPECTS_JSON_HERE]": json.dumps(list_b, indent=1, ensure_ascii=False),
            },
        )
        match = judge.ask(SYSTEM, prompt_3b, MatchResult, "3b")
        by_a = {a["id"]: a for a in list_a}
        by_b = {b["id"]: b for b in list_b}
        pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
        seen: set[tuple[str, str]] = set()
        for p in match.matched_pairs:
            key = (p.reference_aspect_id, p.generated_aspect_id)
            if key in seen or key[0] not in by_a or key[1] not in by_b:
                continue
            seen.add(key)
            pairs.append((by_a[key[0]], by_b[key[1]]))
        matched_a = {a["id"] for a, _ in pairs}
        matched_b = {b["id"] for _, b in pairs}
        matched = len(pairs)
        ref_only = len(list_a) - len(matched_a)
        gen_only = len(list_b) - len(matched_b)
        metrics = prf(matched, ref_only, gen_only)
        content, style = self._alignment(env, judge, technique, pairs)
        reported = prf(len(match.matched_pairs), len(match.unmatched_list_a), len(match.unmatched_list_b))
        out.values = {
            "aspects_reference": len(list_a),
            "aspects_generated": len(list_b),
            "matched": matched,
            "reference_only": ref_only,
            "generated_only": gen_only,
            "precision": round(metrics.precision, 6),
            "recall": round(metrics.recall, 6),
            "f1": round(metrics.f1, 6),
            "content": median_level(content),
            "style": median_level(style),
            "alignment_mode": env.settings.eval_expert_alignment,
            "matched_reported": len(match.matched_pairs),
            "reference_only_reported": len(match.unmatched_list_a),
            "generated_only_reported": len(match.unmatched_list_b),
            "f1_reported": round(reported.f1, 6),
        }
        evidence = [" ".join(a["evidence_code"].split()) for a, _ in pairs]
        for line_no, text in reference_lines(reference):
            covered = any(text in ev for ev in evidence)
            out.decisions.append(Decision(type="aspect_matched", key=f"ref_line:{line_no}", value=covered))
        out.decisions.append(Decision(type="content_level", key="content", value=out.values["content"]))
        out.decisions.append(Decision(type="style_level", key="style", value=out.values["style"]))
        return out

    def _alignment(
        self,
        env: ScoringEnv,
        judge: JudgeSession,
        technique: str,
        pairs: list[tuple[dict[str, Any], dict[str, Any]]],
    ) -> tuple[list[str | None], list[str | None]]:
        if not pairs:
            return [], []
        if env.settings.eval_expert_alignment == "combined":
            groups = [
                (
                    "all",
                    "\n".join(a["evidence_code"] for a, _ in pairs),
                    "\n".join(b["evidence_code"] for _, b in pairs),
                )
            ]
        else:
            groups = [(f"{a['id']}~{b['id']}", a["evidence_code"], b["evidence_code"]) for a, b in pairs]
        content: list[str | None] = []
        style: list[str | None] = []
        p3c, p3d = env.prompt("expert/3c.txt"), env.prompt("expert/3d.txt")
        for label, ref, gen in groups:
            fill = {
                TECHNIQUE: technique,
                "[REFERENCE_EVIDENCE_CODE_HERE]": ref,
                "[GENERATED_EVIDENCE_CODE_HERE]": gen,
            }
            c = judge.ask(SYSTEM, _fill(p3c, **fill), ContentAlignment, f"3c:{label}")
            s = judge.ask(SYSTEM, _fill(p3d, **fill), StyleAlignment, f"3d:{label}")
            content.append(normalise_level(c.content_alignment_score))
            style.append(normalise_level(s.style_alignment_score))
        return content, style


def case_er(case: Case) -> list[dict[str, Any]]:
    path = case.root.parent / "er2025_reference.json"
    if not path.exists():
        return []
    techniques = json.loads(path.read_text(encoding="utf-8")).get("table2", {}).get("techniques", [])
    return [t for t in techniques if t.get("case_id") == case.id]
