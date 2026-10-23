"""Findings of the independent review of the assistant chat and the AI switch
(ADR 0026); each test fails without its fix."""

import contextlib
import json
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

import nexus3d.api.v1.chats as chats_api
from nexus3d.api import scope as area
from nexus3d.chat.answer import CONTEXT_INCIDENTS
from nexus3d.chat.models import ChatMessageRow, ChatRow, MessageState
from nexus3d.domain import IncidentState, MemberRole, Status
from nexus3d.domain.clock import FixedClock
from nexus3d.incidents.models import IncidentMemberRow, IncidentRow
from nexus3d.inventory.models import ResourceRow
from nexus3d.llm import Turn
from nexus3d.main import create_app
from nexus3d.tools.models import EvidenceRow, ToolCallRow
from tests import llm_fakes
from tests.llm_fakes import USAGE, ScriptedProvider, Seen, call
from tests.support import make_settings, sign_in
from tests.test_access import _as, _as_admin, _group, _member
from tests.test_chat import listed


def reply(text: str = "Fine.") -> Turn:
    body = {"answer": text, "resources": [], "evidence": [], "follow_ups": []}
    return Turn(text=json.dumps(body), usage=USAGE, model="test-model")


def _ask(client: TestClient, question: str, chat: str | None = None) -> Any:
    path = "/api/v1/chats" if chat is None else f"/api/v1/chats/{chat}/messages"
    return client.post(path, json={"question": question})


def _answered(client: TestClient, chat: str) -> dict[str, Any]:
    for _ in range(400):
        body: dict[str, Any] = client.get(f"/api/v1/chats/{chat}").json()
        if not body["thinking"]:
            return body
        time.sleep(0.02)
    raise AssertionError("no answer")


@pytest.fixture
def provider() -> ScriptedProvider:
    return ScriptedProvider(lambda seen: reply())


@pytest.fixture
def client(
    database_url: str, clock: FixedClock, provider: ScriptedProvider
) -> Iterator[TestClient]:
    with TestClient(create_app(make_settings(database_url), clock, assistant=provider)) as c:
        sign_in(c)
        yield c


# --- H1: the day's limit survives deleted and forgotten conversations ---


