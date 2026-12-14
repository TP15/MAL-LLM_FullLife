"""Google Cloud Storage implementations (deployment, D-015).

Blobs are written with ``if_generation_match=0`` (create-only); because paths are content-addressed,
an "already exists" answer is treated as success after verifying the hash. Run documents use the
object *generation* as optimistic-concurrency token: a write only succeeds if nobody else wrote the
document since it was read.

Authentication uses Application Default Credentials: the attached service account on Cloud Run,
``gcloud auth application-default login`` locally. No key files.
"""

from __future__ import annotations

import contextlib
from typing import Any

from mal_copilot.errors import BlobIntegrityError, ConcurrentModification, DuplicateRun
from mal_copilot.lco.models import StageId
from mal_copilot.storage.base import BlobRef, blob_path, sha256_hex


def _client() -> Any:
    from google.cloud import storage  # imported lazily: optional dependency

    return storage.Client()


class GCSBlobStore:
    def __init__(self, bucket: str, prefix: str = "mal-copilot", client: Any | None = None) -> None:
        self.bucket = (client or _client()).bucket(bucket)
        self.bucket_name = bucket
        self.prefix = prefix.strip("/")

    def put(self, run_id: str, stage: StageId | None, data: bytes, media_type: str, ext: str) -> BlobRef:
        from google.api_core.exceptions import PreconditionFailed

        digest = sha256_hex(data)
        name = f"{self.prefix}/{blob_path(run_id, stage, digest, ext)}"
        blob = self.bucket.blob(name)
        try:
            blob.upload_from_string(data, content_type=media_type, if_generation_match=0)
        except PreconditionFailed:
            self.get(f"gs://{self.bucket_name}/{name}", digest)  # verify existing content
        return BlobRef(
            uri=f"gs://{self.bucket_name}/{name}", sha256=digest, size_bytes=len(data), media_type=media_type
        )

    def get(self, uri: str, expected_sha256: str) -> bytes:
        data: bytes = self.bucket.blob(self._name(uri)).download_as_bytes()
        if sha256_hex(data) != expected_sha256:
            raise BlobIntegrityError(f"sha256 mismatch for {uri}")
        return data

    def exists(self, uri: str) -> bool:
        return bool(self.bucket.blob(self._name(uri)).exists())

    def delete_run(self, run_id: str) -> None:
        # Blobs and the run document share the folder runs/<id>/; the document is deleted first.
        for blob in self.bucket.list_blobs(prefix=f"{self.prefix}/runs/{run_id}/"):
            blob.delete()

    def _name(self, uri: str) -> str:
        head = f"gs://{self.bucket_name}/"
        if not uri.startswith(head):
            raise ValueError(f"URI {uri!r} is not in bucket {self.bucket_name}")
        return uri.removeprefix(head)


class GCSDocumentStore:
    def __init__(self, bucket: str, prefix: str = "mal-copilot", client: Any | None = None) -> None:
        self.bucket = (client or _client()).bucket(bucket)
        self.prefix = prefix.strip("/")

    def _name(self, run_id: str) -> str:
        return f"{self.prefix}/runs/{run_id}/lco.json"

    def read(self, run_id: str) -> tuple[str, str] | None:
        blob = self.bucket.get_blob(self._name(run_id))
        if blob is None:
            return None
        return blob.download_as_text(), str(blob.generation)

    def write(self, run_id: str, text: str, expected_token: str | None) -> None:
        from google.api_core.exceptions import PreconditionFailed

        blob = self.bucket.blob(self._name(run_id))
        generation = 0 if expected_token is None else int(expected_token)
        try:
            blob.upload_from_string(text, content_type="application/json", if_generation_match=generation)
        except PreconditionFailed as exc:
            if expected_token is None:
                raise DuplicateRun(f"run {run_id} already exists") from exc
            raise ConcurrentModification(f"run {run_id} was modified concurrently") from exc

    def list_ids(self) -> list[str]:
        names = (b.name for b in self.bucket.list_blobs(prefix=f"{self.prefix}/runs/"))
        return [n.split("/")[-2] for n in names if n.endswith("/lco.json")]

    def delete(self, run_id: str) -> None:
        from google.api_core.exceptions import NotFound

        with contextlib.suppress(NotFound):
            self.bucket.blob(self._name(run_id)).delete()
