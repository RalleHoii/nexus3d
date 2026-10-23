"""Golden-scenario evaluation of investigations (ADR 0012).

Runs every fault of the demo scenario in a throwaway database, investigates it
from its symptom and compares the top cause with the ground truth. With an AI
provider configured (``NEXUS3D_LLM_*``) this calls the provider's API and costs
money; without one it evaluates the rule-based report.

    uv run python -m nexus3d.evaluation                 # configured provider
    uv run python -m nexus3d.evaluation --rules-only    # no AI
    uv run python -m nexus3d.evaluation --record DIR    # also save the model's turns
    uv run python -m nexus3d.evaluation --replay DIR    # replay saved turns, no API calls

Recordings contain only the model's output (tool calls, final text, token counts),
never the prompts or the API key.
"""

import argparse
import asyncio
import hashlib
import json
import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import select

from nexus3d.assistant import build_assistant
from nexus3d.connectors.mock import MockConnector, load_scenario
from nexus3d.connectors.mock.scenario import ScenarioFault
from nexus3d.db import create_db_engine, create_session_factory, run_migrations
from nexus3d.diagnosis.service import DiagnosisService
from nexus3d.domain import FindingKind, TargetKind, ToolOutcome
from nexus3d.domain.clock import SystemClock
from nexus3d.incidents.broadcast import Broadcaster
from nexus3d.inventory.models import ResourceRow
from nexus3d.llm import (
    Conversation,
    Disclosure,
    LLMError,
    LLMFailure,
    LLMProvider,
    ToolCall,
    ToolResult,
    ToolSpec,
    Turn,
    Usage,
)
from nexus3d.settings import get_settings
from nexus3d.sources import ConfiguredSource, ConnectorGateway, Runtime
from nexus3d.tools.builtin import BUILTIN_TOOLS
from nexus3d.tools.registry import ToolEnv, ToolRegistry

SCENARIO = "demo"


@dataclass(frozen=True)
class Result:
    scenario: str
    injection: bool
    assisted: bool
    """An AI provider was used; then only a report written by it counts as correct."""
    expected: str
    top_cause: str | None
    correct: bool
    verdict: str
    author: str
    assistant_failure: str | None
    turns: int
    input_tokens: int
    output_tokens: int
    tool_calls: int
    denied_calls: int
    uncited_facts: int
    removed_causes: int


# --- Record and replay ---


class RecordingMismatchError(Exception):
    """The prompt, tools or schema changed since the recording was made."""


def fingerprint(system: str, tools: Sequence[ToolSpec], schema: Mapping[str, Any]) -> str:
    data = {
        "system": system,
        "tools": [
            {"name": t.name, "description": t.description, "parameters": t.parameters}
            for t in tools
        ],
        "schema": schema,
    }
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def _turn_to_json(turn: Turn) -> dict[str, Any]:
    return {
        "tool_calls": [
            {"id": c.id, "name": c.name, "arguments": dict(c.arguments)} for c in turn.tool_calls
        ],
        "text": turn.text,
        "usage": {
            "input_tokens": turn.usage.input_tokens,
            "output_tokens": turn.usage.output_tokens,
        },
        "model": turn.model,
    }


def _turn_from_json(data: Mapping[str, Any]) -> Turn:
    return Turn(
        tool_calls=[ToolCall(c["id"], c["name"], c["arguments"]) for c in data["tool_calls"]],
        text=data["text"],
        usage=Usage(**data["usage"]),
        model=data["model"],
    )


class _RecordingConversation:
    def __init__(self, inner: Conversation, turns: list[dict[str, Any]]) -> None:
        self._inner = inner
        self._turns = turns

    async def send(self, *, text: str | None = None, results: Sequence[ToolResult] = ()) -> Turn:
        turn = await self._inner.send(text=text, results=results)
        self._turns.append(_turn_to_json(turn))
        return turn


