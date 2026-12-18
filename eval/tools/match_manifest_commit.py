"""Find the commits whose code matches the prompt hashes of an experiment manifest (D-082).

An experiment created by an image built without ``GIT_COMMIT`` has ``commit: null`` in its manifest. Its
``prompt_hashes`` still fix every prompt that can shape a result (FR-16). This tool compares them with each
commit of a revision range and lists the commits that match all of them, so the commit can be recorded as
*reconstructed* instead of unknown. Deterministic: only ``git show`` and sha256, no model call.

The hash ``baseline/mal_llm_2025`` covers the legacy system prompt plus the JSON schema built from
``evaluation/baseline_legacy.py``; it is computed for the current checkout and taken as valid for a commit
whose copies of both files are byte-identical to the checkout.

What the hashes do not cover (the evaluation code: transpiler, role fix, scorers) is reported per commit
as the list of files under ``src/mal_copilot/evaluation/`` that differ from the first matching commit.

Usage::

    uv run python eval/tools/match_manifest_commit.py manifest.json [--range origin/main] [--json]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
PKG = "src/mal_copilot"
BASELINE_KEY = "baseline/mal_llm_2025"
BASELINE_FILES = ("eval/baselines/mal_llm_2025/system_prompt.txt", f"{PKG}/evaluation/baseline_legacy.py")


def _git(*args: str) -> bytes | None:
    out = subprocess.run(["git", *args], cwd=REPO, capture_output=True, check=False)
    return out.stdout if out.returncode == 0 else None


def _blob(commit: str, path: str) -> bytes | None:
    return _git("show", f"{commit}:{path}")


def _path_of(key: str) -> str:
    """Repository path of a manifest key (``eval/prompts/...`` lives at the root, the rest in the package)."""
    return key if key.startswith("eval/") else f"{PKG}/{key}"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _checkout_baseline_hash() -> str:
    from mal_copilot.evaluation import baseline

    return baseline.prompt_hash(REPO / "eval")


def mismatches(commit: str, hashes: dict[str, str], baseline_hash: str | None = None) -> list[str]:
    """Manifest keys whose file at ``commit`` is missing or has another hash."""
    bad = []
    for key, expected in sorted(hashes.items()):
        if key == BASELINE_KEY:
            same_files = all(_blob(commit, p) == (REPO / p).read_bytes() for p in BASELINE_FILES)
            if not same_files or (baseline_hash or _checkout_baseline_hash()) != expected:
                bad.append(key)
            continue
        data = _blob(commit, _path_of(key))
        if data is None or _sha(data) != expected:
            bad.append(key)
    return bad


def evaluation_diff(first: str, commit: str) -> list[str]:
    out = _git("diff", "--name-only", first, commit, "--", f"{PKG}/evaluation")
    return [line for line in (out or b"").decode().splitlines() if line]


def match(manifest: dict[str, Any], rev_range: str) -> dict[str, Any]:
    hashes: dict[str, str] = manifest["prompt_hashes"]
    log = (_git("log", "--reverse", "--format=%H %ad %s", "--date=short", rev_range) or b"").decode()
    baseline_hash = _checkout_baseline_hash() if BASELINE_KEY in hashes else None
    rows = []
    for line in log.splitlines():
        sha, date, subject = line.split(" ", 2)
        bad = mismatches(sha, hashes, baseline_hash)
        rows.append({"commit": sha, "date": date, "subject": subject, "mismatches": bad})
    matching = [r for r in rows if not r["mismatches"]]
    if matching:
        first = matching[0]["commit"]
        for r in matching:
            r["evaluation_changes_since_first_match"] = evaluation_diff(first, r["commit"])
    return {
        "experiment_id": manifest.get("experiment_id"),
        "manifest_commit": manifest.get("commit"),
        "hashed_files": len(hashes),
        "range": rev_range,
        "matching": matching,
        "checked": len(rows),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--range", default="origin/main", help="git revision range (default: origin/main)")
    parser.add_argument("--json", action="store_true", help="print the full result as JSON")
    args = parser.parse_args()
    result = match(json.loads(args.manifest.read_text()), args.range)
    if args.json:
        print(json.dumps(result, indent=1))
        return
    print(
        f"{result['experiment_id']}: {len(result['matching'])} of {result['checked']} commits match all "
        f"{result['hashed_files']} hashes"
    )
    for r in result["matching"]:
        changed = r["evaluation_changes_since_first_match"]
        note = f"; evaluation code changed: {', '.join(changed)}" if changed else ""
        print(f"  {r['commit'][:12]} {r['date']} {r['subject'][:70]}{note}")


if __name__ == "__main__":
    main()
