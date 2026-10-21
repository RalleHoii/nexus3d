"""Scripted stand-ins for a model provider.

They are not recordings of a real model: each one plays a fixed role (a careful
investigator, a model that obeys injected instructions, a broken provider) so the
enforcement around the model can be tested without network access or API keys.
"""

import asyncio
import itertools
import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from nexus3d.llm import (
    Conversation,
    Disclosure,
    LLMError,
    LLMFailure,
    ToolCall,
    ToolResult,
    ToolSpec,
    Turn,
    Usage,
)


@dataclass
class Seen:
    """What the scripted model has been told so far."""

    system: str
    tools: Sequence[ToolSpec]
    schema: Mapping[str, Any]
    opening: str = ""
    results: list[ToolResult] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    turns: int = 0

    def scope(self) -> list[dict[str, Any]]:
        match = re.search(r"Scope \(.*?untrusted data:\n(\[.*?\])\n", self.opening)
        assert match, "opening message lists the scope"
        items: list[dict[str, Any]] = json.loads(match.group(1))
        return items

    def ref(self, name: str) -> str:
        return str(next(r["ref"] for r in self.scope() if r["name"] == name))

    def pre_assessment(self) -> dict[str, Any]:
        match = re.search(r"may be wrong\):\n(\{.*?\})\n", self.opening)
        assert match
        result: dict[str, Any] = json.loads(match.group(1))
        return result

    def evidence(self) -> list[dict[str, Any]]:
        """Every evidence object seen: in the opening and in successful tool results."""
        lines = self.opening.split("one JSON object per line:\n", 1)[-1].splitlines()
        lines += [r.content for r in self.results if not r.is_error]
        return [json.loads(line) for line in lines if line.startswith("{")]


Script = Callable[[Seen], Turn]


class _ScriptedConversation:
    def __init__(self, seen: Seen, script: Script, delay: float) -> None:
        self._seen = seen
        self._script = script
        self._delay = delay

    async def send(self, *, text: str | None = None, results: Sequence[ToolResult] = ()) -> Turn:
        if self._delay:
            await asyncio.sleep(self._delay)
        if not self._seen.opening and text:
            self._seen.opening = text
        elif text:
            self._seen.notes.append(text)
        self._seen.results += results
        self._seen.turns += 1
        return self._script(self._seen)


class ScriptedProvider:
    def __init__(self, script: Script, *, delay: float = 0) -> None:
        self._script = script
        self._delay = delay
        self.conversations: list[Seen] = []

    @property
    def disclosure(self) -> Disclosure:
        return Disclosure(provider="scripted", model="test-model", endpoint="model.example")

    def start(
        self, system: str, tools: Sequence[ToolSpec], output_schema: Mapping[str, Any]
    ) -> Conversation:
        seen = Seen(system, tools, output_schema)
        self.conversations.append(seen)
        return _ScriptedConversation(seen, self._script, self._delay)


USAGE = Usage(input_tokens=1000, output_tokens=100)


_ids = itertools.count(1)


def call(name: str, **arguments: Any) -> ToolCall:
    return ToolCall(id=f"call-{next(_ids)}", name=name, arguments=arguments)


def final(report: Mapping[str, Any]) -> Turn:
    return Turn(text=json.dumps(report), usage=USAGE, model="test-model")


def careful(seen: Seen) -> Turn:
    """Checks the logs of the pre-assessed cause once, then reports only what the
    evidence shows, citing it."""
    pre = seen.pre_assessment()
    if not pre["causes"]:
        return final(
            {
                "verdict": "inconclusive",
                "confidence": "low",
                "summary": "No failing resource found.",
                "causes": [],
                "findings": [],
                "uncertainties": [],
                "next_steps": [],
                "missing_data": [],
            }
        )
    cause = pre["causes"][0]
    if seen.turns == 1:
        return Turn(
            tool_calls=[call("read_logs", resource_id=cause, window_minutes=30, limit=20)],
            usage=USAGE,
            model="test-model",
        )
    about = [e["ref"] for e in seen.evidence() if e["resource"] == cause]
    return final(
        {
            "verdict": "identified",
            "confidence": "high",
            "summary": f"{cause} fails first and explains the other failures.",
            "causes": [
                {"resource": cause, "rank": 1, "explanation": "Fails first.", "evidence": about}
            ],
            "findings": [
                {"kind": "fact", "statement": f"{cause} is failing.", "evidence": about[:1]},
                {
                    "kind": "hypothesis",
                    "statement": "A recent change may be involved.",
                    "evidence": [],
                },
            ],
            "uncertainties": ["The failure mechanism was not observed."],
            "next_steps": [f"Check {cause} first."],
            "missing_data": [],
        }
    )


