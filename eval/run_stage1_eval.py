"""Stage-1 evaluation: regression against the original MAL-LLM and provider comparison (WP3 M9).

For every input scenario in ``eval/regression/inputs/*.md`` the script runs stage 1 ``N`` times per
provider and records, per run:

* ``first_attempt_ok``  - the first generated language compiled without repair,
* ``final_ok`` / ``attempts`` - compiled after the validator-driven repair loop and how many attempts,
* element counts (assets, attack steps, defenses, associations) of the final language,
* ``jaccard_vs_original`` - Jaccard similarity of the qualified element sets with the original
  MAL-LLM output ``eval/regression/originals/<name>.mal`` (if present),
* input/output tokens, number of LLM calls and wall-clock latency (from the token ledger).

Results are written to ``eval/regression/results.csv`` and summarised in ``report.md``.
All runs use real providers (cost!). Example::

    uv run python eval/run_stage1_eval.py --providers gemini anthropic openai --repeats 3
    uv run python eval/run_stage1_eval.py --providers anthropic --strategy full   # ablation D-008
"""

from __future__ import annotations

import argparse
import csv
import statistics
import time
from pathlib import Path

from mal_copilot.config import Settings
from mal_copilot.lco.models import ArtifactKind, StageId
from mal_copilot.pipeline import build_copilots
from mal_copilot.stages.common.language import LanguageView

ROOT = Path(__file__).resolve().parent / "regression"


def element_counts(elements: set[str]) -> dict[str, int]:
    return {
        "assets": sum(1 for e in elements if "." not in e and not e.startswith("assoc:")),
        "attack_steps": sum(1 for e in elements if "." in e and ".#" not in e),
        "defenses": sum(1 for e in elements if ".#" in e),
        "associations": sum(1 for e in elements if e.startswith("assoc:")),
    }


def jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a | b else 1.0


def run_once(provider: str, strategy: str, prompt: str, original: set[str] | None, data_dir: Path) -> dict:
    settings = Settings(
        storage_backend="local",
        local_data_dir=str(data_dir),
        llm_provider=provider,  # type: ignore[arg-type]
        retry_strategy=strategy,
    )  # type: ignore[arg-type]
    copilots = build_copilots(settings)
    started = time.perf_counter()
    result = copilots.dsl.generate(prompt, actor="evaluation")
    elapsed = time.perf_counter() - started
    lco = copilots.repo.get_run(result.run_id)
    sources = sorted((a for a in lco.artifacts if a.kind == ArtifactKind.MAL_SOURCE), key=lambda a: a.version)
    first_ok = bool(sources and sources[0].validation and sources[0].validation.passed)
    elements: set[str] = set()
    if result.passed:
        final = copilots.blobs.get(sources[-1].blob_uri, sources[-1].sha256).decode("utf-8")
        elements = LanguageView.from_source(final).elements()
    ledger = [e for e in lco.token_ledger if e.stage == StageId.DSL]
    row = {
        "provider": provider,
        "strategy": strategy,
        "run_id": result.run_id,
        "first_attempt_ok": first_ok,
        "final_ok": result.passed,
        "attempts": result.attempts,
        **element_counts(elements),
        "jaccard_vs_original": round(jaccard(elements, original), 3) if original and elements else "",
        "llm_calls": len(ledger),
        "input_tokens": sum(e.input_tokens for e in ledger),
        "output_tokens": sum(e.output_tokens for e in ledger),
        "latency_s": round(elapsed, 1),
        "models": " ".join(sorted({e.model for e in ledger})),
    }
    return row


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--providers", nargs="+", default=["gemini"])
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--strategy", choices=["patch", "full"], default="patch")
    args = parser.parse_args()

    inputs = sorted((ROOT / "inputs").glob("*.md"))
    if not inputs:
        raise SystemExit(f"no inputs in {ROOT / 'inputs'} - add the ER2025 scenarios first (see README.md)")
    rows = []
    for path in inputs:
        original_path = ROOT / "originals" / f"{path.stem}.mal"
        original = None
        if original_path.exists():
            original = LanguageView.from_source(original_path.read_text()).elements()
        for provider in args.providers:
            for i in range(args.repeats):
                print(f"{path.stem} / {provider} / run {i + 1}", flush=True)
                row = run_once(provider, args.strategy, path.read_text(), original, ROOT / ".data")
                rows.append({"input": path.stem, "repeat": i + 1, **row})

    with (ROOT / "results.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    lines = [
        "# Stage-1 evaluation",
        "",
        f"Strategy: `{args.strategy}`, repeats: {args.repeats}",
        "",
        "| Provider | Runs | First-attempt compile | Final compile | Mean attempts | Mean Jaccard | "
        "Mean output tokens | Mean latency (s) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for provider in args.providers:
        subset = [r for r in rows if r["provider"] == provider]
        jac = [r["jaccard_vs_original"] for r in subset if r["jaccard_vs_original"] != ""]
        cells = [
            provider,
            str(len(subset)),
            f"{sum(r['first_attempt_ok'] for r in subset) / len(subset):.0%}",
            f"{sum(r['final_ok'] for r in subset) / len(subset):.0%}",
            f"{statistics.fmean(r['attempts'] for r in subset):.2f}",
            f"{statistics.fmean(jac):.3f}" if jac else "n/a",
            f"{statistics.fmean(r['output_tokens'] for r in subset):.0f}",
            f"{statistics.fmean(r['latency_s'] for r in subset):.1f}",
        ]
        lines.append("| " + " | ".join(cells) + " |")
    (ROOT / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"written {ROOT / 'results.csv'} and {ROOT / 'report.md'}")


if __name__ == "__main__":
    main()