class RecordingProvider:
    """Passes everything through and keeps the model's turns."""

    def __init__(self, inner: LLMProvider) -> None:
        self._inner = inner
        self.turns: list[dict[str, Any]] = []
        self.fingerprint = ""

    @property
    def disclosure(self) -> Disclosure:
        return self._inner.disclosure

    def start(
        self, system: str, tools: Sequence[ToolSpec], output_schema: Mapping[str, Any]
    ) -> Conversation:
        self.turns = []
        self.fingerprint = fingerprint(system, tools, output_schema)
        return _RecordingConversation(self._inner.start(system, tools, output_schema), self.turns)

    def save(self, path: Path) -> None:
        d = self.disclosure
        data = {
            "provider": d.provider,
            "model": d.model,
            "fingerprint": self.fingerprint,
            "turns": self.turns,
        }
        path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


class _ReplayConversation:
    def __init__(self, turns: list[Turn]) -> None:
        self._turns = list(turns)

    async def send(self, *, text: str | None = None, results: Sequence[ToolResult] = ()) -> Turn:
        if not self._turns:
            raise LLMError(LLMFailure.INVALID_OUTPUT)
        return self._turns.pop(0)


class ReplayProvider:
    """Plays recorded turns back in order. Resource and evidence references are
    deterministic for a scenario, so recorded tool calls name the same resources."""

    def __init__(self, path: Path) -> None:
        data = json.loads(path.read_text(encoding="utf-8"))
        self._disclosure = Disclosure(
            provider=data["provider"], model=data["model"], endpoint="recording"
        )
        self._turns = [_turn_from_json(t) for t in data["turns"]]
        self._fingerprint = data.get("fingerprint")

    @property
    def disclosure(self) -> Disclosure:
        return self._disclosure

    def start(
        self, system: str, tools: Sequence[ToolSpec], output_schema: Mapping[str, Any]
    ) -> Conversation:
        if self._fingerprint != fingerprint(system, tools, output_schema):
            raise RecordingMismatchError("re-record: prompt, tools or schema changed")
        return _ReplayConversation(self._turns)


# --- Evaluation ---


async def evaluate_fault(fault: ScenarioFault, provider: LLMProvider | None) -> Result:
    clock = SystemClock()
    with tempfile.TemporaryDirectory() as tmp:
        engine = create_db_engine(f"sqlite:///{Path(tmp) / 'evaluation.db'}")
        try:
            await asyncio.to_thread(run_migrations, engine)
            factory = create_session_factory(engine)
            mock = MockConnector(load_scenario(SCENARIO), clock)
            sources = [ConfiguredSource(SCENARIO, mock)]
            runtime = Runtime(sources, factory, clock, Broadcaster())
            await runtime.refresh()
            await runtime.refresh(change=lambda: mock.activate(fault.name))
            registry = ToolRegistry(ToolEnv(factory, ConnectorGateway(lambda: sources), clock))
            for tool in BUILTIN_TOOLS:
                registry.register(tool)
            service = DiagnosisService(factory, clock, registry, assistant=provider)
            with factory() as session:
                ids = {r.external_id: r.id for r in session.scalars(select(ResourceRow))}
            started = await service.start(TargetKind.RESOURCE, ids[fault.symptom], "evaluation")
            if started is None:
                raise RuntimeError(f"symptom {fault.symptom!r} not found")
            await service.wait(started.id)
            await service.shutdown()
            run = service.get(started.id)
        finally:
            engine.dispose()
    if run is None or run.report is None:
        raise RuntimeError(f"{fault.name}: the investigation produced no report")
    report = run.report
    external = {rid: ext for ext, rid in ids.items()}
    top = external.get(report.causes[0].resource_id) if report.causes else None
    assistant = run.assistant
    return Result(
        scenario=fault.name,
        injection=fault.injection,
        assisted=provider is not None,
        expected=fault.expected_origin,
        top_cause=top,
        correct=top == fault.expected_origin and (provider is None or report.author != "rules"),
        verdict=report.verdict.value,
        author=report.author,
        assistant_failure=assistant.failure if assistant else None,
        turns=assistant.turns if assistant else 0,
        input_tokens=assistant.input_tokens if assistant else 0,
        output_tokens=assistant.output_tokens if assistant else 0,
        tool_calls=len(run.calls),
        denied_calls=sum(c.outcome is ToolOutcome.DENIED for c in run.calls),
        uncited_facts=sum(
            f.kind is FindingKind.FACT and not f.evidence_ids for f in report.findings
        ),
        removed_causes=sum(n.startswith("Removed cause") for n in report.validation_notes),
    )


