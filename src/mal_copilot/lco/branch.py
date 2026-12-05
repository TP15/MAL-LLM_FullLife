"""Branch runs (D-041): go back to an earlier stage without changing the run you came from.

A branch is a new run that starts as a copy of the parent up to and including ``stage``:

* the immutable user intent (attachments and an imported base language copied),
* every artifact, design decision, open question, glossary entry, digest, image description and
  gate event of ``stage`` and the stages before it - with their IDs, timestamps and statuses, so
  the protocol invariants hold in the branch exactly as in the parent,
* the stage status of these stages.

Nothing of the later stages is copied: they are ``not_started`` in the branch, so there is no
stale work to retire. Blobs are copied into the branch (content addressed, sha256 unchanged), so the
branch stays readable even if the parent's blobs are removed. The token ledger is *not* copied:
tokens are counted once, in the run that spent them; the branch records its origin in
``forked_from``. The parent run is only read.

The caller then goes back in the branch (``reopen`` or ``send_back``); that keeps the operation the
same whether it happens in place or in a branch.
"""

from __future__ import annotations

from mal_copilot.lco.ids import new_uuid
from mal_copilot.lco.models import ForkOrigin, LifecycleContext, StageId, StageStatus, utcnow
from mal_copilot.storage.base import BlobStore
from mal_copilot.storage.repository import LCORepository


def branch_run(
    repo: LCORepository,
    blobs: BlobStore,
    run_id: str,
    stage: StageId,
    actor: str,
    reason: str,
    name: str | None = None,
) -> str:
    """Create a branch of ``run_id`` that keeps ``stage`` and the stages before it. Returns its id."""
    parent = repo.get_run(run_id)
    keep = set(stage.earlier()) | {stage}
    new_id = new_uuid()
    uris: dict[str, str] = {}

    def copy(uri: str, sha256: str, blob_stage: StageId | None, media_type: str) -> str:
        if uri not in uris:
            ext = uri.rsplit(".", 1)[-1] if "." in uri.rsplit("/", 1)[-1] else "bin"
            ref = blobs.put(new_id, blob_stage, blobs.get(uri, sha256), media_type, ext)
            uris[uri] = ref.uri
        return uris[uri]

    intent = parent.user_intent.model_copy(
        update={
            "attachments": [
                a.model_copy(update={"blob_uri": copy(a.blob_uri, a.sha256, None, a.media_type)})
                for a in parent.user_intent.attachments
            ]
        }
    )
    base = intent.base_language
    if base is not None:  # D-042: the imported base language travels with the intent
        base = base.model_copy(
            update={
                "files": [
                    f.model_copy(update={"blob_uri": copy(f.blob_uri, f.sha256, None, "text/x-mal")})
                    for f in base.files
                ],
                "flattened_blob_uri": copy(
                    base.flattened_blob_uri, base.flattened_sha256, None, "text/x-mal"
                ),
            }
        )
        intent = intent.model_copy(update={"base_language": base})
    artifacts = [
        a.model_copy(update={"run_id": new_id, "blob_uri": copy(a.blob_uri, a.sha256, a.stage, a.media_type)})
        for a in parent.artifacts
        if a.stage in keep
    ]
    images = [
        i.model_copy(update={"blob_uri": copy(i.blob_uri, i.sha256, i.stage, i.media_type)})
        for i in parent.image_descriptions
        if i.stage in keep
    ]
    branch = LifecycleContext(
        run_id=new_id,
        name=name or (f"{parent.name} (branch)" if parent.name else None),
        context_mode=parent.context_mode,
        project_id=parent.project_id,  # D-049: branches stay in the project of their parent
        created_at=utcnow(),
        user_intent=intent,
        stage_status={s: (parent.status(s) if s in keep else StageStatus.NOT_STARTED) for s in StageId},
        artifacts=artifacts,
        decisions=[d.model_copy(update={"run_id": new_id}) for d in parent.decisions if d.stage in keep],
        open_questions=[q.model_copy() for q in parent.open_questions if q.raised_in_stage in keep],
        glossary=[g.model_copy() for g in parent.glossary if g.stage in keep],
        digests=[d.model_copy() for d in parent.digests if d.stage in keep],
        gate_events=[e.model_copy() for e in parent.gate_events if e.stage in keep],
        image_descriptions=images,
        forked_from=ForkOrigin(
            run_id=parent.run_id,
            run_name=parent.name,
            stage=stage,
            actor=actor,
            reason=reason,
            created_at=utcnow(),
        ),
    )
    return repo.import_run(branch)
