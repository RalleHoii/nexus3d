"""Settings made in the console: setup assistant and settings dialog (ADR 0015).

What the operator fixed (environment variables, ``nexus.yaml``) is shown but cannot be
changed here. The AI provider's API key can be set and removed, never read back.
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from nexus3d.api.context import AppContext, ContextDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.api.security import UserDep
from nexus3d.audit.log import record
from nexus3d.config import ProbeSourceConfig, SourceConfig
from nexus3d.db import transaction
from nexus3d.domain import AuditAction, AuditOutcome
from nexus3d.preferences import store
from nexus3d.preferences.portable import (
    ImportPlan,
    InvalidDocumentError,
    Mode,
    export_text,
    plan_import,
    read_document,
)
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
    shadowed_sources: list[str]
    """Console sources ignored because ``nexus.yaml`` now uses their names; saving the
    sources again drops them."""
    assistant: AssistantSetting
    proxy: ProxySetting
    onboarding_done: bool


class _Update(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DemoUpdate(_Update):
    enabled: bool


class SourcesUpdate(_Update):
    sources: list[SourceConfig] = Field(max_length=50)


class AssistantUpdate(_Update):
    provider: Provider
    model: str | None = Field(default=None, max_length=200)
    base_url: str | None = Field(default=None, max_length=500)
    effort: Effort = "high"
    api_key: SecretStr | None = Field(default=None, max_length=500)
    """A new key. Omitted, the stored one is kept as long as provider and server address
    stay the same; a key is never sent anywhere but where it was entered for."""
    remove_api_key: bool = False


class ProxyUpdate(_Update):
    behind_proxy: bool


class OnboardingUpdate(_Update):
    done: bool


class ImportRequest(_Update):
    content: str = Field(max_length=1_100_000)
    """The exported YAML (or JSON) document."""
    mode: Mode = "merge"
    """``merge`` keeps sources the document does not mention; ``replace`` removes them."""


class ImportPreview(BaseModel):
    valid: bool
    errors: list[str]
    """Why the document cannot be imported; nothing is changed then."""
    added: list[str]
    changed: list[str]
    removed: list[str]
    unchanged: list[str]
    settings: list[str]
    notes: list[str]


@dataclass(frozen=True, slots=True)
class _Changed:
    preferences: Preferences
    detail: str
    """For the audit log; never contains the key."""
    api_key: str | Literal[False] | None = False
    """The key to store; None removes it, False leaves it."""


def _view(context: AppContext, request: Request) -> SettingsView:
    with context.session_factory() as session:
        preferences = store.load(session)
        has_key = store.api_key(session) is not None
    pinned = context.pinned
    assistant = preferences.assistant
    taken = _taken(context)
    return SettingsView(
        demo=DemoSetting(enabled=context.live.demo, pinned=pinned.demo),
        sources=[s for s in preferences.sources if s.name not in taken],
        file_sources=list(pinned.file_sources),
        shadowed_sources=[s.name for s in preferences.sources if s.name in taken],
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


def _taken(context: AppContext) -> set[str]:
    return {"demo"} | {s.name for s in context.pinned.file_sources}


async def _change(
    context: AppContext,
    user: UserDep,
    change: Callable[[Preferences, str | None], _Changed],
    *,
    reconfigure: bool = True,
) -> None:
    """Apply ``change`` to the stored settings and key, audit it, then rebuild what
    depends on them. Changes are serialised, each on the latest stored state."""

    def _save() -> None:
        with store.WRITES, transaction(context.session_factory) as session:
            now = context.clock.now()
            try:
                changed = change(store.load(session), store.api_key(session))
            except ValidationError as exc:
                raise HTTPException(422, _first_error(exc)) from None
            store.save(session, changed.preferences, now)
            if changed.api_key is not False:
                store.set_api_key(session, changed.api_key, now)
            record(
                session,
                at=now,
                actor=user.username,
                action=AuditAction.SETTINGS_CHANGED,
                outcome=AuditOutcome.SUCCESS,
                detail=changed.detail,
            )

    await asyncio.to_thread(_save)
    if reconfigure:
        await context.reconfigure()


def _first_error(exc: ValidationError) -> str:
    errors = exc.errors()
    if not errors:
        return "Invalid settings"
    where = ".".join(str(part) for part in errors[0]["loc"])
    return f"{errors[0]['msg']} ({where})" if where else str(errors[0]["msg"])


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
        lambda p, _: _Changed(
            p.model_copy(update={"demo": body.enabled}),
            f"demo {'on' if body.enabled else 'off'}",
        ),
    )
    return _view(context, request)


@router.put("/sources", operation_id="setSources")
async def set_sources(
    body: SourcesUpdate, context: ContextDep, user: UserDep, request: Request
) -> SettingsView:
    """Replace the sources managed in the console. Their first check runs right away;
    follow it under ``/sources``."""
    if clash := sorted(_taken(context) & {s.name for s in body.sources}):
        raise HTTPException(422, f"Source names already in use: {', '.join(clash)}")
    detail = "sources: " + (", ".join(_summary(s) for s in body.sources) or "none")
    await _change(
        context,
        user,
        lambda p, _: _Changed(
            Preferences.model_validate({**p.model_dump(), "sources": body.sources}),
            detail[:500],
        ),
    )
    return _view(context, request)


@router.put("/assistant", operation_id="setAssistant")
async def set_assistant(
    body: AssistantUpdate, context: ContextDep, user: UserDep, request: Request
) -> SettingsView:
    """Choose the AI assistant. The API key is stored but never returned, and it is only
    used for the provider and server address it was entered with."""
    if context.pinned.assistant:
        raise HTTPException(409, "The AI assistant is set by the operator (NEXUS3D_LLM_*)")
    new_key = body.api_key.get_secret_value().strip() if body.api_key else None
    try:
        preference = AssistantPreference(
            provider=body.provider,
            model=body.model or None,
            base_url=body.base_url or None,
            effort=body.effort,
        )
    except ValidationError as exc:
        raise HTTPException(422, _first_error(exc)) from None

    def change(p: Preferences, stored: str | None) -> _Changed:
        same_target = (p.assistant.provider, p.assistant.base_url) == (
            preference.provider,
            preference.base_url,
        )
        if body.remove_api_key and not new_key:
            key = None
        elif new_key:
            key = new_key
        else:
            # Moving a stored key to another provider or server would let anyone with a
            # session send it to an address of their choice.
            key = stored if same_target else None
        if preference.provider == "anthropic" and not key:
            raise HTTPException(
                422,
                "Enter the API key: a stored key is only used for the provider and "
                "address it was entered for"
                if stored
                else "Anthropic needs an API key",
            )
        detail = f"assistant: {preference.provider}"
        if preference.model:
            detail += f" {preference.model}"
        if key != stored:
            detail += ", new key" if key else ", key removed"
        return _Changed(
            p.model_copy(update={"assistant": preference}),
            detail,
            api_key=False if key == stored else key,
        )

    await _change(context, user, change)
    return _view(context, request)


@router.put("/proxy", operation_id="setProxy")
async def set_proxy(
    body: ProxyUpdate, context: ContextDep, user: UserDep, request: Request
) -> SettingsView:
    """Trust ``X-Forwarded-For``/``-Proto`` from proxies on private networks. Clients
    on a private network can then choose the address Nexus3d sees for them."""
    if context.pinned.proxy:
        raise HTTPException(409, "Proxy trust is set by the operator (NEXUS3D_FORWARDED_ALLOW_IPS)")
    await _change(
        context,
        user,
        lambda p, _: _Changed(
            p.model_copy(update={"behind_proxy": body.behind_proxy}),
            f"reverse proxy {'trusted' if body.behind_proxy else 'not trusted'}",
        ),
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
        lambda p, _: _Changed(
            p.model_copy(update={"onboarding_done": body.done}),
            "setup assistant " + ("finished" if body.done else "reopened"),
        ),
        reconfigure=False,
    )
    return _view(context, request)


@router.get(
    "/export",
    operation_id="exportSettings",
    response_class=Response,
    responses={200: {"content": {"application/yaml": {}}, "description": "The configuration."}},
)
def export_settings(context: ContextDep, user: UserDep) -> Response:
    """The console's configuration as YAML, without secrets (ADR 0016)."""
    with transaction(context.session_factory) as session:
        text = export_text(store.load(session))
        record(
            session,
            at=context.clock.now(),
            actor=user.username,
            action=AuditAction.SETTINGS_CHANGED,
            outcome=AuditOutcome.SUCCESS,
            detail="configuration exported",
        )
    return Response(
        text,
        media_type="application/yaml",
        headers={"Content-Disposition": 'attachment; filename="nexus3d-config.yaml"'},
    )


