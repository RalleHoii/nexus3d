"""Testing the connection to the AI provider from the console: what the provider
answered, in its own (shortened, masked) words."""

import json
from collections.abc import Iterator

import httpx2
import pytest
from fastapi.testclient import TestClient

import nexus3d.api.v1.settings as settings_api
from nexus3d.domain.clock import FixedClock
from nexus3d.llm import Turn
from nexus3d.llm.openai_compatible import OpenAICompatibleProvider
from nexus3d.main import create_app
from tests.llm_fakes import USAGE, ScriptedProvider
from tests.support import make_settings, sign_in

KEY = "sk-or-v1-not-a-real-key-0123456789"


@pytest.fixture(autouse=True)
def fresh_limit() -> Iterator[None]:
    settings_api._TESTS.clear()
    yield
    settings_api._TESTS.clear()


def _openrouter(*responses: httpx2.Response) -> OpenAICompatibleProvider:
    queue = list(responses)
    client = httpx2.AsyncClient(transport=httpx2.MockTransport(lambda request: queue.pop(0)))
    return OpenAICompatibleProvider(
        "https://openrouter.ai/api/v1", "openai/gpt-test", KEY, http_client=client
    )


def _console(database_url: str, clock: FixedClock, provider: object) -> TestClient:
    return TestClient(create_app(make_settings(database_url), clock, assistant=provider))  # type: ignore[arg-type]


def test_a_working_connection_says_so(database_url: str, clock: FixedClock) -> None:
    ok = ScriptedProvider(lambda seen: Turn(text='{"ok": true}', usage=USAGE, model="m-served"))
    with _console(database_url, clock, ok) as client:
        sign_in(client)
        result = client.post("/api/v1/settings/assistant/test").json()
        audit = client.get("/api/v1/audit").json()["items"]
    assert result["ok"] and result["failure"] is None and result["model"] == "m-served"
    assert (result["input_tokens"], result["output_tokens"]) == (1000, 100)
    assert "infrastructure" not in ok.conversations[0].opening.lower()  # nothing about it sent
    assert any(e["detail"].startswith("AI connection tested: ok") for e in audit)


def test_too_few_credits_on_openrouter_are_named(database_url: str, clock: FixedClock) -> None:
    message = (
        "This request requires more credits, or fewer max_tokens. You requested up to "
        "16000 tokens, but can only afford 812. To increase, visit https://openrouter.ai/settings/credits"
    )
    provider = _openrouter(httpx2.Response(402, json={"error": {"message": message, "code": 402}}))
    with _console(database_url, clock, provider) as client:
        sign_in(client)
        result = client.post("/api/v1/settings/assistant/test").json()
    assert (result["ok"], result["failure"]) == (False, "payment_required")
    assert result["detail"].startswith("HTTP 402: This request requires more credits")
    assert result["endpoint"] == "openrouter.ai"
    assert KEY not in json.dumps(result)


def test_a_wrong_key_and_a_wrong_model_are_told_apart(database_url: str, clock: FixedClock) -> None:
    provider = _openrouter(
        httpx2.Response(401, json={"error": {"message": "No auth credentials found", "code": 401}}),
        httpx2.Response(
            404, json={"error": {"message": "openai/gpt-tset is not a valid model ID", "code": 404}}
        ),
    )
    with _console(database_url, clock, provider) as client:
        sign_in(client)
        first = client.post("/api/v1/settings/assistant/test").json()
        second = client.post("/api/v1/settings/assistant/test").json()
    assert (first["failure"], first["detail"]) == ("auth", "HTTP 401: No auth credentials found")
    assert second["failure"] == "not_found" and "not a valid model ID" in second["detail"]


def test_tests_are_limited_and_need_ai(
    database_url: str, clock: FixedClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    ok = ScriptedProvider(lambda seen: Turn(text='{"ok": true}', usage=USAGE))
    monkeypatch.setattr(settings_api, "TESTS_PER_MINUTE", 1)
    with _console(database_url, clock, ok) as client:
        sign_in(client)
        assert client.post("/api/v1/settings/assistant/test").status_code == 200
        assert client.post("/api/v1/settings/assistant/test").status_code == 429
        settings_api._TESTS.clear()
        client.put("/api/v1/settings/ai", json={"enabled": False})
        response = client.post("/api/v1/settings/assistant/test")
    assert response.status_code == 409 and "switched off" in response.text
