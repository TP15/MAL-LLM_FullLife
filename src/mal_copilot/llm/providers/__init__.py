"""Provider clients (Gemini, Claude, OpenAI); each imports its SDK lazily (optional dependencies)."""

from __future__ import annotations

import contextlib
import importlib
import threading

#: The provider SDKs and their shared HTTP library, in dependency order.
_SDK_MODULES = ("httpx", "google.genai", "google.genai.errors", "google.genai.types", "openai", "anthropic")
_preloaded = False
_preload_lock = threading.Lock()


def preload_sdks() -> None:
    """Import the installed provider SDKs once, in the calling thread (D-084).

    The clients import their SDK on first use. When the first calls of several providers run in
    parallel threads (evaluation judges, concurrent units), the SDKs import ``httpx`` concurrently and
    Python's import-deadlock detection can hand one thread a partially initialised module
    ("module 'httpx' has no attribute 'TimeoutException'"). Call this before starting such threads.
    """
    global _preloaded
    with _preload_lock:
        if _preloaded:
            return
        for name in _SDK_MODULES:
            # an optional extra that is not installed: that provider is unavailable anyway
            with contextlib.suppress(ImportError):
                importlib.import_module(name)
        _preloaded = True
