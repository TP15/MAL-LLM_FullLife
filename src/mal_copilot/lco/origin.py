"""Where a gate event comes from (D-062).

A gate event records its ``origin``: ``api`` (web UI or another HTTP client), ``cli`` (command line) or
``eval`` (automatic approval by the evaluation engine, FR-12). The origin is a property of the calling
code path, not of the request body, so a client cannot claim to be the evaluation engine. The default is
``api``; the CLI and the evaluation engine set their origin with :func:`gate_origin`.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Literal

GateOrigin = Literal["api", "cli", "eval"]

#: Actor name of the evaluation engine's automatic approvals; reserved, refused from the API.
EVAL_ACTOR = "eval-auto"

_ORIGIN: ContextVar[GateOrigin] = ContextVar("gate_origin", default="api")


def current_origin() -> GateOrigin:
    return _ORIGIN.get()


def set_origin(origin: GateOrigin) -> None:
    """Set the origin for the rest of this context (CLI process)."""
    _ORIGIN.set(origin)


@contextmanager
def gate_origin(origin: GateOrigin) -> Iterator[None]:
    """Set the origin for the gate events of a block (e.g. one evaluation unit)."""
    token = _ORIGIN.set(origin)
    try:
        yield
    finally:
        _ORIGIN.reset(token)


class ApiOriginMiddleware:
    """ASGI middleware: everything an HTTP request does is of origin ``api`` (also inside worker threads,
    which copy the request's context)."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        token = _ORIGIN.set("api")
        try:
            await self.app(scope, receive, send)
        finally:
            _ORIGIN.reset(token)
