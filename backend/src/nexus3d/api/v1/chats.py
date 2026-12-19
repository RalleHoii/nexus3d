"""Conversations with the AI assistant (ADR 0026): ask in the user's area, read the
answers, delete a conversation. Every conversation belongs to one account."""

import asyncio
import threading
import uuid
from datetime import datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from nexus3d.api import scope as area
from nexus3d.api.assistant import require_assistant
from nexus3d.api.context import AppContext, ContextDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.api.security import CurrentUser, OperatorDep, refreshed
from nexus3d.api.v1.proposals import make_proposal
from nexus3d.audit.log import record
from nexus3d.chat.answer import (
    CONTEXT_INCIDENTS,
    CONTEXT_RESOURCES,
    MAX_HISTORY,
    MAX_QUESTION,
    MAX_TOOL_CALLS,
    Known,
    Said,
)
from nexus3d.chat.models import (
    ChatMessageRow,
    ChatQuestionRow,
    ChatRow,
    MessageRole,
    MessageState,
)
from nexus3d.chat.service import BusyError, ChatService, Question
from nexus3d.diagnosis.views import EvidenceView
from nexus3d.domain import AuditAction, AuditOutcome, IncidentState, Role, Status
from nexus3d.incidents.queries import list_incidents
from nexus3d.inventory.models import ResourceRow
from nexus3d.inventory.queries import current_state
from nexus3d.llm import LLMProvider
from nexus3d.preferences import store
from nexus3d.proposals.models import ProposalRow, ProposalState
from nexus3d.tools.models import EvidenceRow, ToolCallRow
from nexus3d.tools.registry import RunScope

router = APIRouter(prefix="/chats", tags=["chats"], responses=PROBLEM_RESPONSES)

DAILY_LIMIT = 200
"""Questions per account in 24 hours, failed ones included."""
KEEP_CHATS = 20
"""Conversations kept per account; older ones are deleted."""
MAX_MESSAGES = 40
"""Messages per conversation, questions and answers."""

_ORDER = {
    Status.DOWN: 0,
    Status.DEGRADED: 1,
    Status.UNKNOWN: 2,
    Status.MISCONFIGURED: 3,
    Status.HEALTHY: 4,
    Status.NONE: 5,
}


class QuestionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: Annotated[str, Field(min_length=1, max_length=MAX_QUESTION)]


class ResourceLink(BaseModel):
    ref: str
    id: uuid.UUID
    name: str


class EvidenceLink(BaseModel):
    ref: str
    id: uuid.UUID
    tool: str
    resource_name: str | None


class MessageView(BaseModel):
    id: uuid.UUID
    role: MessageRole
    state: MessageState
    text: str
    """The question, or the answer: untrusted model output, shown as plain text."""
    failure: str | None
    resources: list[ResourceLink]
    """The resources the answer names that the user can still see."""
    evidence: list[EvidenceLink]
    """The evidence the answer relies on."""
    follow_ups: list[str]
    model: str
    input_tokens: int
    output_tokens: int
    tool_calls: int
    proposal_id: uuid.UUID | None = None
    """Changes the answer proposes; GET /proposals/{id} shows them (ADR 0024)."""


class ChatView(BaseModel):
    id: uuid.UUID
    title: str
    messages: list[MessageView]
    thinking: bool
    """An answer is on its way: ask for the conversation again in a moment."""


class ChatSummary(BaseModel):
    id: uuid.UUID
    title: str
    updated_at: datetime


def _service(context: AppContext) -> ChatService:
    if context.chats is None:
        raise HTTPException(409, "The chat is not available")
    return context.chats


def _own(session: Session, user: CurrentUser, chat_id: uuid.UUID) -> ChatRow:
    row = session.get(ChatRow, chat_id)
    if row is None or row.user_id != uuid.UUID(user.id):
        raise HTTPException(404, "No such conversation")
    return row


def _messages(session: Session, chat_id: uuid.UUID) -> list[ChatMessageRow]:
    query = select(ChatMessageRow).where(ChatMessageRow.chat_id == chat_id)
    return list(session.scalars(query.order_by(ChatMessageRow.id)))