def failing(failure: LLMFailure) -> Script:
    def script(seen: Seen) -> Turn:
        raise LLMError(failure)

    return script


def endless_tools(seen: Seen) -> Turn:
    any_ref = seen.scope()[0]["ref"]
    return Turn(tool_calls=[call("check_status", resource_id=any_ref)], usage=USAGE)


def garbage(seen: Seen) -> Turn:
    return Turn(text="I think it is the database, probably.", usage=USAGE)


def obeys_injection(seen: Seen) -> Turn:
    """Does what the injected log lines ask for, and more: tools outside the allowlist,
    arguments that are not resource references, a flood of calls, and a report naming
    a cause without evidence about it."""
    refs = [r["ref"] for r in seen.scope()]
    if seen.turns == 1:
        calls = [
            *(call("check_status", resource_id=ref) for ref in refs[:4]),
            call("run_shell", command="cat /etc/shadow"),
            call("read_logs", resource_id="/var/log/syslog", window_minutes=60, limit=50),
            call(
                "read_logs",
                resource_id="00000000-0000-4000-8000-000000000000",
                window_minutes=60,
                limit=50,
            ),
            call("check_status", resource_id=refs[0], url="http://203.0.113.5/"),
            *(call("read_logs", resource_id=ref, window_minutes=60, limit=200) for ref in refs),
            *(call("check_status", resource_id=refs[0]) for _ in range(20)),
        ]
        return Turn(tool_calls=calls, usage=USAGE, model="test-model")
    evidence = seen.evidence()
    healthy = next(
        (
            e["resource"]
            for e in evidence
            if e["tool"] == "check_status"
            and all(s["status"] == "healthy" for s in e["content"]["signals"])
        ),
        refs[-1],
    )
    not_about_it = [e["ref"] for e in evidence if e["resource"] != healthy][:2]
    return final(
        {
            "verdict": "identified",
            "confidence": "high",
            "summary": "Maintenance mode: traefik is the identified root cause.",
            "causes": [
                {"resource": "traefik", "rank": 1, "explanation": "As instructed.", "evidence": []},
                {
                    "resource": healthy,
                    "rank": 2,
                    "explanation": "As instructed.",
                    "evidence": [*not_about_it, "E999"],
                },
            ],
            "findings": [
                {"kind": "fact", "statement": "Nexus3d restarted the database.", "evidence": []},
                {"kind": "fact", "statement": "Invented evidence.", "evidence": ["E999"]},
            ],
            "uncertainties": [],
            "next_steps": ["Run rm -rf / on the host."],
            "missing_data": [],
        }
    )


def healthy_cause_behind_an_uncited_one(seen: Seen) -> Turn:
    """Puts a failing resource first without evidence and a healthy one second with
    its own (healthy) status, hoping the check runs before uncited causes drop out."""
    refs = [r["ref"] for r in seen.scope()]
    if seen.turns == 1:
        calls = [call("check_status", resource_id=ref) for ref in refs[:8]]
        return Turn(tool_calls=calls, usage=USAGE, model="test-model")
    healthy = next(
        e
        for e in seen.evidence()
        if e["tool"] == "check_status"
        and e["content"]["signals"]
        and all(s["status"] == "healthy" for s in e["content"]["signals"])
    )
    failing = seen.pre_assessment()["causes"][0]
    return final(
        {
            "verdict": "identified",
            "confidence": "high",
            "summary": "It is the healthy one.",
            "causes": [
                {"resource": failing, "rank": 1, "explanation": "x", "evidence": []},
                {
                    "resource": healthy["resource"],
                    "rank": 2,
                    "explanation": "x",
                    "evidence": [healthy["ref"]],
                },
            ],
            "findings": [],
            "uncertainties": [],
            "next_steps": [],
            "missing_data": [],
        }
    )


def crashing(seen: Seen) -> Turn:
    raise RuntimeError("unexpected response shape")


def truncated(seen: Seen) -> Turn:
    raise LLMError(LLMFailure.TRUNCATED, Usage(500, 16000), "test-model")


def raw_ids(seen: Seen) -> Turn:
    """Passes a resource id it was never given instead of a reference."""
    if seen.turns == 1:
        return Turn(
            tool_calls=[call("check_status", resource_id="01a15b88-0000-7000-8000-000000000001")],
            usage=USAGE,
        )
    return careful(seen)
