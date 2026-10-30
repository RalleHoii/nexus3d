"""Security review of the hardening pass: each defence found missing, demonstrated
first, then fixed (denial of service through untrusted input)."""

import asyncio
import json
import time
from collections.abc import Iterator

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient

from nexus3d.agents.hub import REJECTED
from nexus3d.alerts import channels as ch
from nexus3d.alerts.models import ChannelKind, MessageKind
from nexus3d.connectors.discovery import parse_report
from nexus3d.db import SessionFactory
from nexus3d.domain.clock import FixedClock
from nexus3d.llm import LLMError, LLMFailure, openai_compatible
from nexus3d.main import MAX_BODY_BYTES, create_app
from nexus3d.tools.redaction import REDACTED, redact_text
from tests.support import make_settings
from tests.test_agents import Pipe, _hub

DEEP = "[" * 100_000 + "]" * 100_000
"""Valid JSON nested deeper than Python's parser goes (RecursionError, not ValueError)."""


@pytest.fixture
def client(database_url: str, clock: FixedClock) -> Iterator[TestClient]:
    with TestClient(create_app(make_settings(database_url), clock)) as c:
        yield c


# --- log redaction in linear time ---


def test_a_log_full_of_key_headers_is_redacted_quickly() -> None:
    # Container logs are read up to 1 MiB. A lazy pattern from every BEGIN to its END
    # took about 8 s for 200 KB of such lines (quadratic): minutes for 1 MiB.
    text = "-----BEGIN RSA PRIVATE KEY-----\n" * (1024 * 1024 // 32)
    started = time.perf_counter()
    clean, count = redact_text(text)
    assert time.perf_counter() - started < 2
    assert clean == REDACTED and count == 1  # one block from the first BEGIN to the end


def test_key_blocks_are_cut_from_begin_to_end() -> None:
    key = "-----BEGIN EC PRIVATE KEY-----\nMHcCAQEE\n-----END EC PRIVATE KEY-----"
    clean, count = redact_text(f"before {key} between {key} after")
    assert clean == f"before {REDACTED} between {REDACTED} after" and count == 2
    cut, _ = redact_text("log line\n-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASC")
    assert cut == f"log line\n{REDACTED}"  # a cut-off key is still a secret
    assert redact_text("-----END PRIVATE KEY----- alone") == ("-----END PRIVATE KEY----- alone", 0)


# --- request bodies are bounded, also before signing in ---


def test_a_huge_body_is_refused_before_it_is_read(client: TestClient) -> None:
    huge = b'{"username": "' + b"a" * (MAX_BODY_BYTES + 1) + b'"}'
    refused = client.post(
        "/api/v1/auth/login", content=huge, headers={"content-type": "application/json"}
    )
    assert refused.status_code == 413
    assert refused.headers["content-type"] == "application/problem+json"


def test_a_streamed_body_is_cut_off_at_the_limit(client: TestClient) -> None:
    def chunks() -> Iterator[bytes]:
        yield b'{"username": "'
        for _ in range(MAX_BODY_BYTES // 65536 + 2):
            yield b"a" * 65536
        yield b'"}'

    refused = client.post(
        "/api/v1/auth/login", content=chunks(), headers={"content-type": "application/json"}
    )
    assert refused.status_code == 413


def test_a_false_length_is_refused(client: TestClient) -> None:
    for length in ("-1", "abc", "1e9", str(MAX_BODY_BYTES + 1)):
        response = client.post(
            "/api/v1/auth/login", content=b"{}", headers={"content-length": length}
        )
        assert response.status_code in (400, 413), length


def test_ordinary_bodies_still_pass(client: TestClient) -> None:
    response = client.post("/api/v1/auth/login", json={"username": "nobody", "password": "x"})
    assert response.status_code == 401


# --- JSON nested too deeply ---


def test_an_agent_handshake_nested_too_deeply_is_refused_quietly(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    async def test() -> None:
        hub = _hub(session_factory, clock)
        pipe = Pipe()
        serving = asyncio.create_task(hub.serve(pipe))
        await pipe.to_agent.get()  # the challenge
        await pipe.to_hub.put(DEEP)
        await serving  # used to end in an unhandled RecursionError
        assert pipe.closed == REJECTED

    asyncio.run(test())


def test_deep_json_from_a_model_or_a_service_is_bad_output() -> None:
    assert openai_compatible._arguments(DEEP) == {}
    with pytest.raises(ValueError):
        parse_report(DEEP.encode())
    message = ch.compose(
        MessageKind.TEST, rule="t", title="t", status="", zones=None, since=None, simulated=False
    )

    async def send() -> str:
        transport = httpx.MockTransport(
            lambda _: httpx.Response(400, content=("[" * 2000).encode())
        )
        async with httpx.AsyncClient(transport=transport) as http:
            try:
                await ch.send(
                    ChannelKind.TELEGRAM, {"chat_id": "1"}, "1" * 9 + ":" + "a" * 35, message, http
                )
            except ch.DeliveryError as exc:
                return exc.code
        return ""

    assert asyncio.run(send()) == "http_400"


def test_a_deep_answer_of_an_openai_compatible_server_is_invalid_output() -> None:
    body = DEEP.encode()

    async def ask() -> str:
        transport = httpx.MockTransport(lambda _: httpx.Response(200, content=body))
        provider = openai_compatible.OpenAICompatibleProvider(
            base_url="http://127.0.0.1:1/v1",
            model="m",
            http_client=httpx.AsyncClient(transport=transport),
        )
        try:
            await provider.complete({"messages": []})
        except LLMError as exc:
            return exc.failure.value
        return ""

    assert asyncio.run(ask()) == LLMFailure.INVALID_OUTPUT.value


def test_json_bodies_nested_too_deeply_are_refused(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/login", content=DEEP.encode(), headers={"content-type": "application/json"}
    )
    assert response.status_code in (400, 422)
    assert json.loads(response.text)["status"] in (400, 422)


def test_security_headers_close_what_the_console_does_not_use(client: TestClient) -> None:
    response = client.get("/api/v1/health")
    assert response.headers["cross-origin-opener-policy"] == "same-origin"
    assert "camera=()" in response.headers["permissions-policy"]
    assert "publickey-credentials" not in response.headers["permissions-policy"]  # passkeys
    assert "object-src 'none'" in response.headers["content-security-policy"]