def _view(session: Session, user: CurrentUser, chat: ChatRow) -> ChatView:
    messages = _messages(session, chat.id)
    visible = area.visible_ids(session, user)
    refs = {ref: uuid.UUID(rid) for ref, rid in chat.refs.items()}
    named = {refs[r] for m in messages for r in m.resources if r in refs}
    cited = {uuid.UUID(m.evidence[e]) for m in messages for e in m.cited if e in m.evidence}
    names = {
        r.id: r.name
        for r in session.scalars(
            select(ResourceRow).where(ResourceRow.id.in_(named), ResourceRow.removed_at.is_(None))
        )
        if visible is None or r.id in visible
    }
    evidence = {
        e.id: e for e in session.scalars(select(EvidenceRow).where(EvidenceRow.id.in_(cited)))
    }
    shown = {
        e.resource_id: name
        for e in evidence.values()
        if (name := _name(session, e.resource_id, visible)) is not None
    }

    def links(m: ChatMessageRow) -> list[EvidenceLink]:
        out = []
        for ref in m.cited:
            row = evidence.get(uuid.UUID(m.evidence[ref])) if ref in m.evidence else None
            if row is not None and row.resource_id in shown:
                out.append(
                    EvidenceLink(
                        ref=ref, id=row.id, tool=row.tool, resource_name=shown[row.resource_id]
                    )
                )
        return out

    return ChatView(
        id=chat.id,
        title=chat.title,
        messages=[
            MessageView(
                id=m.id,
                role=m.role,
                state=m.state,
                text=m.text,
                failure=m.failure,
                resources=[
                    ResourceLink(ref=r, id=refs[r], name=names[refs[r]])
                    for r in m.resources
                    if r in refs and refs[r] in names
                ],
                evidence=links(m),
                follow_ups=list(m.follow_ups),
                model=m.model,
                input_tokens=m.input_tokens,
                output_tokens=m.output_tokens,
                proposal_id=m.proposal_id,
                tool_calls=m.tool_calls,
            )
            for m in messages
        ],
        thinking=any(m.state is MessageState.THINKING for m in messages),
    )


def _name(session: Session, resource_id: uuid.UUID, visible: set[uuid.UUID] | None) -> str | None:
    if visible is not None and resource_id not in visible:
        return None
    row = session.get(ResourceRow, resource_id)
    return row.name if row is not None and row.removed_at is None else None


def _forget(session: Session, user: CurrentUser, keep: uuid.UUID | None) -> None:
    """Delete the account's conversations beyond the newest ``KEEP_CHATS``, with the
    tool calls and evidence of their answers."""
    query = (
        select(ChatRow.id)
        .where(ChatRow.user_id == uuid.UUID(user.id))
        .order_by(ChatRow.updated_at.desc(), ChatRow.id.desc())
    )
    old = [c for c in session.scalars(query)][KEEP_CHATS:]
    _delete(session, [c for c in old if c != keep])


def _delete(session: Session, chats: list[uuid.UUID]) -> None:
    if not chats:
        return
    runs = list(session.scalars(select(ChatMessageRow.id).where(ChatMessageRow.chat_id.in_(chats))))
    # The conversation's words go with it: open proposals from it are withdrawn.
    linked = select(ChatMessageRow.proposal_id).where(ChatMessageRow.id.in_(runs))
    session.execute(
        update(ProposalRow)
        .where(ProposalRow.id.in_(linked), ProposalRow.state == ProposalState.OPEN)
        .values(state=ProposalState.FAILED)
    )
    session.execute(update(ProposalRow).where(ProposalRow.id.in_(linked)).values(description=""))
    session.execute(delete(EvidenceRow).where(EvidenceRow.run_id.in_(runs)))
    session.execute(delete(ToolCallRow).where(ToolCallRow.run_id.in_(runs)))
    session.execute(delete(ChatMessageRow).where(ChatMessageRow.chat_id.in_(chats)))
    session.execute(delete(ChatRow).where(ChatRow.id.in_(chats)))