def test_the_daily_limit_holds_when_every_question_starts_a_conversation(
    client: TestClient, provider: ScriptedProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(chats_api, "DAILY_LIMIT", 5)
    monkeypatch.setattr(chats_api, "KEEP_CHATS", 2)
    clock = client.app.state.context.clock  # type: ignore[attr-defined]
    accepted = 0
    for n in range(8):
        response = _ask(client, f"question {n}")
        if response.status_code == 201:
            accepted += 1
            _answered(client, response.json()["id"])
        clock.set(clock.now().replace(second=n + 1))
    assert accepted == 5 and len(provider.conversations) == 5


def test_the_daily_limit_holds_after_deleting_conversations(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(chats_api, "DAILY_LIMIT", 2)
    for _ in range(2):
        chat = _ask(client, "q").json()["id"]
        _answered(client, chat)
        assert client.delete(f"/api/v1/chats/{chat}").status_code == 204
    assert _ask(client, "third").status_code == 429
    # A day later the account may ask again.
    clock = client.app.state.context.clock  # type: ignore[attr-defined]
    clock.set(clock.now() + timedelta(hours=25))
    assert _ask(client, "tomorrow").status_code == 201


# --- H2: one question at a time, also for two requests at the same moment ---


def test_two_questions_of_one_account_at_once(
    database_url: str, clock: FixedClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = ScriptedProvider(lambda seen: reply(), delay=1.0)
    with TestClient(create_app(make_settings(database_url), clock, assistant=provider)) as client:
        sign_in(client)
        first = _answered(client, _ask(client, "first").json()["id"])["id"]
        other = _answered(client, _ask(client, "other").json()["id"])["id"]
        # Both requests would pass the checks before either writes.
        barrier = threading.Barrier(2, timeout=2)
        real = area.visible_ids

        def meet(session: Any, user: Any) -> Any:
            # With the fix the other request waits for the lock: the barrier breaks.
            with contextlib.suppress(threading.BrokenBarrierError):
                barrier.wait()
            return real(session, user)

        monkeypatch.setattr(area, "visible_ids", meet)
        with ThreadPoolExecutor(2) as pool:
            a = pool.submit(_ask, client, "A", first)
            b = pool.submit(_ask, client, "B", other)
            codes = sorted([a.result().status_code, b.result().status_code])
        monkeypatch.setattr(area, "visible_ids", real)
        with client.app.state.context.session_factory() as session:  # type: ignore[attr-defined]
            waiting = session.scalar(
                select(func.count())
                .select_from(ChatMessageRow)
                .where(ChatMessageRow.state == MessageState.THINKING)
            )
        assert codes == [201, 409] and waiting == 1


# --- H3 / M2: switched off, also running work stops asking the provider ---


def test_switching_ai_off_stops_a_running_answer(database_url: str, clock: FixedClock) -> None:
    def many_turns(seen: Seen) -> Turn:
        if seen.turns < 5:
            return Turn(tool_calls=[call("nothing")], usage=USAGE, model="test-model")
        return reply("still answered after AI was switched off")

    provider = ScriptedProvider(many_turns, delay=0.3)
    with TestClient(create_app(make_settings(database_url), clock, assistant=provider)) as client:
        sign_in(client)
        chat = _ask(client, "hello").json()["id"]
        time.sleep(0.4)
        assert client.put("/api/v1/settings/ai", json={"enabled": False}).status_code == 200
        turns = provider.conversations[0].turns
        answer = _answered(client, chat)["messages"][1]
        assert provider.conversations[0].turns <= turns + 1  # at most the one under way
        assert (answer["state"], answer["failure"]) == ("failed", "switched_off")


def test_switching_ai_off_stops_the_ai_stage_of_an_investigation(
    database_url: str, clock: FixedClock
) -> None:
    provider = ScriptedProvider(llm_fakes.careful, delay=0.5)
    with TestClient(create_app(make_settings(database_url), clock, provider)) as client:
        sign_in(client)
        clock.set(clock.now() + timedelta(seconds=5))
        client.put("/api/v1/simulation/faults/database-outage")
        items = client.get("/api/v1/resources", params={"limit": 500}).json()["items"]
        rid = next(r["id"] for r in items if r["external_id"] == "site-cloud")
        body = {"target_kind": "resource", "target_id": rid}
        run = client.post("/api/v1/diagnoses", json=body).json()
        assert client.put("/api/v1/settings/ai", json={"enabled": False}).status_code == 200
        turns = sum(c.turns for c in provider.conversations)
        while client.get(f"/api/v1/diagnoses/{run['id']}").json()["state"] in (
            "queued",
            "running",
        ):
            time.sleep(0.05)
        done = client.get(f"/api/v1/diagnoses/{run['id']}").json()
    assert sum(c.turns for c in provider.conversations) <= turns + 1
    assert done["report"]["author"] == "rules"  # the rule-based report stands


# --- L1: the area's incidents first, then the limit ---


def test_own_incidents_are_not_crowded_out(database_url: str, clock: FixedClock) -> None:
    with TestClient(create_app(make_settings(database_url), clock)) as client:
        sign_in(client)
        factory = client.app.state.context.session_factory  # type: ignore[attr-defined]
        now = clock.now()
        with factory() as session, session.begin():
            rows = list(session.scalars(select(ResourceRow)))
            home = [r for r in rows if r.zone == "homeserver"]
            other = next(r for r in rows if r.zone != "homeserver")

            def incident(title: str, member: ResourceRow, age: timedelta) -> None:
                row = IncidentRow(
                    title=title,
                    state=IncidentState.OPEN,
                    severity=Status.DOWN,
                    opened_at=now - age,
                    updated_at=now,
                )
                session.add(row)
                session.flush()
                session.add(
                    IncidentMemberRow(
                        incident_id=row.id,
                        resource_id=member.id,
                        role=MemberRole.SUSPECTED_ORIGIN,
                        status=Status.DOWN,
                        joined_at=now,
                    )
                )

            incident("home is down", home[0], timedelta(hours=2))
            for n in range(CONTEXT_INCIDENTS):
                incident(f"elsewhere {n}", other, timedelta(minutes=n))
        with factory() as session:
            got = chats_api._incidents(session, {r.id for r in home}, {})
    assert "home is down" in [i["title"] for i in got]


# --- L2: an account's chat evidence goes with the account ---


def test_deleting_an_account_takes_its_chat_evidence(database_url: str, clock: FixedClock) -> None:
    def reads(seen: Seen) -> Turn:
        if seen.turns == 1:
            ref = listed(seen)[0]["ref"]
            logs = call("read_logs", resource_id=ref, window_minutes=60, limit=20)
            return Turn(tool_calls=[logs], usage=USAGE)
        return reply("ok")

    provider = ScriptedProvider(reads)
    with TestClient(create_app(make_settings(database_url), clock, assistant=provider)) as client:
        sign_in(client)
        _member(client, "otto", "operator", [_group(client, "all", None)])
        _as(client, "otto")
        _answered(client, _ask(client, "logs?").json()["id"])
        _as_admin(client)
        otto = next(u["id"] for u in client.get("/api/v1/users").json() if u["username"] == "otto")
        assert client.delete(f"/api/v1/users/{otto}").status_code == 204
        with client.app.state.context.session_factory() as session:  # type: ignore[attr-defined]
            counts = [
                session.scalar(select(func.count()).select_from(t))
                for t in (ChatRow, EvidenceRow, ToolCallRow)
            ]
    assert counts == [0, 0, 0]


# --- L5: a blank question is refused ---


def test_a_blank_question_is_refused(client: TestClient, provider: ScriptedProvider) -> None:
    assert _ask(client, "   \n  ").status_code == 422
    assert provider.conversations == []
