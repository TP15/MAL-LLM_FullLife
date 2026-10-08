"""Access code for a publicly reachable deployment (ADR D-033).

Identity-Aware Proxy needs a Google Cloud organization (or an own OAuth client) to admit users; a
researcher with a private Google account can instead deploy the service publicly and protect it with
an access code. If ``MALC_ACCESS_TOKEN`` is set, every API path (``/v1/...``, ``/generate-mal``)
requires it:

* the browser UI exchanges the code once for an ``HttpOnly``, ``SameSite=Strict`` session cookie
  (``POST /v1/session``), so that plain download links (exports, CSV, zip) work as well;
* scripts send it as ``X-Access-Token: <code>`` or ``Authorization: Bearer <code>``.

The cookie holds an HMAC of the code, not the code itself; comparisons are constant-time. ``/health``
and the static UI files stay open - they contain no run data. Without ``MALC_ACCESS_TOKEN`` nothing
changes (local development, IAP or IAM-protected deployments).
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, SecretStr

COOKIE = "malc_access"
PROTECTED_PREFIXES = ("/v1/", "/generate-mal")
OPEN_PATHS = {"/v1/session"}  # the login endpoint itself
COOKIE_MAX_AGE = 30 * 24 * 3600  # 30 days
FAILED_LOGIN_DELAY_S = 1.0  # slows down guessing; use a long random code anyway


class SessionBody(BaseModel):
    token: str


def _session_value(token: SecretStr) -> str:
    return hmac.new(token.get_secret_value().encode(), b"mal-copilot-session-v1", hashlib.sha256).hexdigest()


def _matches(candidate: str | None, token: SecretStr) -> bool:
    return candidate is not None and hmac.compare_digest(
        candidate.encode(), token.get_secret_value().encode()
    )


def authorized(request: Request, token: SecretStr) -> bool:
    header = request.headers.get("x-access-token")
    bearer = request.headers.get("authorization", "")
    if _matches(header, token):
        return True
    if bearer.lower().startswith("bearer ") and _matches(bearer[7:].strip(), token):
        return True
    cookie = request.cookies.get(COOKIE)
    return cookie is not None and hmac.compare_digest(cookie, _session_value(token))


def install(app: FastAPI, token: SecretStr | None) -> None:
    """Add the access check and the session endpoints (no-op checks if ``token`` is ``None``)."""

    @app.middleware("http")
    async def require_access(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        path = request.url.path
        if token is None or path in OPEN_PATHS or not path.startswith(PROTECTED_PREFIXES):
            return await call_next(request)
        if authorized(request, token):
            return await call_next(request)
        return JSONResponse(
            status_code=401,
            content={"code": "ACCESS_REQUIRED", "message": "an access code is required", "details": None},
        )

    @app.get("/v1/session")
    def session_status(request: Request) -> dict[str, bool]:
        return {"required": token is not None, "authenticated": token is None or authorized(request, token)}

    @app.post("/v1/session", response_model=None)
    async def login(body: SessionBody, request: Request) -> Response:
        if token is None:
            return JSONResponse({"required": False, "authenticated": True})
        if not _matches(body.token.strip(), token):
            await asyncio.sleep(FAILED_LOGIN_DELAY_S)
            return JSONResponse(
                status_code=401,
                content={"code": "ACCESS_DENIED", "message": "wrong access code", "details": None},
            )
        response = JSONResponse({"required": True, "authenticated": True})
        secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
        response.set_cookie(
            COOKIE,
            _session_value(token),
            max_age=COOKIE_MAX_AGE,
            httponly=True,
            secure=secure,
            samesite="strict",
            path="/",
        )
        return response

    @app.delete("/v1/session")
    def logout() -> Response:
        response = JSONResponse({"required": token is not None, "authenticated": token is None})
        response.delete_cookie(COOKIE, path="/")
        return response
