"""Small JSON documents by key (evaluation experiments, projects; D-015: no database).

The same backends as the run documents: memory (tests), a local folder, or a Cloud Storage prefix.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Protocol

from mal_copilot.config import Settings


class KeyValueStore(Protocol):
    def read(self, key: str) -> str | None: ...
    def write(self, key: str, text: str) -> None: ...
    def list(self, prefix: str) -> list[str]: ...
    def delete(self, key: str) -> None: ...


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

    def delete(self, key: str) -> None:
        with self._lock:
            self.data.pop(key, None)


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

    def delete(self, key: str) -> None:
        with self._lock:
            (self.root / key).unlink(missing_ok=True)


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

    def delete(self, key: str) -> None:
        blob = self.bucket.blob(f"{self.prefix}/{key}")
        if blob.exists():
            blob.delete()


def build_kv(settings: Settings) -> KeyValueStore:
    if settings.storage_backend == "gcs" and settings.gcs_bucket:
        return GCSKV(settings.gcs_bucket, settings.gcs_prefix)
    if settings.storage_backend == "memory":
        return MemoryKV()
    return LocalKV(Path(settings.local_data_dir))
