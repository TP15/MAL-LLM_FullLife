"""Retrieval-augmented generation (RAG) over a security knowledge base (e.g. CAPEC).

MAL-LLM enriches the user prompt with the ``k`` most similar chunks of an indexed knowledge base
(FAISS index, ``all-mpnet-base-v2`` sentence embeddings). The index is optional: if
``MALC_RAG_INDEX_PATH`` is not set, stage 1 runs without retrieval. The heavy dependencies
(``faiss-cpu``, ``sentence-transformers``) are an optional extra (``pip install .[rag]``).

Index layout expected at ``MALC_RAG_INDEX_PATH``: ``index.faiss`` plus ``chunks.json`` (a JSON list
of strings, position = vector id). :func:`build_index` creates this layout from a list of texts.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

EMBEDDING_MODEL = "sentence-transformers/all-mpnet-base-v2"


@lru_cache(maxsize=2)
def _load(index_path: str) -> tuple[Any, list[str], Any]:
    import faiss
    from sentence_transformers import SentenceTransformer

    root = Path(index_path)
    index = faiss.read_index(str(root / "index.faiss"))
    chunks = json.loads((root / "chunks.json").read_text(encoding="utf-8"))
    return index, chunks, SentenceTransformer(EMBEDDING_MODEL)


def retrieve(index_path: str | None, query: str, k: int = 3) -> list[str]:
    """Return the ``k`` chunks most similar to ``query`` (empty list if no index is configured)."""
    if not index_path:
        return []
    index, chunks, encoder = _load(index_path)
    vector = encoder.encode([query], normalize_embeddings=True)
    _, ids = index.search(vector, k)
    return [chunks[i] for i in ids[0] if 0 <= i < len(chunks)]


def build_index(texts: list[str], out_dir: str | Path) -> None:
    """Create an index directory from ``texts`` (one chunk per entry)."""
    import faiss
    from sentence_transformers import SentenceTransformer

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    vectors = SentenceTransformer(EMBEDDING_MODEL).encode(texts, normalize_embeddings=True)
    index = faiss.IndexFlatIP(vectors.shape[1])
    index.add(vectors)
    faiss.write_index(index, str(out / "index.faiss"))
    (out / "chunks.json").write_text(json.dumps(texts), encoding="utf-8")