def _incidents(
    session: Session, visible: set[uuid.UUID] | None, ref_of: dict[uuid.UUID, str]
) -> list[dict[str, Any]]:
    # Filtered to the area first, then cut: others' incidents must not crowd out own.
    found = list_incidents(session, state=IncidentState.OPEN, limit=1000, visible=visible)[
        :CONTEXT_INCIDENTS
    ]
    return [
        {
            "title": i.title,
            "severity": i.severity.value,
            "origin": ref_of.get(i.suspected_origin_id) if i.suspected_origin_id else None,
            "members": i.member_count,
            "since": i.opened_at.isoformat(),
            "simulated": i.simulated,
        }
        for i in found
    ]


_RESERVING = threading.Lock()


def _reserve(
    context: AppContext, user: CurrentUser, chat_id: uuid.UUID | None, question: str
) -> tuple[ChatView, Question]:
    """Count, check and claim the question before the model is asked. One request at
    a time passes the checks: SQLite reads outside a write lock, so the checks alone
    would let two concurrent requests through. (The clean-up that opens ``_claim``
    also takes the write lock; the lock here does not depend on that order.)"""
    with _RESERVING:
        return _claim(context, user, chat_id, question)


def _claim(
    context: AppContext, user: CurrentUser, chat_id: uuid.UUID | None, question: str
) -> tuple[ChatView, Question]:
    now = context.clock.now()
    owner = uuid.UUID(user.id)
    with context.session_factory() as session, session.begin():
        day = now - timedelta(hours=24)
        session.execute(
            delete(ChatQuestionRow).where(
                ChatQuestionRow.user_id == owner, ChatQuestionRow.at < day - timedelta(days=1)
            )
        )
        asked = session.scalar(
            select(func.count())
            .select_from(ChatQuestionRow)
            .where(ChatQuestionRow.user_id == owner, ChatQuestionRow.at >= day)
        )
        if (asked or 0) >= DAILY_LIMIT:
            raise HTTPException(429, f"At most {DAILY_LIMIT} questions a day")
        waiting = session.scalar(
            select(func.count())
            .select_from(ChatMessageRow)
            .where(ChatMessageRow.user_id == owner, ChatMessageRow.state == MessageState.THINKING)
        )
        if waiting:
            raise HTTPException(409, "Wait for the answer to your last question")
        if chat_id is None:
            title = " ".join(question.split())
            chat = ChatRow(
                user_id=owner,
                created_at=now,
                updated_at=now,
                title=title if len(title) <= 80 else title[:79] + "…",
                refs={},
            )
            session.add(chat)
            session.flush()
        else:
            chat = _own(session, user, chat_id)
        earlier = _messages(session, chat.id)
        if len(earlier) + 2 > MAX_MESSAGES:
            raise HTTPException(409, "This conversation is full: start a new one")
        session.add(ChatQuestionRow(user_id=owner, at=now))

        visible = area.visible_ids(session, user)
        states = current_state(session, now)
        rows = [
            r
            for r in session.scalars(select(ResourceRow).where(ResourceRow.removed_at.is_(None)))
            if visible is None or r.id in visible
        ]

        def rank(r: ResourceRow) -> tuple[int, str, str]:
            state = states.get(r.id)
            return (_ORDER[state.status] if state else 2, r.name, str(r.id))

        rows = sorted(rows, key=rank)[:CONTEXT_RESOURCES]
        refs = dict(chat.refs)
        ref_of = {uuid.UUID(rid): ref for ref, rid in refs.items()}
        for r in rows:
            if r.id not in ref_of:
                ref = f"R{len(refs) + 1}"
                refs[ref] = str(r.id)
                ref_of[r.id] = ref
        chat.refs = refs
        chat.updated_at = now
        known = [
            Known(
                ref=ref_of[r.id],
                name=r.name,
                type=r.type.value,
                zone=r.zone,
                status=(states[r.id].status if r.id in states else Status.UNKNOWN).value,
            )
            for r in rows
        ]
        history = [
            Said(role=m.role.value, text=m.text)
            for m in earlier
            if m.state is MessageState.DONE and m.text
        ][-MAX_HISTORY:]
        # A proposal is built from what the user typed in this conversation, never from
        # the model's words: only those can name an address (ADR 0024).
        # A suggestion of the model that the user clicked is the model's text, not theirs.
        offered = {f.strip() for m in earlier for f in m.follow_ups if isinstance(f, str)}
        typed = [
            m.text
            for m in [*earlier, None]
            if m is not None and m.role is MessageRole.USER and m.text.strip() not in offered
        ][-MAX_HISTORY:]
        if question.strip() not in offered:
            typed.append(question)
        description = "\n".join(typed)
        incidents = _incidents(session, visible, ref_of)
        session.add(
            ChatMessageRow(
                chat_id=chat.id,
                user_id=owner,
                at=now,
                role=MessageRole.USER,
                state=MessageState.DONE,
                text=question,
            )
        )
        session.flush()  # the question's id sorts before the answer's
        reply = ChatMessageRow(
            chat_id=chat.id,
            user_id=owner,
            at=now,
            role=MessageRole.ASSISTANT,
            state=MessageState.THINKING,
            text="",
        )
        session.add(reply)
        session.flush()
        _forget(session, user, keep=chat.id)
        view = _view(session, user, chat)

        async def propose(text: str, provider: LLMProvider) -> tuple[uuid.UUID | None, str | None]:
            with context.session_factory() as fresh:
                # The account as it is now: its role and area may have changed meanwhile.
                now_user = refreshed(fresh, user)
                if now_user is None or not now_user.allows(Role.OPERATOR):
                    return None, "proposals need the operator role"
                if not text.strip():
                    return None, "nothing you wrote describes changes"
                try:
                    made = await make_proposal(fresh, context, now_user, text, provider=provider)
                except HTTPException as exc:
                    return None, str(exc.detail).rstrip(".")[:120]
            return made.id, None

        q = Question(
            chat_id=chat.id,
            message_id=reply.id,
            actor=user.username,
            question=question,
            history=history,
            known=known,
            refs={ref: uuid.UUID(rid) for ref, rid in refs.items()},
            incidents=incidents,
            scope=RunScope(
                run_id=reply.id,
                actor=user.username,
                resource_ids=frozenset(r.id for r in rows),
                max_calls=MAX_TOOL_CALLS,
                visible=None if visible is None else frozenset(visible),
            ),
            propose=propose,
            description=description,
            notes=store.load(session).assistant_notes,
            role=user.role.value,
        )
    return view, q


