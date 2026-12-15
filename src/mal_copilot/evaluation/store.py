"""Storage of evaluation documents (FR-27).

One JSON document per experiment (``eval_experiments/<id>.json``) and one per score record
(``eval_scores/<experiment>/<record>.json``); artefacts, recordings and raw judge answers are
content-addressed blobs of the normal blob store (D-015) under the pseudo run ``eval-<experiment>``.
"""

from __future__ import annotations

import builtins
import threading
from typing import Any

from mal_copilot.evaluation.models import ExperimentDoc, ScoreRecord
from mal_copilot.storage.kv import GCSKV, KeyValueStore, LocalKV, MemoryKV, build_kv

__all__ = ["GCSKV", "EvalStore", "KeyValueStore", "LocalKV", "MemoryKV", "build_kv"]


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

    def delete(self, experiment_id: str) -> None:
        """Remove the score records, then the experiment document (D-077)."""
        with self.lock:
            for key in self.kv.list(f"eval_scores/{experiment_id}/"):
                self.kv.delete(key)
            self.kv.delete(f"eval_experiments/{experiment_id}.json")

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
