"""WP2 M3: blob store, repository, export/import."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from mal_copilot.errors import BlobIntegrityError, CapExceeded, ConcurrentModification, DuplicateRun
from mal_copilot.lco.export import export_run, import_run
from mal_copilot.lco.models import DecisionDraft, StageId
from mal_copilot.storage.local import LocalBlobStore, LocalDocumentStore, MemoryDocumentStore
from mal_copilot.storage.repository import LCORepository
from tests.unit.helpers import add_decision, approve, make_ready


def test_blob_put_is_idempotent_and_verified(tmp_path: Path) -> None:
    store = LocalBlobStore(tmp_path)
    a = store.put("r1", StageId.DSL, b"hello", "text/plain", "txt")
    b = store.put("r1", StageId.DSL, b"hello", "text/plain", "txt")
    assert a == b and a.uri.endswith(f"runs/r1/dsl/{a.sha256}.txt")
    assert store.get(a.uri, a.sha256) == b"hello"
    Path(a.uri.removeprefix("file://")).write_bytes(b"tampered")
    with pytest.raises(BlobIntegrityError):
        store.get(a.uri, a.sha256)


@pytest.mark.parametrize("store_factory", [MemoryDocumentStore, None])
def test_document_store_optimistic_concurrency(tmp_path: Path, store_factory) -> None:
    store = store_factory() if store_factory else LocalDocumentStore(tmp_path)
    store.write("r", "{}", None)
    with pytest.raises(DuplicateRun):
        store.write("r", "{}", None)
    text, token = store.read("r")  # type: ignore[misc]
    store.write("r", '{"a": 1}', token)
    with pytest.raises(ConcurrentModification):
        store.write("r", '{"a": 2}', token)  # stale token
    assert store.list_ids() == ["r"]


def test_sequential_ids_and_append_only(repo: LCORepository, run_id: str) -> None:
    first = add_decision(repo, run_id, StageId.DSL, ["Host"])
    second = add_decision(repo, run_id, StageId.DSL, ["Host.access", "Host"])
    assert (first, second) == ("D-001", "D-002")
    stored = repo.get_run(run_id).decision(second)
    assert stored is not None and stored.affected_elements == ["Host", "Host.access"]
    # The repository offers no method to edit decision content - only invalidation.
    assert not any(name.startswith(("update_", "edit_")) for name in dir(repo))
    repo.invalidate_decisions(run_id, [first], "G-001", "wrong")
    decision = repo.get_run(run_id).decision(first)
    assert decision is not None and decision.status == "invalidated" and decision.summary == "s"


def test_repository_enforces_caps(repo: LCORepository, run_id: str) -> None:
    with pytest.raises(CapExceeded):
        repo.add_decision(
            run_id,
            DecisionDraft(
                stage=StageId.DSL,
                summary="x" * 500,
                rationale="r",
                affected_elements=[],
                origin="copilot_proposed",
            ),
        )


def test_invalid_element_name_rejected(repo: LCORepository, run_id: str) -> None:
    with pytest.raises(ValueError):
        add_decision(repo, run_id, StageId.DSL, ["not an element"])


def test_concurrent_add_decision_yields_unique_ids(repo: LCORepository, run_id: str) -> None:
    def worker() -> None:
        for _ in range(10):
            add_decision(repo, run_id, StageId.DSL, ["Host"])

    threads = [threading.Thread(target=worker) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    ids = [d.decision_id for d in repo.get_run(run_id).decisions]
    assert len(ids) == 50 and len(set(ids)) == 50


@pytest.mark.usefixtures("dummy_adapters")
@pytest.mark.parametrize("with_blobs", [True, False])
def test_export_import_round_trip(repo, blobs, settings, run_id, tmp_path: Path, with_blobs: bool) -> None:
    make_ready(repo, blobs, run_id, StageId.DSL, ["Host", "Host.access"])
    add_decision(repo, run_id, StageId.DSL, ["Host"])
    approve(repo, blobs, settings, run_id, StageId.DSL)
    exported = export_run(repo, blobs, run_id, include_blobs=with_blobs)

    target = LCORepository(MemoryDocumentStore())
    same_root = blobs if not with_blobs else LocalBlobStore(blobs.root)
    assert import_run(target, same_root, exported) == run_id
    assert export_run(target, same_root, run_id, include_blobs=with_blobs) == exported
    with pytest.raises(DuplicateRun):
        import_run(target, same_root, exported)
