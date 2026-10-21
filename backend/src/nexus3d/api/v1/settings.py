"""Settings made in the console: setup assistant and settings dialog (ADR 0015).

What the operator fixed (environment variables, ``nexus.yaml``) is shown but cannot be
changed here. The AI provider's API key can be set and removed, never read back.
"""

import asyncio
from collections.abc import Callable
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, SecretStr, ValidationError

from nexus3d.api.context import AppContext, ContextDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.api.security import UserDep
from nexus3d.audit.log import record
from nexus3d.config import ProbeSourceConfig, SourceConfig
from nexus3d.db import transaction
from nexus3d.domain import AuditAction, AuditOutcome
from nexus3d.preferences import store
from nexus3d.preferences.store import AssistantPreference, Effort, Preferences, Provider

router = APIRouter(
    prefix="/settings",
    tags=["settings"],
    responses={**PROBLEM_RESPONSES, 409: PROBLEM_RESPONSES[404]},
)


class DemoSetting(BaseModel):
    enabled: bool
    pinned: bool
    """Set by the operator (``NEXUS3D_DEMO``)."""


class AssistantSetting(BaseModel):
    provider: Provider
    model: str | None
    base_url: str | None
    effort: Effort
    api_key_set: bool
    """Whether a key is stored; the key itself is never returned."""
    pinned: bool
    """Set by the operator (``NEXUS3D_LLM_*``)."""
    active: bool
    """An assistant is in use for new investigations."""


class ProxySetting(BaseModel):
    behind_proxy: bool
    pinned: bool
    """Set by the operator (``NEXUS3D_FORWARDED_ALLOW_IPS``)."""
    detected: bool
    """This request came through a proxy (it carries ``X-Forwarded-For``)."""


class SettingsView(BaseModel):
    demo: DemoSetting
    sources: list[SourceConfig]
    """Sources managed in the console."""
    file_sources: list[SourceConfig]
    """Sources from ``nexus.yaml``: shown, not editable here."""
    assistant: AssistantSetting
    proxy: ProxySetting
    onboarding_done: bool


class DemoUpdate(BaseModel):
    enabled: bool


class SourcesUpdate(BaseModel):
    sources: list[SourceConfig] = Field(max_length=50)


class AssistantUpdate(BaseModel):
    provider: Provider
    model: str | None = Field(default=None, max_length=200)
    base_url: str | None = Field(default=None, max_length=500)
    effort: Effort = "high"
    api_key: SecretStr | None = Field(default=None, max_length=500)
    """A new key; omitted keeps the stored one."""
    remove_api_key: bool = False


class ProxyUpdate(BaseModel):
    behind_proxy: bool


class OnboardingUpdate(BaseModel):
    done: bool


def _view(context: AppContext, request: Request) -> SettingsView:
    with context.session_factory() as session:
        preferences = store.load(session)
        has_key = store.api_key(session) is not None
    pinned = context.pinned
    assistant = preferences.assistant
    return SettingsView(
        demo=DemoSetting(enabled=context.live.demo, pinned=pinned.demo),
        sources=list(preferences.sources),
        file_sources=list(pinned.file_sources),
        assistant=AssistantSetting(
            provider=assistant.provider,
            model=assistant.model,
            base_url=assistant.base_url,
            effort=assistant.effort,
            api_key_set=has_key,
            pinned=pinned.assistant,
            active=context.diagnosis.assistant is not None,
        ),
        proxy=ProxySetting(
            behind_proxy=context.live.behind_proxy,
            pinned=pinned.proxy,
            detected="x-forwarded-for" in request.headers,
        ),
        onboarding_done=preferences.onboarding_done,
    )


async def _change(
    context: AppContext,
    user: UserDep,
    detail: str,
    change: Callable[[Preferences], Preferences],
    *,
    api_key: str | Literal[False] | None = False,
    reconfigure: bool = True,
) -> None:
    """Apply ``change`` to the stored settings (and the key: False leaves it), audit it,
    then rebuild what depends on them."""

    def _save() -> None:
        with transaction(context.session_factory) as session:
            now = context.clock.now()
            try:
                updated = change(store.load(session))
            except ValidationError as exc:
                raise HTTPException(422, _first_error(exc)) from None
            store.save(session, updated, now)
            if api_key is not False:
                store.set_api_key(session, api_key, now)
            record(
                session,
                at=now,
                actor=user.username,
                action=AuditAction.SETTINGS_CHANGED,
                outcome=AuditOutcome.SUCCESS,
                detail=detail,
            )

    await asyncio.to_thread(_save)
    if reconfigure:
        await context.reconfigure()