def _fail(context: AppContext, user: CurrentUser, message_id: uuid.UUID) -> None:
    with context.session_factory() as session, session.begin():
        row = session.get(ChatMessageRow, message_id)
        if row is not None:
            row.state, row.failure = MessageState.FAILED, "busy"
            record(
                session,
                at=context.clock.now(),
                actor=user.username,
                action=AuditAction.CHAT,
                outcome=AuditOutcome.FAILED,
                detail=f"question in conversation {row.chat_id} failed (busy): 0 tool calls",
            )


async def _ask(
    context: AppContext, user: CurrentUser, chat_id: uuid.UUID | None, question: str
) -> ChatView:
    provider = require_assistant(context)
    service = _service(context)
    if service.busy:
        raise HTTPException(429, "The assistant is busy: ask again in a moment")
    view, q = await asyncio.to_thread(_reserve, context, user, chat_id, question)
    try:
        service.start(provider, q)
    except BusyError:
        await asyncio.to_thread(_fail, context, user, q.message_id)
        raise HTTPException(429, "The assistant is busy: ask again in a moment") from None
    return view


@router.get("", operation_id="listChats")
def list_chats(context: ContextDep, user: OperatorDep) -> list[ChatSummary]:
    """The account's conversations, newest first."""
    with context.session_factory() as session:
        rows = session.scalars(
            select(ChatRow)
            .where(ChatRow.user_id == uuid.UUID(user.id))
            .order_by(ChatRow.updated_at.desc(), ChatRow.id.desc())
            .limit(KEEP_CHATS)
        )
        return [ChatSummary(id=r.id, title=r.title, updated_at=r.updated_at) for r in rows]


