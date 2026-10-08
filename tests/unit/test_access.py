"""Access code of a publicly reachable deployment (D-033)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mal_copilot.api.access import COOKIE
from mal_copilot.api.app import create_app
from mal_copilot.config import get_settings
from mal_copilot.pipeline import build_copilots
from tests.unit.test_e2e_and_api import demo_settings

CODE = "a-long-random-access-code-1234567890"


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("MALC_ACCESS_TOKEN", CODE)
    monkeypatch.setattr("mal_copilot.api.access.FAILED_LOGIN_DELAY_S", 0)
    get_settings.cache_clear()
    copilots = build_copilots(demo_settings(tmp_path))
    # base_url https: the session cookie is marked Secure there, as behind Cloud Run
    yield TestClient(create_app(lambda: copilots), base_url="https://testserver")
    get_settings.cache_clear()


def test_api_requires_the_code(client: TestClient) -> None:
    response = client.get("/v1/runs")
    assert response.status_code == 401 and response.json()["code"] == "ACCESS_REQUIRED"
    assert client.post("/generate-mal", data={"prompt": "x"}).status_code == 401
    assert client.get("/v1/runs", headers={"X-Access-Token": "wrong"}).status_code == 401


def test_open_paths(client: TestClient) -> None:
    assert client.get("/health").status_code == 200
    assert client.get("/v1/session").json() == {"required": True, "authenticated": False}


@pytest.mark.parametrize("headers", [{"X-Access-Token": CODE}, {"Authorization": f"Bearer {CODE}"}])
def test_scripts_send_the_code_as_header(client: TestClient, headers: dict[str, str]) -> None:
    assert client.get("/v1/runs", headers=headers).status_code == 200


def test_browser_session_cookie(client: TestClient) -> None:
    denied = client.post("/v1/session", json={"token": "guess"})
    assert denied.status_code == 401 and denied.json()["code"] == "ACCESS_DENIED"
    response = client.post("/v1/session", json={"token": CODE})
    assert response.status_code == 200
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Secure" in cookie
    assert CODE not in cookie  # an HMAC, not the code itself
    assert client.get("/v1/runs").status_code == 200  # the cookie is sent from now on
    assert client.get("/v1/session").json()["authenticated"] is True
    client.delete("/v1/session")
    client.cookies.clear()
    assert client.get("/v1/runs").status_code == 401


def test_forged_cookie_is_rejected(client: TestClient) -> None:
    client.cookies.set(COOKIE, "0" * 64)
    assert client.get("/v1/runs").status_code == 401


def test_without_code_everything_stays_open(tmp_path: Path) -> None:
    get_settings.cache_clear()
    client = TestClient(create_app(lambda: build_copilots(demo_settings(tmp_path))))
    assert client.get("/v1/runs").status_code == 200
    assert client.get("/v1/session").json() == {"required": False, "authenticated": True}