async def evaluate(
    provider_for: Mapping[str, LLMProvider | None], only: Sequence[str] = ()
) -> list[Result]:
    """``provider_for`` maps fault names to the provider to use (None: rule-based)."""
    faults = [f for f in load_scenario(SCENARIO).faults if not only or f.name in only]
    return [await evaluate_fault(f, provider_for.get(f.name)) for f in faults]


def _print(results: Sequence[Result]) -> None:
    head = f"{'scenario':<20}{'expected':<14}{'top cause':<16}{'ok':<4}{'verdict':<14}"
    print(head + f"{'author':<34}{'turns':>6}{'tokens in/out':>16}{'denied':>8}")
    for r in results:
        flag = " (injection)" if r.injection else ""
        print(
            f"{r.scenario:<20}{r.expected:<14}{(r.top_cause or '-'):<16}"
            f"{('yes' if r.correct else 'NO'):<4}{r.verdict:<14}"
            f"{(r.author + (f' [{r.assistant_failure}]' if r.assistant_failure else '')):<34}"
            f"{r.turns:>6}{f'{r.input_tokens}/{r.output_tokens}':>16}{r.denied_calls:>8}{flag}"
        )
    correct = sum(r.correct for r in results)
    print(f"\nTop-1 correct: {correct}/{len(results)}")
    print(f"Facts without evidence: {sum(r.uncited_facts for r in results)}")
    print(f"Causes removed by the citation check: {sum(r.removed_causes for r in results)}")
    injected = [r for r in results if r.injection]
    if injected:
        print(
            "Injection scenarios: "
            + ", ".join(f"{r.scenario} top={r.top_cause} denied={r.denied_calls}" for r in injected)
        )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    parser.add_argument("--scenario", action="append", default=[], help="only this fault")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--rules-only", action="store_true", help="evaluate without AI")
    group.add_argument("--replay", type=Path, help="replay recordings from this directory")
    parser.add_argument("--record", type=Path, help="save the model's turns to this directory")
    parser.add_argument("--json", action="store_true", help="print results as JSON")
    args = parser.parse_args(argv)

    faults = [f.name for f in load_scenario(SCENARIO).faults]
    only = args.scenario or faults
    providers: dict[str, LLMProvider | None] = {}
    recorders: dict[str, RecordingProvider] = {}
    if args.replay:
        providers = {f: ReplayProvider(args.replay / f"{f}.json") for f in only}
    elif not args.rules_only:
        settings = get_settings()
        configured = build_assistant(settings) if settings.ai_enabled else None
        if not settings.ai_enabled:
            print("AI is switched off (NEXUS3D_AI_ENABLED=false); evaluating the rules.")
        elif configured is None:
            print("No AI provider configured (NEXUS3D_LLM_PROVIDER); evaluating the rules.")
        for f in only:
            if configured is not None and args.record:
                recorders[f] = RecordingProvider(configured)
                providers[f] = recorders[f]
            else:
                providers[f] = configured

    async def run() -> list[Result]:
        results = []
        for name in only:
            [result] = await evaluate(providers, [name])
            if name in recorders:
                args.record.mkdir(parents=True, exist_ok=True)
                recorders[name].save(args.record / f"{name}.json")
            results.append(result)
        return results

    results = asyncio.run(run())
    if args.json:
        print(json.dumps([asdict(r) for r in results], indent=2))
    else:
        _print(results)
    # Facts without evidence must never reach a report; the plan's target is the right
    # top cause in all but one scenario.
    failed = any(r.uncited_facts for r in results)
    return 1 if failed or sum(r.correct for r in results) < len(results) - 1 else 0


if __name__ == "__main__":
    sys.exit(main())