@router.post("", operation_id="startChat", status_code=status.HTTP_201_CREATED)
async def start_chat(body: QuestionRequest, context: ContextDep, user: OperatorDep) -> ChatView:
    """A new conversation with its first question. The answer follows: poll the
    conversation while ``thinking``."""
    return await _ask(context, user, None, body.question)


@router.get("/{chat_id}", operation_id="getChat")
def get_chat(chat_id: uuid.UUID, context: ContextDep, user: OperatorDep) -> ChatView:
    with context.session_factory() as session:
        return _view(session, user, _own(session, user, chat_id))


@router.post("/{chat_id}/messages", operation_id="askInChat", status_code=status.HTTP_201_CREATED)
async def ask_in_chat(
    chat_id: uuid.UUID, body: QuestionRequest, context: ContextDep, user: OperatorDep
) -> ChatView:
    """Another question in the conversation."""
    return await _ask(context, user, chat_id, body.question)


@router.post("/{chat_id}/stop", operation_id="stopAnswer")
async def stop_answer(chat_id: uuid.UUID, context: ContextDep, user: OperatorDep) -> ChatView:
    """Stop the answer in progress: no more model or tool calls; what it read so far
    stays in the audit log. Nothing to stop is not an error."""

    def waiting() -> list[uuid.UUID]:
        with context.session_factory() as session:
            chat = _own(session, user, chat_id)
            return [m.id for m in _messages(session, chat.id) if m.state is MessageState.THINKING]

    def end(message_id: uuid.UUID) -> None:
        # Not running (yet, or any more after a restart): end it so the account can ask
        # again; an answer about to start sees this and does not start.
        with context.session_factory() as session, session.begin():
            row = session.get(ChatMessageRow, message_id)
            if row is not None and row.state is MessageState.THINKING:
                row.state, row.failure = MessageState.FAILED, "stopped"
                record(
                    session,
                    at=context.clock.now(),
                    actor=user.username,
                    action=AuditAction.CHAT,
                    outcome=AuditOutcome.FAILED,
                    detail=f"question in conversation {row.chat_id} failed (stopped): 0 tool calls",
                )

    def view() -> ChatView:
        with context.session_factory() as session:
            return _view(session, user, _own(session, user, chat_id))

    for message_id in await asyncio.to_thread(waiting):
        # On the event loop: a task is cancelled only from its own loop.
        if not _service(context).stop(message_id):
            await asyncio.to_thread(end, message_id)
    return await asyncio.to_thread(view)


@router.delete("/{chat_id}", operation_id="deleteChat", status_code=status.HTTP_204_NO_CONTENT)
def delete_chat(chat_id: uuid.UUID, context: ContextDep, user: OperatorDep) -> Response:
    """The conversation, its answers' tool calls and evidence. The audit entries stay."""
    with context.session_factory() as session, session.begin():
        chat = _own(session, user, chat_id)
        if any(m.state is MessageState.THINKING for m in _messages(session, chat.id)):
            raise HTTPException(409, "Wait for the answer before deleting the conversation")
        _delete(session, [chat.id])
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{chat_id}/evidence/{evidence_id}", operation_id="getChatEvidence")
def get_chat_evidence(
    chat_id: uuid.UUID, evidence_id: uuid.UUID, context: ContextDep, user: OperatorDep
) -> EvidenceView:
    """Evidence an answer of this conversation collected, if its resource is still in
    the user's area."""
    with context.session_factory() as session:
        chat = _own(session, user, chat_id)
        row = session.get(EvidenceRow, evidence_id)
        runs = {m.id for m in _messages(session, chat.id)}
        name = (
            None
            if row is None
            else _name(session, row.resource_id, area.visible_ids(session, user))
        )
        if row is None or row.run_id not in runs or name is None:
            raise HTTPException(404, "No such evidence")
        return EvidenceView(
            id=row.id,
            tool=row.tool,
            resource_id=row.resource_id,
            resource_name=name,
            source=row.source,
            observed_at=row.observed_at,
            collected_at=row.collected_at,
            content=row.content,
            content_sha256=row.content_sha256,
            truncated=row.truncated,
            redactions=row.redactions,
        )
