"""In-memory and local-filesystem storage implementations (tests and local development)."""

from __future__ import annotations

import contextlib
import os
import shutil
import tempfile
import threading
from pathlib import Path

from mal_copilot.errors import BlobIntegrityError, ConcurrentModification, DuplicateRun
from mal_copilot.lco.models import StageId
from mal_copilot.storage.base import BlobRef, blob_path, sha256_hex


class LocalBlobStore:
    """Blobs as files below ``root``; URIs have the form ``file:///abs/path``."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()

    def put(self, run_id: str, stage: StageId | None, data: bytes, media_type: str, ext: str) -> BlobRef:
        digest = sha256_hex(data)
        path = self.root / blob_path(run_id, stage, digest, ext)
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            _atomic_write(path, data)
        return BlobRef(uri=path.as_uri(), sha256=digest, size_bytes=len(data), media_type=media_type)

    def get(self, uri: str, expected_sha256: str) -> bytes:
        data = self._path(uri).read_bytes()
        if sha256_hex(data) != expected_sha256:
            raise BlobIntegrityError(f"sha256 mismatch for {uri}")
        return data

    def exists(self, uri: str) -> bool:
        return self._path(uri).exists()

    def delete_run(self, run_id: str) -> None:
        shutil.rmtree(self.root / "runs" / run_id, ignore_errors=True)

    @staticmethod
    def _path(uri: str) -> Path:
        if not uri.startswith("file://"):
            raise ValueError(f"LocalBlobStore cannot read {uri!r}")
        return Path(uri.removeprefix("file://"))


class MemoryDocumentStore:
    """Run documents in a dictionary. The token is a per-run write counter."""

    def __init__(self) -> None:
        self._docs: dict[str, tuple[str, int]] = {}
        self._lock = threading.Lock()

    def read(self, run_id: str) -> tuple[str, str] | None:
        with self._lock:
            entry = self._docs.get(run_id)
        return (entry[0], str(entry[1])) if entry else None

    def write(self, run_id: str, text: str, expected_token: str | None) -> None:
        with self._lock:
            current = self._docs.get(run_id)
            if expected_token is None and current is not None:
                raise DuplicateRun(f"run {run_id} already exists")
            if expected_token is not None and (current is None or str(current[1]) != expected_token):
                raise ConcurrentModification(f"run {run_id} was modified concurrently")
            self._docs[run_id] = (text, (current[1] + 1) if current else 1)

    def list_ids(self) -> list[str]:
        with self._lock:
            return list(self._docs)

    def delete(self, run_id: str) -> None:
        with self._lock:
            self._docs.pop(run_id, None)


class LocalDocumentStore:
    """Run documents as ``{root}/runs/{run_id}/lco.json``. The token is the content hash."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()
        self._lock = threading.Lock()

    def _path(self, run_id: str) -> Path:
        return self.root / "runs" / run_id / "lco.json"

    def read(self, run_id: str) -> tuple[str, str] | None:
        path = self._path(run_id)
        if not path.exists():
            return None
        text = path.read_text(encoding="utf-8")
        return text, sha256_hex(text.encode())

    def write(self, run_id: str, text: str, expected_token: str | None) -> None:
        with self._lock:
            current = self.read(run_id)
            if expected_token is None and current is not None:
                raise DuplicateRun(f"run {run_id} already exists")
            if expected_token is not None and (current is None or current[1] != expected_token):
                raise ConcurrentModification(f"run {run_id} was modified concurrently")
            path = self._path(run_id)
            path.parent.mkdir(parents=True, exist_ok=True)
            _atomic_write(path, text.encode("utf-8"))

    def list_ids(self) -> list[str]:
        runs = self.root / "runs"
        if not runs.exists():
            return []
        return [p.parent.name for p in runs.glob("*/lco.json")]

    def delete(self, run_id: str) -> None:
        with self._lock:
            self._path(run_id).unlink(missing_ok=True)
            with contextlib.suppress(OSError):  # remove the folder only if nothing else lives there
                self._path(run_id).parent.rmdir()


def _atomic_write(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    os.replace(tmp, path)
