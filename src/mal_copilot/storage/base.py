"""Storage abstractions (WP2 §7, D-015).

Two kinds of data are stored:

* **Blobs** - the content of artifacts (``.mal`` source, instance models, reports, ...). Blobs are
  *content-addressed*: the path contains the sha256 of the content, so writing the same content
  twice is idempotent and every read can be verified against the hash recorded in the LCO.
* **Run documents** - one JSON document per run that serialises the complete
  :class:`~mal_copilot.lco.models.LifecycleContext`. This keeps the persistence layer trivially
  simple (D-015) while preserving the append-only semantics through the repository API.

Both are hidden behind small protocols with an in-memory/local implementation (tests, laptop) and a
Google Cloud Storage implementation (deployment).
"""

from __future__ import annotations

import hashlib
from typing import Protocol

from pydantic import BaseModel

from mal_copilot.lco.models import StageId


class BlobRef(BaseModel):
    uri: str
    sha256: str
    size_bytes: int
    media_type: str


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def blob_path(run_id: str, stage: StageId | None, sha256: str, ext: str) -> str:
    """Content-addressed relative path: ``runs/{run_id}/{stage or _run}/{sha256}.{ext}``."""
    folder = stage.value if stage is not None else "_run"
    return f"runs/{run_id}/{folder}/{sha256}.{ext.lstrip('.')}"


class BlobStore(Protocol):
    def put(self, run_id: str, stage: StageId | None, data: bytes, media_type: str, ext: str) -> BlobRef: ...

    def get(self, uri: str, expected_sha256: str) -> bytes:
        """Return the content; raise ``BlobIntegrityError`` if the hash does not match."""
        ...

    def exists(self, uri: str) -> bool: ...

    def delete_run(self, run_id: str) -> None:
        """Remove every blob of ``run_id`` (D-063). Blobs are per run, branches hold their own copies."""
        ...


class DocumentStore(Protocol):
    """Stores one JSON text per run with an opaque version token for optimistic concurrency."""

    def read(self, run_id: str) -> tuple[str, str] | None:
        """Return ``(text, token)`` or ``None`` if the run does not exist."""
        ...

    def write(self, run_id: str, text: str, expected_token: str | None) -> None:
        """Write ``text``. ``expected_token=None`` means *create* (the run must not exist yet);
        otherwise the stored token must still equal ``expected_token``
        (else ``ConcurrentModification``)."""
        ...

    def list_ids(self) -> list[str]: ...

    def delete(self, run_id: str) -> None:
        """Remove the run document (D-063); a missing document is not an error."""
        ...
