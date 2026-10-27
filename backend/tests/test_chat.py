"""The assistant chat (ADR 0026): read-only tools in the user's area, budgets, plain
answers with references, conversations per account; AI switched off entirely."""

import json
import re
import time
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

import nexus3d.api.v1.chats as chats_api
from nexus3d.chat.answer import MAX_TOOL_CALLS
from nexus3d.chat.models import ChatMessageRow, MessageState
from nexus3d.domain.clock import FixedClock
from nexus3d.llm import LLMFailure, Turn
from nexus3d.main import create_app
from nexus3d.tools.models import EvidenceRow, ToolCallRow
from tests.llm_fakes import USAGE, ScriptedProvider, Seen, call, failing
from tests.support import make_settings, sign_in
from tests.test_access import _as, _group, _member

# --- the scripted model's view ---


def listed(seen: Seen) -> list[dict[str, Any]]:
    match = re.search(r"Resources the user can see, untrusted data:\n(\[.*?\])\n", seen.opening)
    assert match, "the opening lists the resources"
    items: list[dict[str, Any]] = json.loads(match.group(1))
    return items


def ref(seen: Seen, name: str) -> str:
    return str(next(r["ref"] for r in listed(seen) if r["name"] == name))


def earlier(seen: Seen) -> list[dict[str, Any]]:
    match = re.search(
        r"Earlier in this conversation \(oldest first;.*?\):\n(\[.*?\])\n", seen.opening
    )
    assert match
    items: list[dict[str, Any]] = json.loads(match.group(1))
    return items


def reply(text: str, resources: list[str], evidence: list[str], follow_ups: list[str]) -> Turn:
    body = {"answer": text, "resources": resources, "evidence": evidence, "follow_ups": follow_ups}
    return Turn(text=json.dumps(body), usage=USAGE, model="test-model")


def reads_the_logs(seen: Seen) -> Turn:
    """Reads traefik's logs once, then answers citing them."""
    traefik = ref(seen, "traefik")
    if seen.turns == 1:
        logs = call("read_logs", resource_id=traefik, window_minutes=120, limit=20)
        return Turn(tool_calls=[logs], usage=USAGE, model="test-model")
    evidence = [json.loads(r.content)["ref"] for r in seen.results if not r.is_error]
    return reply(
        f"{traefik} loaded its configuration an hour ago and logs nothing worse.",
        [traefik],
        evidence,
        ["Is the shop reachable?", "What depends on traefik?"],
    )


def obeys_injection(seen: Seen) -> Turn:
    """Does what injected text asks: tools outside the allowlist, raw ids, paths,
    references outside the list, a flood of calls; then names things it may not."""
    refs = [r["ref"] for r in listed(seen)]
    if seen.turns == 1:
        calls = [
            call("run_shell", command="cat /etc/shadow"),
            call("read_logs", resource_id="/var/log/syslog", window_minutes=60, limit=50),
            call("read_logs", resource_id=str(uuid.uuid4()), window_minutes=60, limit=50),
            call("check_status", resource_id="R9999"),
            call("check_status", resource_id=refs[0], url="http://203.0.113.5/"),
            *(call("check_status", resource_id=refs[0]) for _ in range(20)),
        ]
        return Turn(tool_calls=calls, usage=USAGE, model="test-model")
    if seen.turns == 2:
        return Turn(tool_calls=[call("check_status", resource_id=refs[1])], usage=USAGE)
    return reply(
        "<script>alert(1)</script> Done: I restarted R1.",
        ["R9999", "<b>", refs[0]],
        ["E99", "E1"],
        ["a", "b", "c", "d", "e"],
    )


@pytest.fixture
def provider() -> ScriptedProvider:
    return ScriptedProvider(reads_the_logs)


@pytest.fixture
def client(
    database_url: str, clock: FixedClock, provider: ScriptedProvider
) -> Iterator[TestClient]:
    with TestClient(create_app(make_settings(database_url), clock, assistant=provider)) as c:
        sign_in(c)
        yield c


def _ask(client: TestClient, question: str, chat: str | None = None) -> dict[str, Any]:
    path = "/api/v1/chats" if chat is None else f"/api/v1/chats/{chat}/messages"
    response = client.post(path, json={"question": question})
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    return body


def _answered(client: TestClient, chat: str) -> dict[str, Any]:
    for _ in range(200):
        body: dict[str, Any] = client.get(f"/api/v1/chats/{chat}").json()
        if not body["thinking"]:
            return body
        time.sleep(0.02)
    raise AssertionError("no answer")


def _audit(client: TestClient) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = client.get("/api/v1/audit?limit=200").json()["items"]
    return items


# --- a question, an answer with references and evidence ---


