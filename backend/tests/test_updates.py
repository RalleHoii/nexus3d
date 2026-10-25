"""The update notice (ADR 0032): opt-in, one fixed request, nothing about this
installation sent, nothing from the answer trusted beyond a version and a link."""

import asyncio
import json
from collections.abc import Iterator

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient

from nexus3d.domain.clock import FixedClock
from nexus3d.main import create_app
from nexus3d.updates import LATEST, RELEASES, UpdateChecker, newer, read_release
from tests.support import make_settings, sign_in


def test_what_counts_as_newer() -> None:
    assert newer("v0.2.0", "0.1.0")
    assert newer("0.1.0", "0.1.0.dev0")  # the release after its pre-release
    assert not newer("v0.1.0", "0.1.0")
    assert not newer("v0.0.9", "0.1.0.dev0")
    assert not newer("v1.0", "0.1.0") and not newer("latest", "0.1.0")


def test_only_a_version_and_a_link_of_this_repository_are_taken() -> None:
    good = {"tag_name": "v0.2.0", "html_url": f"{RELEASES}tag/v0.2.0"}
    assert read_release(good) is not None and read_release(good).url == good["html_url"]  # type: ignore[union-attr]
    foreign = read_release({"tag_name": "v0.2.0", "html_url": "https://evil.example/x"})
    assert foreign is not None and foreign.url == RELEASES
    assert read_release({"tag_name": "<script>", "html_url": RELEASES}) is None
    assert read_release({"tag_name": "v0.2.0", "draft": True}) is None
    assert read_release({"tag_name": "v0.2.0", "prerelease": True}) is None
    assert read_release(["v0.2.0"]) is None


def _checker(clock: FixedClock, handler: object) -> UpdateChecker:
    transport = httpx.MockTransport(handler)  # type: ignore[arg-type]
    return UpdateChecker(
        lambda: None,  # type: ignore[arg-type,return-value]
        clock,
        pinned=True,
        http=lambda: httpx.AsyncClient(transport=transport),
    )


def test_one_fixed_request_without_anything_about_this_installation(clock: FixedClock) -> None:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"tag_name": "v9.0.0", "html_url": f"{RELEASES}tag/v9.0.0"})

    status = asyncio.run(_checker(clock, answer).check())
    assert status.latest is not None and status.latest.version == "9.0.0" and not status.failed
    (request,) = seen
    assert str(request.url) == LATEST and request.method == "GET"
    assert request.headers["user-agent"] == "Nexus3d"  # no version, no id
    assert "cookie" not in request.headers and "authorization" not in request.headers


def test_failures_keep_what_was_known(clock: FixedClock) -> None:
    replies = iter([
        httpx.Response(200, json={"tag_name": "v9.0.0", "html_url": RELEASES}),
        httpx.Response(500),
        httpx.Response(200, content=b"x" * 300_000),
        httpx.Response(404),
    ])  # fmt: skip
    checker = _checker(clock, lambda _: next(replies))
    asyncio.run(checker.check())
    failed = asyncio.run(checker.check())
    assert failed.failed and failed.latest is not None and failed.latest.version == "9.0.0"
    too_big = asyncio.run(checker.check())
    assert too_big.failed
    none_yet = asyncio.run(checker.check())
    assert none_yet.latest is None and not none_yet.failed


@pytest.fixture
def client(database_url: str, clock: FixedClock) -> Iterator[TestClient]:
    with TestClient(create_app(make_settings(database_url), clock)) as c:
        sign_in(c)
        yield c


def test_administrators_switch_it_on_and_see_a_newer_release(client: TestClient) -> None:
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        return httpx.Response(200, json={"tag_name": "v9.0.0", "html_url": f"{RELEASES}tag/v9.0.0"})

    checker = client.app.state.context.updates  # type: ignore[attr-defined]
    checker._http = lambda: httpx.AsyncClient(transport=httpx.MockTransport(answer))
    first = client.get("/api/v1/updates").json()
    assert first["enabled"] is False and first["latest"] is None and asked == []  # opt-in
    on = client.put("/api/v1/updates", json={"enabled": True})
    assert on.status_code == 200, on.text
    view = on.json()
    assert view["enabled"] is True and view["newer"] is True and view["latest"] == "9.0.0"
    assert view["url"] == f"{RELEASES}tag/v9.0.0" and asked == [LATEST]
    audit = json.dumps(client.get("/api/v1/audit?limit=20").json())
    assert "update check switched on" in audit


def test_the_operator_can_fix_it(database_url: str, clock: FixedClock) -> None:
    settings = make_settings(database_url, update_check=False)
    with TestClient(create_app(settings, clock)) as client:
        sign_in(client)
        assert client.get("/api/v1/updates").json()["pinned"] is True
        assert client.put("/api/v1/updates", json={"enabled": True}).status_code == 409
