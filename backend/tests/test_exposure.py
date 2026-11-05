"""What Nexus3d shows before anyone signs in, and how its pages are cached (findings 3
to 5 of the test against a real installation, 2026-11-05)."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import nexus3d.main as main_module
from nexus3d import __version__
from nexus3d.domain.clock import FixedClock
from nexus3d.main import create_app
from tests.support import make_settings, sign_in

TOKEN = "metrics-token-for-tests-0123456789"


@pytest.fixture
def console(tmp_path: Path, database_url: str, clock: FixedClock) -> Iterator[TestClient]:
    web = tmp_path / "web"
    (web / "assets").mkdir(parents=True)
    (web / "index.html").write_text("<!doctype html><title>Nexus3d</title>")
    (web / "sw.js").write_text("self.addEventListener('push', () => {});")
    (web / "assets" / "TopologyScene-3f2a9c1d.js").write_text("export default 1;")
    settings = make_settings(database_url, web_dir=web, metrics_token=TOKEN)
    with TestClient(create_app(settings, clock)) as client:
        yield client


def test_the_page_is_checked_again_and_hashed_files_are_kept(console: TestClient) -> None:
    for path in ("/", "/index.html", "/sw.js"):
        assert console.get(path).headers["cache-control"] == "no-cache", path
    chunk = console.get("/assets/TopologyScene-3f2a9c1d.js")
    assert chunk.headers["cache-control"] == "public, max-age=31536000, immutable"


def test_no_inline_script_or_style(console: TestClient) -> None:
    """Finding 8 of 2026-11-05: style-src without 'unsafe-inline' (React positions the
    labels through the DOM, which the policy does not limit)."""
    policy = console.get("/").headers["content-security-policy"]
    assert "'unsafe-inline'" not in policy and "'unsafe-eval'" not in policy
    assert "style-src 'self';" in policy and "script-src 'self';" in policy


def test_no_api_description_by_default(console: TestClient) -> None:
    for path in ("/docs", "/redoc", "/openapi.json", "/api/docs", "/api/v1/openapi.json"):
        response = console.get(path)
        assert response.status_code == 404 or "Nexus3d</title>" in response.text, path
        assert "swagger" not in response.text.lower(), path
        assert '"openapi"' not in response.text, path


def test_the_api_description_on_request_for_administrators_only(
    database_url: str, clock: FixedClock
) -> None:
    settings = make_settings(database_url, api_docs=True)
    with TestClient(create_app(settings, clock)) as client:
        assert client.get("/api/docs").status_code == 401
        assert client.get("/api/v1/openapi.json").status_code == 401
        sign_in(client)
        page = client.get("/api/docs")
        document = client.get("/api/v1/openapi.json").json()
    assert page.status_code == 200
    assert "<script" not in page.text and "cdn." not in page.text
    assert "script-src 'self'" in page.headers["content-security-policy"]
    assert "GET /api/v1/topology" in page.text
    assert document["info"]["version"] == __version__


def test_health_tells_strangers_only_the_status(console: TestClient) -> None:
    assert console.get("/api/v1/health").json() == {"status": "ok"}
    with_token = console.get("/api/v1/health", headers={"Authorization": f"Bearer {TOKEN}"})
    assert with_token.json()["version"] == __version__
    wrong = console.get("/api/v1/health", headers={"Authorization": "Bearer wrong"})
    assert wrong.json() == {"status": "ok"}
    sign_in(console)
    assert console.get("/api/v1/health").json()["checks"] == {"database": "ok", "sync": "ok"}


def test_no_server_header(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    monkeypatch.setattr("uvicorn.run", lambda *a, **kw: seen.update(kw))
    main_module.serve()
    assert seen["server_header"] is False
