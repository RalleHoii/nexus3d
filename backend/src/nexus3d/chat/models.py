import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import JSON, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from nexus3d.db import Base, UTCDateTime, str_enum
from nexus3d.domain.ids import uuid7


class MessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"


class MessageState(StrEnum):
    THINKING = "thinking"
    """The assistant is answering; counted against the day's questions."""
    DONE = "done"
    FAILED = "failed"


class ChatRow(Base):
    """One conversation of one account; nobody else reads it."""

    __tablename__ = "chats"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime)
    title: Mapped[str] = mapped_column(String(80))
    refs: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)
    """``R1`` -> resource id: the references stay on their resources for the whole
    conversation, so earlier answers keep naming the same ones."""


class ChatMessageRow(Base):
    __tablename__ = "chat_messages"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    """Also the run id of the tool calls and evidence of an answer."""
    chat_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("chats.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    at: Mapped[datetime] = mapped_column(UTCDateTime)
    role: Mapped[MessageRole] = mapped_column(str_enum(MessageRole))
    state: Mapped[MessageState] = mapped_column(str_enum(MessageState))
    text: Mapped[str] = mapped_column(Text, default="")
    """The question, or the answer (untrusted model output: shown as plain text)."""
    failure: Mapped[str | None] = mapped_column(String(32))
    resources: Mapped[list[str]] = mapped_column(JSON, default=list)
    """References the answer is about."""
    evidence: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)
    """``E1`` -> evidence id, of this answer's tool calls only."""
    cited: Mapped[list[str]] = mapped_column(JSON, default=list)
    """Evidence references the answer relies on."""
    follow_ups: Mapped[list[Any]] = mapped_column(JSON, default=list)
    model: Mapped[str] = mapped_column(String(200), default="")
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    tool_calls: Mapped[int] = mapped_column(Integer, default=0)
    proposal_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("proposals.id", ondelete="SET NULL")
    )
    """Changes the answer proposes (ADR 0024): nothing is written until the person
    applies them."""


class ChatQuestionRow(Base):
    """When an account asked: the day's limit counts these, and they stay when a
    conversation is deleted (no question text)."""

    __tablename__ = "chat_questions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    at: Mapped[datetime] = mapped_column(UTCDateTime)


Index("ix_chats_user_updated", ChatRow.user_id, ChatRow.updated_at)
Index("ix_chat_questions_user_at", ChatQuestionRow.user_id, ChatQuestionRow.at)
Index("ix_chat_messages_chat_at", ChatMessageRow.chat_id, ChatMessageRow.at)
Index("ix_chat_messages_user_at", ChatMessageRow.user_id, ChatMessageRow.at)
