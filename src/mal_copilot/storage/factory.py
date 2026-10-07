"""Build the configured repository and blob store from :class:`~mal_copilot.config.Settings`."""

from __future__ import annotations

from pathlib import Path

from mal_copilot.config import Settings
from mal_copilot.storage.base import BlobStore
from mal_copilot.storage.local import LocalBlobStore, LocalDocumentStore, MemoryDocumentStore
from mal_copilot.storage.repository import LCORepository


def build_storage(settings: Settings) -> tuple[LCORepository, BlobStore]:
    """Return ``(repository, blob_store)`` for ``settings.storage_backend``.

    ========  ===========================  ===============================
    backend   run documents                artifact blobs
    ========  ===========================  ===============================
    memory    in-process dictionary        ``{local_data_dir}/blobs``
    local     ``{local_data_dir}/runs``    ``{local_data_dir}/blobs``
    gcs       ``gs://{bucket}/{prefix}``   ``gs://{bucket}/{prefix}``
    ========  ===========================  ===============================
    """
    if settings.storage_backend == "gcs":
        if not settings.gcs_bucket:
            raise ValueError("MALC_GCS_BUCKET must be set for storage_backend=gcs")
        from mal_copilot.storage.gcs import GCSBlobStore, GCSDocumentStore

        docs = GCSDocumentStore(settings.gcs_bucket, settings.gcs_prefix)
        blobs: BlobStore = GCSBlobStore(settings.gcs_bucket, settings.gcs_prefix)
        return LCORepository(docs, settings.caps), blobs

    root = Path(settings.local_data_dir)
    blobs = LocalBlobStore(root / "blobs")
    if settings.storage_backend == "memory":
        return LCORepository(MemoryDocumentStore(), settings.caps), blobs
    return LCORepository(LocalDocumentStore(root), settings.caps), blobs
