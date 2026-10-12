"""Uploaded images become reviewed text (D-037).

The copilots work on text only. An image (a network diagram, a photo of a whiteboard, a screenshot
of an asset list) is therefore turned into a description once, by a vision-capable model, and the
supervisor reviews it: in stage 2/3 the description is inserted into the editable input text, in
stage 1 it is shown next to the attachment and can be corrected (a correction supersedes the
model's text). Every later step - context assembly, inventory quotes, validation - sees only that
text, never the image.

Checks are deterministic: the file type is taken from its magic bytes (the file name is not
trusted), the size is capped (``MALC_IMAGE_MAX_BYTES``) and the description must be non-empty and
within ``MALC_CAP_IMAGE_DESCRIPTION`` characters (one retry with the reason, as for other outputs).
"""

from __future__ import annotations

from mal_copilot.config import Settings
from mal_copilot.errors import LLMOutputError, MalCopilotError
from mal_copilot.lco.models import StageId
from mal_copilot.llm.base import CallContext, ImageInput, LLMClient, TextResult

#: Formats every supported provider accepts.
IMAGE_SUFFIXES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
}
EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp"}

SYSTEM_PROMPT = """You transcribe an image for a threat-modelling tool based on the Meta Attack
Language (MAL). Your text replaces the image: later steps never see the image itself, and a
human checks your text.
Write plain text (no Markdown headings, no tables) covering:
1. Every readable text, verbatim and in quotes: labels, names, IP addresses, versions, notes.
2. The components shown: networks and zones, hosts and devices, applications and services, data
   stores, people and roles, accounts, external parties - each with its label.
3. How they are connected: links, firewalls and other boundaries, direction and protocol if shown.
4. A legend, if there is one.
Describe only what is visible. Never add components, vulnerabilities, defenses or settings that the
image does not show. Mark uncertain readings with (?). If the image shows nothing relevant, say so.
Use the language of the text in the image (English if there is none). At most {cap} characters."""


class ImageRejected(MalCopilotError):
    """The upload is not a supported image or too large (HTTP 422)."""

    def __init__(self, message: str) -> None:
        super().__init__(message, "IMAGE_REJECTED")


def sniff(data: bytes) -> str | None:
    """Media type from the magic bytes, or ``None`` for anything that is not PNG/JPEG/GIF/WEBP."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def is_image_name(filename: str) -> bool:
    return any(filename.lower().endswith(suffix) for suffix in IMAGE_SUFFIXES)


def check_image(filename: str, data: bytes, settings: Settings) -> str:
    """Return the media type of a valid image upload; raise :class:`ImageRejected` otherwise."""
    if len(data) > settings.image_max_bytes:
        raise ImageRejected(
            f"{filename} has {len(data)} bytes; images may have at most {settings.image_max_bytes} bytes"
        )
    media_type = sniff(data)
    if media_type is None:
        raise ImageRejected(f"{filename} is not a PNG, JPEG, GIF or WEBP image")
    return media_type


def describe_image(
    llm: LLMClient,
    settings: Settings,
    *,
    run_id: str,
    stage: StageId,
    filename: str,
    data: bytes,
    media_type: str,
) -> TextResult:
    """Ask the vision model for a description; validate it deterministically (one retry)."""
    cap = settings.caps.image_description
    system = SYSTEM_PROMPT.format(cap=cap)
    prompt = f"Image file: {filename}\nDescribe this image as instructed."
    problem = ""
    for attempt in (1, 2):
        result = llm.generate_text(
            system=system,
            prompt=prompt + (f"\n\nYOUR PREVIOUS ANSWER WAS REJECTED: {problem}" if problem else ""),
            ctx=CallContext(run_id, stage, "image_description", attempt),
            model=settings.vision_model(),
            images=[ImageInput(data=data, media_type=media_type)],
        )
        text = result.text.strip()
        if not text:
            problem = "the description is empty"
        elif len(text) > cap:
            problem = f"the description has {len(text)} characters; write at most {cap}"
        else:
            return TextResult(text=text, usage=result.usage)
    raise LLMOutputError(result.text[:2000], f"image description rejected: {problem}")