def _first_error(exc: ValidationError) -> str:
    errors = exc.errors()
    return str(errors[0]["msg"]) if errors else "Invalid settings"


def _summary(source: SourceConfig) -> str:
    if isinstance(source, ProbeSourceConfig):
        return f"{source.name} (websites: {len(source.endpoints)})"
    return f"{source.name} (docker)"


@router.get("", operation_id="getSettings")
def get_settings(context: ContextDep, request: Request) -> SettingsView:
    return _view(context, request)


@router.put("/demo", operation_id="setDemo")
async def set_demo(
    body: DemoUpdate, context: ContextDep, user: UserDep, request: Request
) -> SettingsView:
    if context.pinned.demo:
        raise HTTPException(409, "The demo is set by the operator (NEXUS3D_DEMO)")
    await _change(
        context,
        user,
        f"demo {'on' if body.enabled else 'off'}",
        lambda p: p.model_copy(update={"demo": body.enabled}),
    )
    return _view(context, request)


@router.put("/sources", operation_id="setSources")
async def set_sources(
    body: SourcesUpdate, context: ContextDep, user: UserDep, request: Request
) -> SettingsView:
    """Replace the sources managed in the console. Their first check runs right away;
    follow it under ``/sources``."""
    taken = {"demo"} | {s.name for s in context.pinned.file_sources}
    if clash := sorted(taken & {s.name for s in body.sources}):
        raise HTTPException(422, f"Source names already in use: {', '.join(clash)}")
    detail = "sources: " + (", ".join(_summary(s) for s in body.sources) or "none")
    await _change(
        context,
        user,
        detail[:500],
        lambda p: Preferences.model_validate({**p.model_dump(), "sources": body.sources}),
    )
    return _view(context, request)


@router.put("/assistant", operation_id="setAssistant")
async def set_assistant(
    body: AssistantUpdate, context: ContextDep, user: UserDep, request: Request
) -> SettingsView:
    """Choose the AI assistant. The API key is stored but never returned."""
    if context.pinned.assistant:
        raise HTTPException(409, "The AI assistant is set by the operator (NEXUS3D_LLM_*)")
    new_key = body.api_key.get_secret_value().strip() if body.api_key else None
    with context.session_factory() as session:
        stored = store.api_key(session)
    key = None if body.remove_api_key else (new_key or stored)
    if body.provider == "anthropic" and not key:
        raise HTTPException(422, "Anthropic needs an API key")
    try:
        preference = AssistantPreference(
            provider=body.provider,
            model=body.model or None,
            base_url=body.base_url or None,
            effort=body.effort,
        )
    except ValidationError as exc:
        raise HTTPException(422, _first_error(exc)) from None
    changes_key = body.remove_api_key or new_key is not None
    detail = f"assistant: {body.provider}" + (f" {preference.model}" if preference.model else "")
    if changes_key:
        detail += ", key removed" if body.remove_api_key else ", new key"
    await _change(
        context,
        user,
        detail,
        lambda p: p.model_copy(update={"assistant": preference}),
        api_key=key if changes_key else False,
    )
    return _view(context, request)


@router.put("/proxy", operation_id="setProxy")
async def set_proxy(
    body: ProxyUpdate, context: ContextDep, user: UserDep, request: Request
) -> SettingsView:
    """Trust ``X-Forwarded-For``/``-Proto`` from reverse proxies on private networks.
    Only switch it on when clients reach Nexus3d through such a proxy alone."""
    if context.pinned.proxy:
        raise HTTPException(409, "Proxy trust is set by the operator (NEXUS3D_FORWARDED_ALLOW_IPS)")
    await _change(
        context,
        user,
        f"reverse proxy {'trusted' if body.behind_proxy else 'not trusted'}",
        lambda p: p.model_copy(update={"behind_proxy": body.behind_proxy}),
    )
    return _view(context, request)


@router.put("/onboarding", operation_id="setOnboarding")
async def set_onboarding(
    body: OnboardingUpdate, context: ContextDep, user: UserDep, request: Request
) -> SettingsView:
    """Mark the setup assistant as finished (or show it again)."""
    await _change(
        context,
        user,
        "setup assistant " + ("finished" if body.done else "reopened"),
        lambda p: p.model_copy(update={"onboarding_done": body.done}),
        reconfigure=False,
    )
    return _view(context, request)
