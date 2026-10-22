"""Changes to the console's stored settings, shared by the settings dialog and the
actions in the console views: serialised, validated, audited, then applied (ADR 0015)."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from fastapi import HTTPException
from pydantic import ValidationError

from nexus3d.api.context import AppContext
from nexus3d.api.security import CurrentUser
from nexus3d.audit.log import record
from nexus3d.db import transaction
from nexus3d.domain import AuditAction, AuditOutcome
from nexus3d.preferences import store
from nexus3d.preferences.store import Preferences


@dataclass(frozen=True, slots=True)
class Changed:
    preferences: Preferences
    detail: str
    """For the audit log; never contains the key."""
    api_key: str | Literal[False] | None = False
    """The key to store; None removes it, False leaves it."""


def taken_names(context: AppContext) -> set[str]:
    return {"demo"} | {s.name for s in context.pinned.file_sources}


async def apply_change(
    context: AppContext,
    user: CurrentUser,
    change: Callable[[Preferences, str | None], Changed],
    *,
    reconfigure: bool = True,
) -> None:
    """Apply ``change`` to the stored settings and key, audit it, then rebuild what
    depends on them. Changes are serialised, each on the latest stored state."""

    def _save() -> None:
        with store.WRITES, transaction(context.session_factory) as session:
            now = context.clock.now()
            try:
                changed = change(store.load(session), store.api_key(session, context.vault))
                # Changes may be assembled with model_copy, which skips validation: what is
                # stored must read back in full, or the next start would drop a source.
                checked = Preferences.model_validate_json(changed.preferences.model_dump_json())
            except ValidationError as exc:
                raise HTTPException(422, first_error(exc)) from None
            store.save(session, checked, now)
            if changed.api_key is not False:
                store.set_api_key(session, changed.api_key, now, context.vault)
            record(
                session,
                at=now,
                actor=user.username,
                action=AuditAction.SETTINGS_CHANGED,
                outcome=AuditOutcome.SUCCESS,
                detail=changed.detail,
            )

    async with context.writes:
        await asyncio.to_thread(_save)
    if reconfigure:
        await context.reconfigure()


def first_error(exc: ValidationError) -> str:
    errors = exc.errors()
    if not errors:
        return "Invalid settings"
    where = ".".join(str(part) for part in errors[0]["loc"])
    return f"{errors[0]['msg']} ({where})" if where else str(errors[0]["msg"])
