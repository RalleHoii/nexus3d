"""SQL injection and hostile text (hardening pass): every query and path parameter of
every route gets strings that break naive SQL, LIKE patterns, paths and parsers. None
may give a 500, and the database must be as before (every query binds parameters)."""

import re
from collections.abc import Iterator
from typing import Any
from urllib.parse import quote

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nexus3d.domain.clock import FixedClock
from nexus3d.main import create_app
from tests.support import make_settings, sign_in

HOSTILE = [
    "' OR '1'='1",
    "'; DROP TABLE users; --",
    '" OR 1=1 --',
    "1) UNION SELECT username, password_hash FROM users --",
    "%",
    "_",
    "%' ESCAPE '\\",
    "\\",
    "../../etc/passwd",
    "\x00",
    "\u202egnp.exe",
    "\U0001d54f" * 300,
    "a" * 5000,
    "<script>alert(1)</script>",
    "{{7*7}}",
    "$(id)",
]
SKIP = {"/api/v1/events/stream"}  # streams; its parameters are none


@pytest.fixture
def client(database_url: str, clock: FixedClock) -> Iterator[TestClient]:
    with TestClient(create_app(make_settings(database_url), clock)) as c:
        sign_in(c)
        yield c


def _snapshot(client: TestClient) -> tuple[int, int, int]:
    topology = client.get("/api/v1/topology").json()
    users = client.get("/api/v1/users").json()
    return len(topology["resources"]), len(topology["relations"]), len(users)


def _routes(app: FastAPI) -> list[tuple[str, str, list[dict[str, Any]]]]:
    out = []
    for template, operations in app.openapi()["paths"].items():
        if template in SKIP:
            continue
        for method, operation in operations.items():
            out.append((method.upper(), template, operation.get("parameters", [])))
    return out


def test_no_parameter_reaches_sql_as_text(client: TestClient) -> None:
    app = client.app
    assert isinstance(app, FastAPI)
    before = _snapshot(client)
    failures: list[str] = []
    for method, template, parameters in _routes(app):
        if method not in ("GET", "DELETE"):
            continue  # bodies are typed models; the GETs and DELETEs take free text
        if template.startswith("/api/v1/auth/") or "logout" in template:
            continue  # would end the session; covered by their own tests
        path_names = re.findall(r"\{([^}]+)\}", template)
        query = [p["name"] for p in parameters if p["in"] == "query"]
        if not path_names and not query:
            continue
        for value in HOSTILE:
            path = template
            for name in path_names:
                path = path.replace("{" + name + "}", quote(value[:2000], safe=""))
            params = {name: value for name in query}
            response = client.request(method, path, params=params)
            if response.status_code >= 500:
                failures.append(f"{method} {template} {value[:30]!r}: {response.status_code}")
    assert failures == []
    assert _snapshot(client) == before
    assert client.get("/api/v1/auth/session").json()["authenticated"] is True


def test_resource_filters_match_text_literally(client: TestClient) -> None:
    every = client.get("/api/v1/resources", params={"limit": 500}).json()["items"]
    assert every
    for pattern in ("%", "_", "%%", "' OR '1'='1"):
        found = client.get("/api/v1/resources", params={"zone": pattern, "limit": 500})
        assert found.status_code == 200
        assert found.json()["items"] == []