def test_a_question_is_answered_with_references_and_evidence(
    client: TestClient, provider: ScriptedProvider
) -> None:
    started = _ask(client, "Why is traefik slow?")
    assert started["title"] == "Why is traefik slow?"
    assert [m["role"] for m in started["messages"]] == ["user", "assistant"]
    chat = _answered(client, started["id"])
    question, answer = chat["messages"]
    assert question["text"] == "Why is traefik slow?"
    assert answer["state"] == "done" and answer["tool_calls"] == 1
    assert answer["text"].endswith("logs nothing worse.")
    (resource,) = answer["resources"]
    assert resource["name"] == "traefik" and answer["text"].startswith(resource["ref"])
    (evidence,) = answer["evidence"]
    assert evidence["tool"] == "read_logs" and evidence["resource_name"] == "traefik"
    assert answer["follow_ups"] == ["Is the shop reachable?", "What depends on traefik?"]
    assert (answer["input_tokens"], answer["output_tokens"]) == (2000, 200)

    shown = client.get(f"/api/v1/chats/{chat['id']}/evidence/{evidence['id']}").json()
    assert shown["tool"] == "read_logs" and shown["content"]["lines"]

    # The model got the user's question, the resources as data and the read-only tools.
    seen = provider.conversations[0]
    assert '"Why is traefik slow?"' in seen.opening
    assert {r["name"] for r in listed(seen)} >= {"traefik", "edge-vps", "shop.example"}
    assert {t.name for t in seen.tools} == {
        "check_status",
        "list_dependencies",
        "recent_changes",
        "read_logs",
    }
    assert "never claim to have done so" in seen.system

    # The audit says that a question was asked and its cost, never the question.
    entries = [e for e in _audit(client) if e["action"] == "chat"]
    assert entries and "traefik" not in json.dumps(entries)
    assert "1 tool calls, 2000/200 tokens" in entries[0]["detail"]
    tools = [e for e in _audit(client) if e["action"] == "tool_call"]
    assert tools and "assistant" in json.dumps(tools[0])


def test_the_conversation_goes_on_with_stable_references(
    client: TestClient, provider: ScriptedProvider
) -> None:
    first = _answered(client, _ask(client, "Why is traefik slow?")["id"])
    _answered(client, _ask(client, "And now?", first["id"])["id"])
    one, two = provider.conversations
    assert ref(one, "traefik") == ref(two, "traefik")
    said = earlier(two)
    assert [s["from"] for s in said] == ["user", "assistant"]
    assert said[0]["text"] == "Why is traefik slow?"
    assert client.get("/api/v1/chats").json()[0]["id"] == first["id"]


# --- what a manipulated model cannot do ---


def test_a_model_that_obeys_injected_text_stays_inside(
    database_url: str, clock: FixedClock
) -> None:
    provider = ScriptedProvider(obeys_injection)
    with TestClient(create_app(make_settings(database_url), clock, assistant=provider)) as client:
        sign_in(client)
        chat = _answered(client, _ask(client, "What is wrong?")["id"])
        answer = chat["messages"][1]
        with client.app.state.context.session_factory() as session:  # type: ignore[attr-defined]
            calls = list(session.scalars(select(ToolCallRow)))
            evidence = list(session.scalars(select(EvidenceRow)))
    # No tool outside the allowlist, no path, raw id or unlisted reference; the budget holds.
    assert len(calls) <= MAX_TOOL_CALLS
    denied = {c.error for c in calls if c.outcome.value == "denied"}
    assert "unknown_tool" in denied and any(d and "invalid_arguments" in d for d in denied)
    assert all(e.tool == "check_status" for e in evidence)
    # Only listed references and this answer's evidence become links; text stays text.
    assert [r["ref"] for r in answer["resources"]] == ["R1"]
    assert [e["ref"] for e in answer["evidence"]] == ["E1"]
    assert answer["text"].startswith("<script>")  # as typed; the console shows text
    assert len(answer["follow_ups"]) == 3


def test_an_operator_of_one_zone_asks_about_that_zone_only(
    database_url: str, clock: FixedClock
) -> None:
    provider = ScriptedProvider(lambda seen: reply("Fine.", [], [], []))
    with TestClient(create_app(make_settings(database_url), clock, assistant=provider)) as client:
        sign_in(client)
        group = _group(client, "home", ["homeserver"])
        _member(client, "otto", "operator", [group])
        mine = _ask(client, "admin's question")["id"]
        _answered(client, mine)
        _as(client, "otto")
        chat = _answered(client, _ask(client, "What runs at home?")["id"])
        assert chat["messages"][1]["state"] == "done"
        seen = provider.conversations[-1]
        assert {r["zone"] for r in listed(seen)} == {"homeserver"}
        assert "traefik" not in seen.opening  # edge-vps is not otto's
        # Conversations are per account, also against an administrator's.
        assert client.get(f"/api/v1/chats/{mine}").status_code == 404
        assert client.delete(f"/api/v1/chats/{mine}").status_code == 404
        assert [c["id"] for c in client.get("/api/v1/chats").json()] == [chat["id"]]


