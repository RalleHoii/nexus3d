"""Runs the answers of the chat in the background and stores them (ADR 0026)."""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import update

from nexus3d.audit.log import record
from nexus3d.chat.answer import ChatAnswer, Known, Said, answer
from nexus3d.chat.models import ChatMessageRow, ChatRow, MessageState
from nexus3d.db import SessionFactory, transaction
from nexus3d.domain import AuditAction, AuditOutcome
from nexus3d.domain.clock import Clock
from nexus3d.llm import LLMProvider
from nexus3d.tools.registry import RunScope, ToolRegistry

log = logging.getLogger(__name__)

MAX_RUNNING = 8
"""Answers in progress on this server at once."""


class BusyError(Exception):
    """Too many answers in progress on this server."""


@dataclass(frozen=True, slots=True)
class Question:
    chat_id: uuid.UUID
    message_id: uuid.UUID
    """The assistant's message, waiting for the answer; also the run id."""
    actor: str
    question: str
    history: Sequence[Said]
    known: Sequence[Known]
    refs: Mapping[str, uuid.UUID]
    incidents: Sequence[Mapping[str, Any]]
    scope: RunScope
    propose: "Propose | None" = None
    """Builds a proposal from the user's own words (ADR 0024); None: not offered."""
    description: str = ""
    """The user's messages in this conversation, the proposal's description."""
    notes: str | None = None
    """The administrators' instructions for the assistant (Settings → AI)."""
    role: str | None = None
    """The asking user's role (viewer, operator, admin)."""


Propose = Callable[[str, LLMProvider], Awaitable[tuple[uuid.UUID | None, str | None]]]
"""A description and the provider of the answer -> the proposal's id, or None and why
not (shown with the answer)."""

PROPOSAL_SECONDS = 60.0
"""The proposal's own model call, after the answer's budget (ADR 0026)."""


class ChatService:
    def __init__(
        self,
        factory: SessionFactory,
        clock: Clock,
        registry: ToolRegistry,
        *,
        max_running: int = MAX_RUNNING,
        max_seconds: float | None = None,
    ) -> None:
        self._factory = factory
        self._clock = clock
        self._registry = registry
        self._max_running = max_running
        self._max_seconds = max_seconds
        self._tasks: set[asyncio.Task[None]] = set()
        self._running: dict[uuid.UUID, asyncio.Task[None]] = {}
        self._stopped: set[uuid.UUID] = set()

    @property
    def busy(self) -> bool:
        return len(self._tasks) >= self._max_running

    def start(self, provider: LLMProvider, question: Question) -> None:
        if self.busy:
            raise BusyError
        task = asyncio.create_task(self._run(provider, question))
        self._tasks.add(task)
        self._running[question.message_id] = task

        def done(finished: asyncio.Task[None]) -> None:
            self._tasks.discard(finished)
            self._running.pop(question.message_id, None)
            self._stopped.discard(question.message_id)

        task.add_done_callback(done)

    def stop(self, message_id: uuid.UUID) -> bool:
        """Stop an answer in progress (the person asked): no more model or tool calls;
        stored as failed with "stopped". False if it is not running here."""
        task = self._running.get(message_id)
        if task is None or task.done():
            return False
        self._stopped.add(message_id)
        task.cancel()
        return True

    def _waiting(self, message_id: uuid.UUID) -> bool:
        with self._factory() as session:
            row = session.get(ChatMessageRow, message_id)
            return row is not None and row.state is MessageState.THINKING

    async def _run(self, provider: LLMProvider, q: Question) -> None:
        # Stopped between reserving and starting: nothing is asked.
        if not await asyncio.to_thread(self._waiting, q.message_id):
            return
        try:
            kwargs = {} if self._max_seconds is None else {"max_seconds": self._max_seconds}
            result = await answer(
                provider,
                self._registry,
                q.scope,
                question=q.question,
                history=q.history,
                known=q.known,
                refs=q.refs,
                incidents=q.incidents,
                notes=q.notes,
                role=q.role,
                **kwargs,
            )
            proposal: uuid.UUID | None = None
            if result.propose and result.failure is None and result.text:
                if q.propose is None:
                    result.text += "\n\n(No proposal: proposals are not available here.)"
                else:
                    try:
                        async with asyncio.timeout(PROPOSAL_SECONDS):
                            proposal, why = await q.propose(q.description, provider)
                    except TimeoutError:
                        proposal, why = None, "the AI assistant took too long"
                    except Exception:
                        log.exception("proposal for chat answer %s failed", q.message_id)
                        proposal, why = None, "it could not be built"
                    if proposal is None:
                        result.text += f"\n\n(No proposal: {why or 'it could not be built'}.)"
        except asyncio.CancelledError:
            why = "stopped" if q.message_id in self._stopped else "interrupted"
            await asyncio.to_thread(self._store, q, ChatAnswer(failure=why))
            raise
        await asyncio.to_thread(self._store, q, result, proposal)

    def _store(self, q: Question, result: ChatAnswer, proposal: uuid.UUID | None = None) -> None:
        now = self._clock.now()
        failed = result.failure is not None or not result.text
        with transaction(self._factory) as session:
            stored = session.execute(
                update(ChatMessageRow)
                .where(
                    ChatMessageRow.id == q.message_id,
                    ChatMessageRow.state == MessageState.THINKING,
                )
                .values(
                    at=now,
                    state=MessageState.FAILED if failed else MessageState.DONE,
                    text="" if failed else result.text,
                    failure=(result.failure or "empty_answer") if failed else None,
                    resources=[] if failed else result.resources,
                    evidence={ref: str(eid) for ref, eid in result.evidence.items()},
                    cited=[] if failed else result.cited,
                    follow_ups=[] if failed else result.follow_ups,
                    model=result.model[:200],
                    input_tokens=result.usage.input_tokens,
                    output_tokens=result.usage.output_tokens,
                    tool_calls=result.tool_calls,
                    proposal_id=None if failed else proposal,
                )
            )
            if not getattr(stored, "rowcount", 0):
                return  # ended meanwhile (stopped): already recorded as such
            session.execute(update(ChatRow).where(ChatRow.id == q.chat_id).values(updated_at=now))
            # That a question was asked and what it cost; never the question itself.
            how = f"failed ({result.failure or 'empty answer'})" if failed else "answered"
            record(
                session,
                at=now,
                actor=q.actor,
                action=AuditAction.CHAT,
                outcome=AuditOutcome.FAILED if failed else AuditOutcome.SUCCESS,
                detail=(
                    f"question in conversation {q.chat_id} {how}: {result.tool_calls} tool "
                    f"calls, {result.usage.input_tokens}/{result.usage.output_tokens} tokens"
                ),
            )

    def recover(self) -> int:
        """Answers left waiting by a restart: failed, so the account can ask again."""
        with transaction(self._factory) as session:
            done = session.execute(
                update(ChatMessageRow)
                .where(ChatMessageRow.state == MessageState.THINKING)
                .values(state=MessageState.FAILED, failure="interrupted")
            )
            return int(getattr(done, "rowcount", 0) or 0)

    async def close(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
