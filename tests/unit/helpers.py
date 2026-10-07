"""Helpers for driving the protocol in WP2 tests (with the dummy adapter)."""

from __future__ import annotations

import json

from mal_copilot.config import Settings
from mal_copilot.lco import protocol
from mal_copilot.lco.adapters import PRIMARY_KIND
from mal_copilot.lco.digest import DigestWriter
from mal_copilot.lco.models import (
    DecisionDraft,
    Diagnostic,
    Severity,
    StageArtifact,
    StageId,
    ValidationResult,
)
from mal_copilot.llm.fake import FakeLLMClient
from mal_copilot.storage.base import BlobStore, sha256_hex
from mal_copilot.storage.repository import LCORepository


def artifact_bytes(elements: list[str]) -> bytes:
    return json.dumps(sorted(elements)).encode()


def register(
    repo: LCORepository, blobs: BlobStore, run_id: str, stage: StageId, elements: list[str]
) -> StageArtifact:
    return protocol.register_artifact(
        repo,
        blobs,
        run_id,
        stage,
        PRIMARY_KIND[stage],
        artifact_bytes(elements),
        "application/json",
        "json",
        "copilot",
    )


def validation(data: bytes, passed: bool = True) -> ValidationResult:
    diagnostics = [] if passed else [Diagnostic(severity=Severity.ERROR, code="DUMMY_FAIL", message="bad")]
    return ValidationResult.from_diagnostics("dummy", "1", sha256_hex(data), diagnostics)


def make_ready(
    repo: LCORepository, blobs: BlobStore, run_id: str, stage: StageId, elements: list[str]
) -> StageArtifact:
    if repo.get_run(run_id).status(stage).value in ("not_started", "stale"):
        protocol.start_stage(repo, run_id, stage, "tester")
    artifact = register(repo, blobs, run_id, stage, elements)
    protocol.record_validation(repo, run_id, artifact.artifact_id, validation(artifact_bytes(elements)))
    return artifact


def add_decision(
    repo: LCORepository, run_id: str, stage: StageId, elements: list[str], summary: str = "s"
) -> str:
    return repo.add_decision(
        run_id,
        DecisionDraft(
            stage=stage,
            summary=summary,
            rationale="because",
            affected_elements=elements,
            origin="copilot_proposed",
        ),
    ).decision_id


def digest_writer(settings: Settings, key_ids: list[str] | None = None) -> DigestWriter:
    """A digest writer whose fake LLM always answers with a valid digest."""
    answer = {
        "intent_summary": "summary",
        "key_decision_ids": key_ids or [],
        "open_question_ids": [],
        "glossary_elements": [],
    }
    return DigestWriter(FakeLLMClient(script=[answer] * 10), settings)


def approve(
    repo: LCORepository,
    blobs: BlobStore,
    settings: Settings,
    run_id: str,
    stage: StageId,
    key_ids: list[str] | None = None,
) -> None:
    protocol.approve(repo, blobs, run_id, stage, "tester", None, digest_writer(settings, key_ids))
