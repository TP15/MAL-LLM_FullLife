"""Provenance and cost helpers of the experiment engine (FR-14, FR-16, D-048).

* :data:`WORKER_ID` and :func:`_dead_on_this_host` - identity of the process that runs an experiment, to
  detect a vanished worker after a restart;
* :func:`git_commit` and :func:`prompt_hashes` - what the manifest records about code and prompts;
* :func:`price` and :func:`ledger_cost` - costs from ``MALC_EVAL_PRICES``.

Note on running experiments in the web service: units run in threads of the instance that started them.
A Cloud Run service must therefore keep that instance alive while an experiment runs (one instance with
CPU always allocated, see ``docs/deployment_gcp.md``); a vanished worker is detected and the experiment is
marked interrupted, and Start resumes the remaining units.
"""

from __future__ import annotations

import hashlib
import os
import socket
import subprocess
import uuid
from pathlib import Path

from mal_copilot.config import Settings
from mal_copilot.evaluation import baseline
from mal_copilot.lco.models import TokenLedgerEntry

SRC = Path(__file__).resolve().parents[1]
#: Identity of this process; stored in a running experiment to detect a vanished worker (D-048).
WORKER_ID = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"


def _dead_on_this_host(worker: str) -> bool:
    """The worker ran on this host and its process is gone (a restarted server; in a container the new
    process may even get the same pid, then only the random part differs)."""
    host, _, rest = worker.partition(":")
    pid_text = rest.partition(":")[0]
    if host != socket.gethostname() or not pid_text.isdigit():
        return False
    pid = int(pid_text)
    if pid == os.getpid():
        return True  # same pid, other random id: an earlier process of this host
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False  # exists, owned by someone else
    return False


def git_commit() -> str | None:
    env = os.environ.get("MALC_GIT_COMMIT")
    if env:
        return env
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=SRC, capture_output=True, text=True, timeout=5, check=True
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


def sha256_text(data: str | bytes) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def prompt_hashes(eval_dir: Path) -> dict[str, str]:
    """Hashes of every prompt that can shape an evaluation result (FR-16)."""
    files = sorted(SRC.glob("stages/**/*.py")) + [SRC / "lco" / "digest.py"]
    hashes = {str(p.relative_to(SRC)): sha256_text(p.read_bytes()) for p in files}
    hashes["baseline/mal_llm_2025"] = baseline.prompt_hash(eval_dir)
    for path in sorted((eval_dir / "prompts").rglob("*.txt")):
        hashes[f"eval/prompts/{path.relative_to(eval_dir / 'prompts')}"] = sha256_text(path.read_bytes())
    return hashes


def price(settings: Settings, model: str, input_tokens: int, output_tokens: int) -> float | None:
    rate = settings.eval_prices.get(model)
    if not rate or len(rate) != 2:
        return None
    return (input_tokens * rate[0] + output_tokens * rate[1]) / 1_000_000


def ledger_cost(settings: Settings, ledger: list[TokenLedgerEntry]) -> float | None:
    costs = [price(settings, e.model, e.input_tokens, e.output_tokens) for e in ledger]
    return None if any(c is None for c in costs) else sum(c for c in costs if c is not None)
