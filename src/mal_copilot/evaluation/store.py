"""Storage of evaluation documents (FR-27).

One JSON document per experiment (``eval_experiments/<id>.json``) and one per score record
(``eval_scores/<experiment>/<record>.json``); artefacts, recordings and raw judge answers are
content-addressed blobs of the normal blob store (D-015) under the pseudo run ``eval-<experiment>``.
"""

from __future__ import annotations

import builtins
import threading
from pathlib import Path
from typing import Any, Protocol

from mal_copilot.config import Settings
from mal_copilot.evaluation.models import ExperimentDoc, ScoreRecord


class KeyValueStore(Protocol):
    def read(self, key: str) -> str | None: ...
    def write(self, key: str, text: str) -> None: ...
    def list(self, prefix: str) -> list[str]: ...


class MemoryKV:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}
        self._lock = threading.Lock()

    def read(self, key: str) -> str | None:
        return self.data.get(key)

    def write(self, key: str, text: str) -> None:
        with self._lock:
            self.data[key] = text

    def list(self, prefix: str) -> list[str]:
        return sorted(k for k in self.data if k.startswith(prefix))


class LocalKV:
    def __init__(self, root: Path) -> None:
        self.root = root
        self._lock = threading.Lock()

    def read(self, key: str) -> str | None:
        path = self.root / key
        return path.read_text(encoding="utf-8") if path.exists() else None

    def write(self, key: str, text: str) -> None:
        path = self.root / key
        with self._lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_text(text, encoding="utf-8")
            tmp.replace(path)

    def list(self, prefix: str) -> list[str]:
        base = self.root / prefix
        folder = base if base.is_dir() else base.parent
        if not folder.exists():
            return []
        keys = (str(p.relative_to(self.root)) for p in folder.rglob("*.json"))
        return sorted(k for k in keys if k.startswith(prefix))


class GCSKV:  # pragma: no cover - needs Cloud Storage
    def __init__(self, bucket: str, prefix: str) -> None:
        from google.cloud import storage

        self.bucket = storage.Client().bucket(bucket)
        self.prefix = prefix.strip("/")

    def read(self, key: str) -> str | None:
        blob = self.bucket.blob(f"{self.prefix}/{key}")
        return blob.download_as_text() if blob.exists() else None

    def write(self, key: str, text: str) -> None:
        self.bucket.blob(f"{self.prefix}/{key}").upload_from_string(text, content_type="application/json")

    def list(self, prefix: str) -> list[str]:
        head = f"{self.prefix}/"
        return sorted(b.name.removeprefix(head) for b in self.bucket.list_blobs(prefix=head + prefix))


def build_kv(settings: Settings) -> KeyValueStore:
    if settings.storage_backend == "gcs" and settings.gcs_bucket:
        return GCSKV(settings.gcs_bucket, settings.gcs_prefix)
    if settings.storage_backend == "memory":
        return MemoryKV()
    return LocalKV(Path(settings.local_data_dir))


class EvalStore:
    def __init__(self, kv: KeyValueStore) -> None:
        self.kv = kv
        self.lock = threading.RLock()

    # ---- experiments ---------------------------------------------------------------------------

    def get(self, experiment_id: str) -> ExperimentDoc | None:
        text = self.kv.read(f"eval_experiments/{experiment_id}.json")
        return ExperimentDoc.model_validate_json(text) if text else None

    def put(self, doc: ExperimentDoc) -> None:
        self.kv.write(f"eval_experiments/{doc.id}.json", doc.model_dump_json(indent=1))

    def list(self) -> builtins.list[ExperimentDoc]:
        docs = (self.kv.read(k) for k in self.kv.list("eval_experiments/"))
        return [ExperimentDoc.model_validate_json(t) for t in docs if t]

    def update(self, experiment_id: str, change: Any) -> ExperimentDoc:
        """Load, apply ``change(doc)`` and store (serialised within this process)."""
        with self.lock:
            doc = self.get(experiment_id)
            if doc is None:
                raise KeyError(experiment_id)
            change(doc)
            self.put(doc)
            return doc

    # ---- score records -------------------------------------------------------------------------

    def put_score(self, record: ScoreRecord) -> None:
        self.kv.write(
            f"eval_scores/{record.experiment_id}/{record.record_id}.json", record.model_dump_json(indent=1)
        )

    def get_score(self, experiment_id: str, record_id: str) -> ScoreRecord | None:
        text = self.kv.read(f"eval_scores/{experiment_id}/{record_id}.json")
        return ScoreRecord.model_validate_json(text) if text else None

    def scores(self, experiment_id: str) -> builtins.list[ScoreRecord]:
        texts = (self.kv.read(k) for k in self.kv.list(f"eval_scores/{experiment_id}/"))
        records = [ScoreRecord.model_validate_json(t) for t in texts if t]
        return sorted(records, key=lambda r: r.record_id)

    # ---- judge answer cache (recompute scores without new calls, NFR-2) ------------------------

    def get_answer(self, key: str) -> str | None:
        return self.kv.read(f"eval_judge_answers/{key}.json")

    def put_answer(self, key: str, text: str) -> None:
        self.kv.write(f"eval_judge_answers/{key}.json", text)