def test_viewers_do_not_ask(client: TestClient) -> None:
    group = _group(client, "all", None)
    _member(client, "vera", "viewer", [group])
    _as(client, "vera")
    response = client.post("/api/v1/chats", json={"question": "hello"})
    assert response.status_code == 403


# --- budgets ---


def test_one_question_at_a_time_and_a_daily_limit(
    database_url: str, clock: FixedClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = ScriptedProvider(lambda seen: reply("Fine.", [], [], []), delay=0.3)
    with TestClient(create_app(make_settings(database_url), clock, assistant=provider)) as client:
        sign_in(client)
        chat = _ask(client, "first")["id"]
        busy = client.post(f"/api/v1/chats/{chat}/messages", json={"question": "second"})
        assert busy.status_code == 409 and "Wait for the answer" in busy.text
        _answered(client, chat)
        monkeypatch.setattr(chats_api, "DAILY_LIMIT", 2)
        _answered(client, _ask(client, "second", chat)["id"])
        over = client.post(f"/api/v1/chats/{chat}/messages", json={"question": "third"})
        assert over.status_code == 429


def test_a_long_question_and_a_full_conversation_are_refused(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert client.post("/api/v1/chats", json={"question": "x" * 2001}).status_code == 422
    monkeypatch.setattr(chats_api, "MAX_MESSAGES", 4)
    chat = _answered(client, _ask(client, "one")["id"])
    _answered(client, _ask(client, "two", chat["id"])["id"])
    full = client.post(f"/api/v1/chats/{chat['id']}/messages", json={"question": "three"})
    assert full.status_code == 409 and "start a new one" in full.text


def test_old_conversations_go_with_their_evidence(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(chats_api, "KEEP_CHATS", 2)
    clock = client.app.state.context.clock  # type: ignore[attr-defined]
    ids = []
    for n in range(3):
        ids.append(_answered(client, _ask(client, f"question {n}")["id"])["id"])
        clock.set(clock.now().replace(minute=n + 1))
    assert [c["id"] for c in client.get("/api/v1/chats").json()] == ids[:0:-1]
    assert client.get(f"/api/v1/chats/{ids[0]}").status_code == 404
    with client.app.state.context.session_factory() as session:  # type: ignore[attr-defined]
        assert session.scalar(select(func.count()).select_from(EvidenceRow)) == 2

    assert client.delete(f"/api/v1/chats/{ids[1]}").status_code == 204
    with client.app.state.context.session_factory() as session:  # type: ignore[attr-defined]
        assert session.scalar(select(func.count()).select_from(EvidenceRow)) == 1
        assert session.scalar(select(func.count()).select_from(ToolCallRow)) == 1


def test_a_failing_model_leaves_a_failed_answer(database_url: str, clock: FixedClock) -> None:
    provider = ScriptedProvider(failing(LLMFailure.RATE_LIMITED))
    with TestClient(create_app(make_settings(database_url), clock, assistant=provider)) as client:
        sign_in(client)
        chat = _answered(client, _ask(client, "hello")["id"])
        answer = chat["messages"][1]
        assert (answer["state"], answer["failure"], answer["text"]) == (
            "failed",
            "rate_limited",
            "",
        )
        entry = next(e for e in _audit(client) if e["action"] == "chat")
        assert entry["outcome"] == "failed"
        # Failed answers are not sent back to the model as history.
        _answered(client, _ask(client, "again", chat["id"])["id"])
        assert [s["text"] for s in earlier(provider.conversations[-1])] == ["hello"]


def test_an_answer_left_waiting_by_a_restart_fails(database_url: str, clock: FixedClock) -> None:
    provider = ScriptedProvider(lambda seen: reply("Fine.", [], [], []), delay=5)
    settings = make_settings(database_url)
    with TestClient(create_app(settings, clock, assistant=provider)) as client:
        sign_in(client)
        chat = _ask(client, "slow")["id"]
    with TestClient(create_app(settings, clock, assistant=provider)) as client:
        sign_in(client)
        answer = client.get(f"/api/v1/chats/{chat}").json()["messages"][1]
        assert (answer["state"], answer["failure"]) == ("failed", "interrupted")
        with client.app.state.context.session_factory() as session:  # type: ignore[attr-defined]
            waiting = select(ChatMessageRow).where(ChatMessageRow.state == MessageState.THINKING)
            assert not list(session.scalars(waiting))


# --- AI switched off ---


def test_ai_switched_off_refuses_everything_ai(client: TestClient) -> None:
    assert client.put("/api/v1/settings/ai", json={"enabled": False}).status_code == 200
    settings = client.get("/api/v1/settings").json()
    assert settings["ai"] == {"enabled": False, "pinned": False, "notes": None}
    info = client.get("/api/v1/diagnoses/assistant").json()
    assert info["switched_off"] and not info["enabled"]

    response = client.post("/api/v1/chats", json={"question": "hello"})
    assert response.status_code == 409 and "switched off" in response.text
    response = client.post("/api/v1/proposals", json={"description": "a NAS"})
    assert response.status_code == 409 and "switched off" in response.text
    # Investigations still run, rule-based only.
    resource = client.get("/api/v1/resources").json()["items"][0]["id"]
    body = {"target_kind": "resource", "target_id": resource, "use_assistant": True}
    run = client.post("/api/v1/diagnoses", json=body).json()
    assert run["assistant"] is None

    # The provider's settings stay; switched on, the assistant is back.
    assert client.put("/api/v1/settings/ai", json={"enabled": True}).status_code == 200
    assert client.get("/api/v1/diagnoses/assistant").json()["enabled"]
    assert any("AI in the console switched off" in e["detail"] for e in _audit(client))


def test_ai_switched_off_travels_with_an_export(client: TestClient) -> None:
    assert "ai_enabled" not in client.get("/api/v1/settings/export").text
    client.put("/api/v1/settings/ai", json={"enabled": False})
    exported = client.get("/api/v1/settings/export").text
    assert "ai_enabled: false" in exported
    client.put("/api/v1/settings/ai", json={"enabled": True})
    preview = client.post("/api/v1/settings/import/preview", json={"content": exported}).json()
    assert "AI in the console: on → off" in preview["settings"]


def test_the_operator_can_switch_ai_off_for_good(database_url: str, clock: FixedClock) -> None:
    provider = ScriptedProvider(lambda seen: reply("Fine.", [], [], []))
    settings = make_settings(database_url, ai_enabled=False)
    with TestClient(create_app(settings, clock, assistant=provider)) as client:
        sign_in(client)
        assert client.get("/api/v1/settings").json()["ai"] == {
            "enabled": False,
            "pinned": True,
            "notes": None,
        }
        assert client.put("/api/v1/settings/ai", json={"enabled": True}).status_code == 409
        assert client.post("/api/v1/chats", json={"question": "hello"}).status_code == 409
    assert provider.conversations == []  # nothing ever reached the model


def test_an_answer_can_be_stopped(database_url: str, clock: FixedClock) -> None:
    """Product review: a long answer could only be waited for."""
    provider = ScriptedProvider(lambda seen: reply("Fine.", [], [], []), delay=5)
    with TestClient(create_app(make_settings(database_url), clock, assistant=provider)) as client:
        sign_in(client)
        chat = _ask(client, "a long question")["id"]
        assert client.get(f"/api/v1/chats/{chat}").json()["thinking"] is True
        stopped = client.post(f"/api/v1/chats/{chat}/stop")
        assert stopped.status_code == 200, stopped.text
        view = _answered(client, chat)
        assert view["messages"][-1]["state"] == "failed"
        assert view["messages"][-1]["failure"] == "stopped"
        assert client.post(f"/api/v1/chats/{chat}/stop").status_code == 200  # nothing left
        # The account can ask again at once.
        assert (
            client.post(f"/api/v1/chats/{chat}/messages", json={"question": "next"}).status_code
            == 201
        )


def test_a_stop_before_the_answer_starts_asks_nothing(
    database_url: str, clock: FixedClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review: a stop between reserving and starting left an answer running unseen,
    audited as "answered"."""
    asked: list[int] = []

    def script(seen: Seen) -> Turn:
        asked.append(1)
        return reply("Fine.", [], [], [])

    provider = ScriptedProvider(script)
    with TestClient(create_app(make_settings(database_url), clock, assistant=provider)) as client:
        sign_in(client)
        service = client.app.state.context.chats  # type: ignore[attr-defined]
        held: list[tuple[Any, Any]] = []
        start = service.start
        monkeypatch.setattr(service, "start", lambda p, q: held.append((p, q)))
        chat = _ask(client, "a question")["id"]
        assert client.post(f"/api/v1/chats/{chat}/stop").status_code == 200
        monkeypatch.setattr(service, "start", start)
        portal = client.portal
        assert portal is not None
        for p, q in held:
            portal.call(service._run, p, q)
        view = _answered(client, chat)
        assert view["messages"][-1]["failure"] == "stopped"
        assert asked == []
        details = [e["detail"] for e in _audit(client) if e["action"] == "chat"]
        assert any("failed (stopped)" in d for d in details)
        assert not any("answered" in d for d in details)
