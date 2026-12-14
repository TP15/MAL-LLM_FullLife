"""Retrieval-augmented generation (RAG) over a security knowledge base (CAPEC).

MAL-LLM enriches the user prompt with the ``k`` most similar chunks of an indexed knowledge base
(FAISS ``IndexFlatL2`` over ``all-mpnet-base-v2`` sentence embeddings, not normalised). The index is
optional: if ``MALC_RAG_INDEX_PATH`` is not set - or the optional dependencies (``faiss-cpu``,
``sentence-transformers``; ``pip install .[rag]``) are missing - stage 1 runs without retrieval.

Two index layouts are supported in ``MALC_RAG_INDEX_PATH``:

* the **original MAL-LLM index** (``index.faiss`` + ``index.pkl`` written by LangChain's
  ``FAISS.save_local``; 1 499 CAPEC attack patterns in ``MAL-LLM Backend/deployment_folder/faiss_index``).
  ``index.pkl`` is read with a *restricted* unpickler that only materialises the two LangChain
  container classes as plain data holders - no LangChain dependency and no arbitrary code execution
  (the original code needed ``allow_dangerous_deserialization=True``);
* the **plain layout** ``index.faiss`` + ``chunks.json`` (list of texts, position = vector id),
  written by :func:`build_index`.
"""

from __future__ import annotations

import json
import logging
import pickle
from functools import lru_cache
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

EMBEDDING_MODEL = "sentence-transformers/all-mpnet-base-v2"
_LANGCHAIN_CLASSES = {
    ("langchain_community.docstore.in_memory", "InMemoryDocstore"),
    ("langchain_core.documents.base", "Document"),
}


class _PickledObject:
    """Plain holder for the state of a whitelisted LangChain object."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.state: Any = None

    def __setstate__(self, state: Any) -> None:
        self.state = state


class _RestrictedUnpickler(pickle.Unpickler):
    def find_class(self, module: str, name: str) -> Any:
        if (module, name) in _LANGCHAIN_CLASSES:
            return type(name, (_PickledObject,), {})
        raise pickle.UnpicklingError(f"refusing to load {module}.{name} from the index file")


def load_langchain_chunks(pkl_path: Path) -> list[str]:
    """Texts of a LangChain FAISS docstore, ordered by vector id."""
    with pkl_path.open("rb") as fh:
        docstore, index_to_id = _RestrictedUnpickler(fh).load()
    documents = docstore.state["_dict"]
    chunks = []
    for position in range(len(index_to_id)):
        state = documents[index_to_id[position]].state
        fields = state.get("__dict__", state)
        chunks.append(fields["page_content"])
    return chunks


def load_chunks(root: Path) -> list[str]:
    if (root / "chunks.json").exists():
        chunks: list[str] = json.loads((root / "chunks.json").read_text(encoding="utf-8"))
        return chunks
    return load_langchain_chunks(root / "index.pkl")


@lru_cache(maxsize=2)
def _load(index_path: str) -> tuple[Any, list[str], Any]:
    import faiss
    from sentence_transformers import SentenceTransformer

    root = Path(index_path)
    index = faiss.read_index(str(root / "index.faiss"))
    return index, load_chunks(root), SentenceTransformer(EMBEDDING_MODEL)


def status(index_path: str | None) -> str:
    """Whether retrieval is in force, for the experiment manifest (FR-16, D-067)."""
    import importlib.util

    if not index_path:
        return "off: no index configured"
    if not (Path(index_path) / "index.faiss").exists():
        return f"off: index {index_path} not found"
    if importlib.util.find_spec("faiss") is None or importlib.util.find_spec("sentence_transformers") is None:
        return f"off: index {index_path} configured, but the 'rag' extra is not installed"
    return f"on: {index_path}"


def retrieve(index_path: str | None, query: str, k: int = 3) -> list[str]:
    """Return the ``k`` chunks most similar to ``query`` (empty list if retrieval is not configured)."""
    if not index_path:
        return []
    try:
        index, chunks, encoder = _load(index_path)
    except ImportError:
        log.warning("MALC_RAG_INDEX_PATH is set but the 'rag' extra is not installed - retrieval disabled")
        return []
    vector = encoder.encode([query], normalize_embeddings=False)
    _, ids = index.search(vector, k)
    return [chunks[i] for i in ids[0] if 0 <= i < len(chunks)]


def build_index(texts: list[str], out_dir: str | Path) -> None:
    """Create an index directory (plain layout) compatible with the original MAL-LLM index."""
    import faiss
    from sentence_transformers import SentenceTransformer

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    vectors = SentenceTransformer(EMBEDDING_MODEL).encode(texts, normalize_embeddings=False)
    index = faiss.IndexFlatL2(vectors.shape[1])
    index.add(vectors)
    faiss.write_index(index, str(out / "index.faiss"))
    (out / "chunks.json").write_text(json.dumps(texts), encoding="utf-8")
