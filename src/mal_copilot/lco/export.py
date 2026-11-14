"""Export and import of complete runs (WP2 §7.4).

An export is a self-contained JSON document: the full LCO plus, optionally, the content of every
referenced blob (base64, keyed by sha256). Importing it into an empty store reproduces the run with
all IDs and timestamps, which makes every case study of the paper replayable from a single file.
Round-trip property: ``export(import(export(x))) == export(x)``.
"""

from __future__ import annotations

import base64
from typing import Any

from mal_copilot.errors import DuplicateRun, MalCopilotError
from mal_copilot.lco.models import SCHEMA_VERSION, LifecycleContext, StageId
from mal_copilot.storage.base import BlobStore
from mal_copilot.storage.repository import LCORepository


def export_run(
    repo: LCORepository, blobs: BlobStore, run_id: str, include_blobs: bool = True
) -> dict[str, Any]:
    lco = repo.get_run(run_id)
    data: dict[str, Any] = {"lco": lco.model_dump(mode="json")}
    if include_blobs:
        refs: dict[str, tuple[str, StageId | None, str]] = {
            a.sha256: (a.blob_uri, a.stage, a.media_type) for a in lco.artifacts
        }
        refs.update({a.sha256: (a.blob_uri, None, a.media_type) for a in lco.user_intent.attachments})
        refs.update({i.sha256: (i.blob_uri, i.stage, i.media_type) for i in lco.image_descriptions})
        base = lco.user_intent.base_language
        if base is not None:  # D-039: fetched files + flattened base
            refs.update({f.sha256: (f.blob_uri, None, "text/x-mal") for f in base.files})
            refs[base.flattened_sha256] = (base.flattened_blob_uri, None, "text/x-mal")
        data["blobs"] = {
            sha: {
                "content_b64": base64.b64encode(blobs.get(uri, sha)).decode(),
                "media_type": media_type,
                "ext": uri.rsplit(".", 1)[-1],
                "stage": stage.value if stage else None,
            }
            for sha, (uri, stage, media_type) in sorted(refs.items())
        }
    return data


def import_run(repo: LCORepository, blobs: BlobStore, data: dict[str, Any]) -> str:
    """Store an exported run. Blob URIs are rewritten to the target store; IDs are preserved."""
    raw = data["lco"]
    major = str(raw.get("schema_version", "0")).split(".")[0]
    if major != SCHEMA_VERSION.split(".")[0]:
        raise MalCopilotError(f"unsupported schema version {raw.get('schema_version')}", "SCHEMA_VERSION")
    lco = LifecycleContext.model_validate(raw)
    if lco.run_id in repo.documents.list_ids():
        raise DuplicateRun(f"run {lco.run_id} already exists")

    new_uri: dict[str, str] = {}
    for sha, blob in data.get("blobs", {}).items():
        stage = StageId(blob["stage"]) if blob["stage"] else None
        ref = blobs.put(
            lco.run_id, stage, base64.b64decode(blob["content_b64"]), blob["media_type"], blob["ext"]
        )
        if ref.sha256 != sha:
            raise MalCopilotError(f"blob {sha} is corrupt", "BLOB_INTEGRITY")
        new_uri[sha] = ref.uri
    for artifact in lco.artifacts:
        artifact.blob_uri = new_uri.get(artifact.sha256, artifact.blob_uri)
    if lco.user_intent.attachments:
        attachments = [
            a.model_copy(update={"blob_uri": new_uri.get(a.sha256, a.blob_uri)})
            for a in lco.user_intent.attachments
        ]
        lco.user_intent = lco.user_intent.model_copy(update={"attachments": attachments})
    base = lco.user_intent.base_language
    if base is not None:
        files = [f.model_copy(update={"blob_uri": new_uri.get(f.sha256, f.blob_uri)}) for f in base.files]
        flat_uri = new_uri.get(base.flattened_sha256, base.flattened_blob_uri)
        base = base.model_copy(update={"files": files, "flattened_blob_uri": flat_uri})
        lco.user_intent = lco.user_intent.model_copy(update={"base_language": base})
    for image in lco.image_descriptions:
        image.blob_uri = new_uri.get(image.sha256, image.blob_uri)
    return repo.import_run(lco)
