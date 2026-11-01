"""D-037: uploaded images become reviewed text; copilots never see the image itself."""

from __future__ import annotations

import base64
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from mal_copilot.api.app import create_app
from mal_copilot.errors import LLMOutputError
from mal_copilot.lco.models import StageId
from mal_copilot.llm.base import ImageInput
from mal_copilot.llm.fake import FakeLLMClient
from mal_copilot.pipeline import build_copilots
from mal_copilot.stages.common.images import ImageRejected, check_image, sniff
from mal_copilot.stages.stage1_dsl.service import Stage1Service
from mal_copilot.stages.stage2_instance.service import Stage2Service
from tests.unit.test_e2e_and_api import demo_settings
from tests.unit.test_ui_api import FAKE, new_run

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32
GIF = b"GIF89a" + b"\x00" * 32
WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 32


@pytest.mark.parametrize(
    ("data", "media_type"),
    [(PNG, "image/png"), (JPEG, "image/jpeg"), (GIF, "image/gif"), (WEBP, "image/webp"), (b"%PDF-1.7", None)],
)
def test_type_comes_from_the_magic_bytes(data: bytes, media_type: str | None) -> None:
    assert sniff(data) == media_type


def test_uploads_are_checked(settings) -> None:
    assert check_image("diagram.jpg", PNG, settings) == "image/png"  # the name is not trusted
    with pytest.raises(ImageRejected, match="not a PNG"):
        check_image("fake.png", b"<svg/>", settings)
    small = settings.model_copy(update={"image_max_bytes": 10})
    with pytest.raises(ImageRejected, match="at most 10 bytes"):
        check_image("big.png", PNG, small)


def test_description_is_stored_reused_and_correctable(repo, blobs, settings, run_id) -> None:
    fake = FakeLLMClient(script=["A firewall between 'Office LAN' and 'Plant LAN'."])
    service = Stage2Service(repo, blobs, fake, settings)
    first = service.describe_image(run_id, "net.png", PNG)
    assert first.image_id == "IMG-001" and first.created_by == "copilot" and first.stage == StageId.INSTANCE
    assert fake.calls[0].images == 1 and fake.calls[0].ctx.purpose == "image_description"
    assert fake.calls[0].model == settings.vision_model()
    assert service.describe_image(run_id, "same.png", PNG) == first  # no second LLM call
    assert len(fake.calls) == 1

    fixed = service.correct_image_description(
        run_id, "IMG-001", "  Firewall 'FW-1' between the LANs. ", "ann"
    )
    assert (fixed.created_by, fixed.actor, fixed.supersedes, fixed.text) == (
        "human",
        "ann",
        "IMG-001",
        "Firewall 'FW-1' between the LANs.",
    )
    assert repo.get_run(run_id).current_image_description(StageId.INSTANCE, first.sha256) == fixed
    stored = blobs.get(first.blob_uri, first.sha256)
    assert stored == PNG


def test_empty_or_too_long_descriptions_are_retried_then_rejected(repo, blobs, settings, run_id) -> None:
    capped = settings.model_copy(update={"caps": settings.caps.model_copy(update={"image_description": 20})})
    fake = FakeLLMClient(script=["", "x" * 21])
    with pytest.raises(LLMOutputError, match="at most 20"):
        Stage2Service(repo, blobs, fake, capped).describe_image(run_id, "net.png", PNG)
    assert "description is empty" in fake.calls[1].prompt
    assert repo.get_run(run_id).image_descriptions == []


def test_stage1_image_attachment_contributes_its_description(repo, blobs, settings) -> None:
    fake = FakeLLMClient(script=["Diagram: 'EWS-01' connected to 'PLC-Dosing'."])
    service = Stage1Service(repo, blobs, fake, settings)
    run_id = service.create_run("Water utility", [("plant.png", PNG)])
    attachment = repo.get_run(run_id).user_intent.attachments[0]
    assert attachment.media_type == "image/png"
    text = service._document_text(run_id, "plant.png", PNG)
    assert "'EWS-01' connected to 'PLC-Dosing'" in text
    image = repo.get_run(run_id).image_descriptions[0]
    service.correct_image_description(run_id, image.image_id, "Corrected: EWS-01 -> PLC-Dosing", "ann")
    assert "Corrected: EWS-01" in service._document_text(run_id, "plant.png", PNG)
    assert len(fake.calls) == 1  # the correction is used, the model is not asked again


# ---- request shapes of the providers -----------------------------------------------------------