def _plan(context: AppContext, current: Preferences, body: ImportRequest) -> ImportPlan:
    pinned = context.pinned
    return plan_import(
        current,
        read_document(body.content),
        body.mode,
        reserved=_taken(context),
        pinned_demo=pinned.demo,
        pinned_assistant=pinned.assistant,
        pinned_proxy=pinned.proxy,
    )


@router.post("/import/preview", operation_id="previewImport")
def preview_import(body: ImportRequest, context: ContextDep) -> ImportPreview:
    """What an import would change. Changes nothing."""
    with context.session_factory() as session:
        current = store.load(session)
    try:
        plan = _plan(context, current, body)
    except InvalidDocumentError as exc:
        return ImportPreview(
            valid=False,
            errors=exc.errors,
            added=[],
            changed=[],
            removed=[],
            unchanged=[],
            settings=[],
            notes=[],
        )
    return ImportPreview(
        valid=True,
        errors=[],
        added=plan.added,
        changed=plan.changed,
        removed=plan.removed,
        unchanged=plan.unchanged,
        settings=plan.settings,
        notes=plan.notes,
    )


@router.post("/import", operation_id="importSettings")
async def import_settings(
    body: ImportRequest, context: ContextDep, user: UserDep, request: Request
) -> SettingsView:
    """Apply an exported configuration as a whole, or nothing (422 with the reasons)."""

    def change(p: Preferences, stored: str | None) -> _Changed:
        try:
            plan = _plan(context, p, body)
        except InvalidDocumentError as exc:
            raise HTTPException(422, "; ".join(exc.errors)[:2000]) from None
        detail = f"configuration imported ({body.mode}): {plan.summary()}"
        if plan.drop_key and stored:
            detail += ", key removed"
        return _Changed(
            plan.preferences, detail[:500], api_key=None if plan.drop_key and stored else False
        )

    await _change(context, user, change)
    return _view(context, request)
