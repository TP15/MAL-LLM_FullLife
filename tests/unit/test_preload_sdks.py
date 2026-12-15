"""The provider SDKs are imported once before parallel threads start (D-079)."""

import sys

from mal_copilot.llm.providers import preload_sdks


def test_preload_imports_httpx_and_is_idempotent() -> None:
    preload_sdks()
    preload_sdks()
    httpx = sys.modules["httpx"]
    assert hasattr(httpx, "TimeoutException")