def test_anthropic_and_openai_send_the_image_before_the_text() -> None:
    from mal_copilot.llm.providers.anthropic import _content
    from mal_copilot.llm.providers.openai import _input

    image = ImageInput(PNG, "image/png")
    assert _content("hi", []) == "hi" and _input("hi", []) == "hi"
    blocks = _content("describe", [image])
    assert blocks[0]["source"] == {
        "type": "base64",
        "media_type": "image/png",
        "data": base64.b64encode(PNG).decode(),
    }
    assert blocks[1] == {"type": "text", "text": "describe"}
    message = _input("describe", [image])[0]
    assert message["role"] == "user"
    assert message["content"][0]["image_url"].startswith("data:image/png;base64,")
    assert message["content"][1] == {"type": "input_text", "text": "describe"}
    assert "bytes" in repr(image) and str(PNG) not in repr(image)


def test_gemini_sends_image_parts() -> None:
    from mal_copilot.llm.providers.gemini import GeminiClient

    client = GeminiClient("gemini-x", use_vertex=False, api_key="test-key", transport_attempts=1)
    sent: dict[str, Any] = {}

    def generate_content(**kwargs: Any) -> Any:
        sent.update(kwargs)
        return SimpleNamespace(text="ok", usage_metadata=None, model_version="gemini-x")

    client._client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    client._call(
        system="s",
        prompt="describe",
        json_schema=None,
        schema_name="text",
        model="gemini-x",
        temperature=None,
        max_output_tokens=4096,
        images=[ImageInput(PNG, "image/png")],
    )
    part, text = sent["contents"]
    assert part.inline_data.mime_type == "image/png" and part.inline_data.data == PNG and text == "describe"
    assert sent["config"].max_output_tokens == 4096


# ---- API ---------------------------------------------------------------------------------------


def test_api_describes_corrects_and_serves_images(tmp_path: Path) -> None:
    copilots = build_copilots(demo_settings(tmp_path))
    client = TestClient(create_app(lambda: copilots))
    run_id = new_run(client)
    url = f"/v1/runs/{run_id}/images"
    files = {"file": ("diagram.png", PNG, "image/png")}
    body = client.post(url, data={"stage": "instance"}, files=files, headers=FAKE).json()
    assert body["image_id"] == "IMG-001" and "Office LAN" in body["text"] and body["provider"] == "fake"
    content = client.get(f"{url}/IMG-001/content")
    assert content.content == PNG and content.headers["content-type"] == "image/png"

    rejected = client.post(url, data={"stage": "instance"}, files={"file": ("x.png", b"text", "image/png")})
    assert rejected.status_code == 422 and rejected.json()["code"] == "IMAGE_REJECTED"

    fix = {"actor": "ann", "text": "Office LAN with laptop and DB server."}
    corrected = client.post(f"{url}/IMG-001/correct", json=fix).json()
    assert corrected["supersedes"] == "IMG-001" and corrected["created_by"] == "human"
    assert client.post(f"{url}/IMG-404/correct", json=fix).json()["code"] == "UNKNOWN_IMAGE"
    assert len(client.get(f"/v1/runs/{run_id}").json()["image_descriptions"]) == 2


def test_api_describes_an_image_attachment_of_the_intent(tmp_path: Path) -> None:
    copilots = build_copilots(demo_settings(tmp_path))
    client = TestClient(create_app(lambda: copilots))
    files = [("files", ("plan.png", PNG, "image/png"))]
    run_id = client.post("/v1/runs", data={"prompt": "Shop"}, files=files).json()["run_id"]
    sha = client.get(f"/v1/runs/{run_id}").json()["user_intent"]["attachments"][0]["sha256"]
    assert client.get(f"/v1/runs/{run_id}/attachments/{sha}/content").content == PNG
    body = client.post(
        f"/v1/runs/{run_id}/images", data={"stage": "dsl", "attachment_sha256": sha}, headers=FAKE
    ).json()
    assert body["stage"] == "dsl" and body["sha256"] == sha


def test_export_import_keeps_the_images(repo, blobs, settings, run_id, tmp_path: Path) -> None:
    from mal_copilot.lco.export import export_run, import_run
    from mal_copilot.storage.local import LocalBlobStore, MemoryDocumentStore
    from mal_copilot.storage.repository import LCORepository

    Stage2Service(repo, blobs, FakeLLMClient(script=["A diagram."]), settings).describe_image(
        run_id, "n.png", PNG
    )
    exported = export_run(repo, blobs, run_id)
    target_repo, target_blobs = LCORepository(MemoryDocumentStore()), LocalBlobStore(tmp_path / "other")
    imported = target_repo.get_run(import_run(target_repo, target_blobs, exported))
    image = imported.image_descriptions[0]
    assert target_blobs.get(image.blob_uri, image.sha256) == PNG
