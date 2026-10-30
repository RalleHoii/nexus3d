"""Push notifications to this browser (ADR 0034): the console's public key, and the
signed-in account's subscriptions."""

import asyncio
import uuid

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from nexus3d.api.context import AppContext, ContextDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.api.security import UserDep
from nexus3d.db import transaction
from nexus3d.push.models import PushSubscriptionRow
from nexus3d.push.service import PushService, live_sessions
from nexus3d.push.webpush import PushError, check_endpoint, check_keys

router = APIRouter(prefix="/push", tags=["push"], responses=PROBLEM_RESPONSES)

MAX_PER_USER = 10


class PushInfo(BaseModel):
    public_key: str
    """The console's VAPID key (base64url): the browser's applicationServerKey."""
    subscriptions: int
    """How many browsers of this account receive notifications."""


class SubscriptionKeys(BaseModel):
    model_config = ConfigDict(extra="forbid")
    p256dh: str = Field(max_length=200)
    auth: str = Field(max_length=100)


class Subscription(BaseModel):
    model_config = ConfigDict(extra="ignore")  # browsers add expirationTime
    endpoint: str = Field(max_length=1000)
    keys: SubscriptionKeys


class Unsubscribe(BaseModel):
    model_config = ConfigDict(extra="forbid")
    endpoint: str = Field(max_length=1000)


class PushTestResult(BaseModel):
    sent: int
    failed: list[str]


def _service(context: AppContext) -> PushService:
    if context.push is None:
        raise HTTPException(503, "Push notifications are not running")
    return context.push


@router.get("", operation_id="getPush")
async def get_push(context: ContextDep, user: UserDep) -> PushInfo:
    service = _service(context)
    key = await asyncio.to_thread(service.public_key)

    def count() -> int:
        with context.session_factory() as session:
            return int(session.scalar(
                select(func.count()).select_from(PushSubscriptionRow)
                .where(PushSubscriptionRow.user_id == uuid.UUID(user.id))
            ) or 0)  # fmt: skip

    return PushInfo(public_key=key, subscriptions=await asyncio.to_thread(count))


@router.post("/subscriptions", operation_id="subscribePush", status_code=status.HTTP_204_NO_CONTENT)
def subscribe_push(body: Subscription, context: ContextDep, user: UserDep) -> Response:
    """This browser receives notifications of new incidents this account sees. Only
    addresses of the browsers' push services are accepted."""
    try:
        endpoint = check_endpoint(body.endpoint)
        check_keys(body.keys.p256dh, body.keys.auth)
    except PushError as exc:
        raise HTTPException(422, str(exc)) from None
    with transaction(context.session_factory) as session:
        row = session.scalar(
            select(PushSubscriptionRow).where(PushSubscriptionRow.endpoint == endpoint)
        )
        if row is None:
            mine = session.scalar(
                select(func.count()).select_from(PushSubscriptionRow)
                .where(PushSubscriptionRow.user_id == uuid.UUID(user.id))
            ) or 0  # fmt: skip
            if mine >= MAX_PER_USER:
                raise HTTPException(409, f"At most {MAX_PER_USER} browsers per account")
            row = PushSubscriptionRow(endpoint=endpoint, created_at=context.clock.now())
            session.add(row)
        # A browser belongs to whoever subscribed it last (one profile, one account).
        row.user_id = uuid.UUID(user.id)
        row.session_id = user.session_id
        row.p256dh, row.auth = body.keys.p256dh, body.keys.auth
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/unsubscribe", operation_id="unsubscribePush", status_code=status.HTTP_204_NO_CONTENT)
def unsubscribe_push(body: Unsubscribe, context: ContextDep, user: UserDep) -> Response:
    with transaction(context.session_factory) as session:
        row = session.scalar(
            select(PushSubscriptionRow).where(
                PushSubscriptionRow.endpoint == body.endpoint,
                PushSubscriptionRow.user_id == uuid.UUID(user.id),
            )
        )
        if row is not None:
            session.delete(row)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/test", operation_id="testPush")
async def test_push(context: ContextDep, user: UserDep) -> PushTestResult:
    """A test notification to this account's browsers."""
    service = _service(context)

    def mine() -> list[PushSubscriptionRow]:
        with context.session_factory() as session:
            rows = list(session.scalars(
                select(PushSubscriptionRow).where(
                    PushSubscriptionRow.user_id == uuid.UUID(user.id),
                    PushSubscriptionRow.session_id.in_(live_sessions(context.clock.now())),
                )
            ))  # fmt: skip
            session.expunge_all()
            return rows

    sent, failed = 0, []
    message = {
        "title": "Nexus3d",
        "body": "Notifications reach this browser.",
        "url": "/",
        "tag": "test",
    }
    for row in await asyncio.to_thread(mine):
        outcome = await service.send(row, message)
        if outcome == "sent":
            sent += 1
        else:
            failed.append(outcome)
    return PushTestResult(sent=sent, failed=failed)
