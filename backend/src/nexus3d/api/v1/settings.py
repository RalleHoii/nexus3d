"""Settings made in the console: setup assistant and settings dialog (ADR 0015).

What the operator fixed (environment variables, ``nexus.yaml``) is shown but cannot be
changed here. The AI provider's API key can be set and removed, never read back.
"""

import asyncio
import collections
import re
import time
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from nexus3d.api import scope as area
from nexus3d.api.assistant import require_assistant
from nexus3d.api.context import AppContext, ContextDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.api.security import AdminDep, CurrentUser, UserDep
from nexus3d.api.v1.changes import Changed, apply_change, first_error, taken_names
from nexus3d.audit.log import record
from nexus3d.config import (
    MAX_NOTES,
    NAME,
    ManualSourceConfig,
    NexusConfig,
    ProbeSourceConfig,
    ProxmoxSourceConfig,
    SourceConfig,
    Theme,
    check_notes,
)
from nexus3d.db import transaction
from nexus3d.domain import AuditAction, AuditOutcome, Role
from nexus3d.llm import LLMError, LLMFailure, Usage, parse_json_object
from nexus3d.preferences import store
from nexus3d.preferences.portable import (
    ImportPlan,
    InvalidDocumentError,
    Mode,
    export_text,
    plan_import,
    read_document,
)
from nexus3d.preferences.store import (
    AssistantPreference,
    Effort,
    EgressPreference,
    Preferences,
    Provider,
)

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
    preset: str | None
    require_zdr: bool
    api_key_set: bool
    """Whether a key is stored; the key itself is never returned."""
    pinned: bool
    """Set by the operator (``NEXUS3D_LLM_*``)."""
    active: bool
    """An assistant is in use for new investigations."""


class AiSetting(BaseModel):
    enabled: bool
    """The console uses AI at all (ADR 0026); off, every AI element is hidden."""
    pinned: bool
    """Set by the operator (``NEXUS3D_AI_ENABLED``)."""
    notes: str | None = None
    """The administrators' instructions for the assistant (administrators only)."""


class AppearanceSetting(BaseModel):
    theme_default: Theme | None
    """The installation's theme (ADR 0018); None: Neon night (a light system
    preference only suggests a light theme). Each account may choose its own."""


class ProxySetting(BaseModel):
    behind_proxy: bool
    pinned: bool
    """Set by the operator (``NEXUS3D_FORWARDED_ALLOW_IPS``)."""
    detected: bool
    """This request came through a proxy (it carries ``X-Forwarded-For``)."""


class EgressSetting(BaseModel):
    """Where checks, alert channels and the AI may connect besides the internet; some
    addresses never (link-local, metadata, Nexus3d itself, its internal services)."""

    lan: bool
    loopback: bool
    networks: list[str]
    lan_pinned: bool = False
    loopback_pinned: bool = False
    """Fixed by ``NEXUS3D_EGRESS_LAN`` / ``NEXUS3D_EGRESS_LOOPBACK``."""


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
    ai: AiSetting
    appearance: AppearanceSetting
    proxy: ProxySetting
    onboarding_done: bool
    revision: str
    """Send it back with ``PUT /sources``: a save based on an older state is refused."""
    require_2fa_admins: bool = False
    """Administrators must set up a second factor (ADR 0021)."""
    require_2fa_pinned: bool = False
    """Set by ``NEXUS3D_REQUIRE_2FA_ADMINS``; cannot be changed in the console."""
    tokens: list[str] = Field(default_factory=list)
    """Sources with a token stored (ADR 0031); the secrets are never returned.
    Administrators only."""
    egress: EgressSetting | None = None


class _Update(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DemoUpdate(_Update):
    enabled: bool


class SourcesUpdate(_Update):
    sources: list[SourceConfig] = Field(max_length=50)
    revision: str | None = Field(default=None, max_length=64)
    """The ``revision`` the list was based on; 409 if the settings changed since."""


STALE = (
    "The settings changed in the meantime (in the console or another tab). "
    "Load the current state and try again."
)


class AssistantUpdate(_Update):
    provider: Provider
    model: str | None = Field(default=None, max_length=200)
    base_url: str | None = Field(default=None, max_length=500)
    effort: Effort = "high"
    preset: str | None = Field(default=None, max_length=40)
    """The console's preset (e.g. ``openrouter``), for display only."""
    require_zdr: bool = False
    """OpenRouter only: route only to endpoints without data retention (ADR 0019)."""
    api_key: SecretStr | None = Field(default=None, max_length=500)
    """A new key. Omitted, the stored one is kept as long as provider and server address
    stay the same; a key is never sent anywhere but where it was entered for."""
    remove_api_key: bool = False


class ProxyUpdate(_Update):
    behind_proxy: bool


class AiUpdate(_Update):
    enabled: bool


class AppearanceUpdate(_Update):
    theme_default: Theme | None


class OnboardingUpdate(_Update):
    done: bool


class SecurityUpdate(_Update):
    require_2fa_admins: bool


class EgressUpdate(_Update):
    lan: bool
    loopback: bool
    networks: list[str] = Field(default_factory=list, max_length=50)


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


def _scoped(p: Preferences, user: CurrentUser, refs: set[str] | None) -> list[SourceConfig]:
    """The console's inventory as a user with a scope may see it: entries declared by
    hand and websites in its zones, with references only to what it sees (ADR 0020)."""
    out: list[SourceConfig] = []
    for s in p.sources:
        if isinstance(s, ManualSourceConfig):
            resources = [
                area.without_hidden_refs(r, s.name, refs)
                for r in s.resources
                if user.sees_zone(r.zone or s.zone)
            ]
            if resources:
                out.append(s.model_copy(update={"resources": resources}))
        elif isinstance(s, ProbeSourceConfig):
            endpoints = [e for e in s.endpoints if user.sees_zone(e.zone or s.zone)]
            if endpoints:
                out.append(s.model_copy(update={"endpoints": endpoints}))
    return out


def _egress(context: AppContext) -> EgressSetting:
    policy = context.egress.policy
    return EgressSetting(
        lan=policy.lan,
        loopback=policy.loopback,
        networks=[str(n) for n in policy.networks],
        lan_pinned=context.pinned.egress_lan,
        loopback_pinned=context.pinned.egress_loopback,
    )


def _view(context: AppContext, request: Request, user: CurrentUser | None = None) -> SettingsView:
    """The settings; for everyone but administrators only what they need to work on the
    inventory in their area (``user``)."""
    with context.session_factory() as session:
        preferences = store.load(session)
        has_key = store.has_api_key(session)
        tokens = sorted(store.source_tokens(session, preferences))
        refs = (
            area.visible_refs(session, user, preferences)
            if user is not None and not user.everything
            else None
        )
    if user is not None and not user.allows(Role.ADMIN):
        taken = taken_names(context)
        mine = [s for s in preferences.sources if s.name not in taken]
        sources = _scoped(preferences.model_copy(update={"sources": mine}), user, refs)
        if not user.everything:
            preferences = preferences.model_copy(update={"zones": []})
        return SettingsView(
            demo=DemoSetting(enabled=context.live.demo, pinned=True),
            sources=sources,
            file_sources=[],
            shadowed_sources=[],
            assistant=AssistantSetting(
                provider=preferences.assistant.provider,
                model=preferences.assistant.model,
                base_url=None,
                effort=preferences.assistant.effort,
                preset=None,
                require_zdr=preferences.assistant.require_zdr,
                api_key_set=has_key,
                pinned=True,
                active=context.diagnosis.assistant is not None,
            ),
            ai=AiSetting(enabled=context.live.ai_enabled, pinned=True),
            appearance=AppearanceSetting(theme_default=preferences.theme_default),
            proxy=ProxySetting(behind_proxy=context.live.behind_proxy, pinned=True, detected=False),
            onboarding_done=True,
            revision=store.revision(preferences),
            require_2fa_admins=context.pinned.require_2fa or preferences.require_2fa_admins,
            require_2fa_pinned=context.pinned.require_2fa,
            egress=_egress(context),
        )
    pinned = context.pinned
    assistant = preferences.assistant
    taken = taken_names(context)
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
            preset=assistant.preset,
            require_zdr=assistant.require_zdr,
            api_key_set=has_key,
            pinned=pinned.assistant,
            active=context.diagnosis.assistant is not None,
        ),
        ai=AiSetting(
            enabled=context.live.ai_enabled, pinned=pinned.ai, notes=preferences.assistant_notes
        ),
        appearance=AppearanceSetting(theme_default=preferences.theme_default),
        proxy=ProxySetting(
            behind_proxy=context.live.behind_proxy,
            pinned=pinned.proxy,
            detected="x-forwarded-for" in request.headers,
        ),
        onboarding_done=preferences.onboarding_done,
        tokens=tokens,
        revision=store.revision(preferences),
        require_2fa_admins=context.pinned.require_2fa or preferences.require_2fa_admins,
        require_2fa_pinned=context.pinned.require_2fa,
        egress=_egress(context),
    )


def _summary(source: SourceConfig) -> str:
    if isinstance(source, ProbeSourceConfig):
        return f"{source.name} (websites: {len(source.endpoints)})"
    if isinstance(source, ManualSourceConfig):
        return f"{source.name} (by hand: {len(source.resources)})"
    return f"{source.name} ({source.kind})"


@router.get("", operation_id="getSettings")
def get_settings(context: ContextDep, request: Request, user: UserDep) -> SettingsView:
    """Everything for administrators; for others, the inventory entries in their area."""
    return _view(context, request, user)


@router.put("/demo", operation_id="setDemo")
async def set_demo(
    body: DemoUpdate, context: ContextDep, user: AdminDep, request: Request
) -> SettingsView:
    if context.pinned.demo:
        raise HTTPException(409, "The demo is set by the operator (NEXUS3D_DEMO)")
    await apply_change(
        context,
        user,
        lambda p, _: Changed(
            p.model_copy(update={"demo": body.enabled}),
            f"demo {'on' if body.enabled else 'off'}",
        ),
    )
    return _view(context, request)


@router.put("/sources", operation_id="setSources")
async def set_sources(
    body: SourcesUpdate, context: ContextDep, user: AdminDep, request: Request
) -> SettingsView:
    """Replace the sources managed in the console. Their first check runs right away;
    follow it under ``/sources``."""
    if clash := sorted(taken_names(context) & {s.name for s in body.sources}):
        raise HTTPException(422, f"Source names already in use: {', '.join(clash)}")
    detail = "sources: " + (", ".join(_summary(s) for s in body.sources) or "none")

    def change(p: Preferences, _key: str | None) -> Changed:
        if body.revision is not None and body.revision != store.revision(p):
            raise HTTPException(409, STALE)
        return Changed(
            Preferences.model_validate({**p.model_dump(), "sources": body.sources}),
            detail[:500],
        )

    await apply_change(context, user, change)
    return _view(context, request)


class TokenUpdate(_Update):
    secret: SecretStr | None = Field(default=None)
    """The token's secret (a UUID for Proxmox); None removes it."""


TOKEN_SECRET = re.compile(r"^[A-Za-z0-9._~+/=-]{8,200}$")


@router.put("/sources/{name}/token", operation_id="setSourceToken")
async def set_source_token(
    name: Annotated[str, Path(pattern=NAME)],
    body: TokenUpdate,
    context: ContextDep,
    user: AdminDep,
    request: Request,
) -> SettingsView:
    """Store a source's token secret, encrypted (ADR 0031). It is never returned, never
    exported, and removed with its source."""
    secret = body.secret.get_secret_value().strip() if body.secret else None
    if secret is not None and not TOKEN_SECRET.match(secret):
        raise HTTPException(422, "The secret is 8 to 200 letters, digits or -._~+/=")

    def change(p: Preferences, _key: str | None) -> Changed:
        source = next(
            (s for s in p.sources if isinstance(s, ProxmoxSourceConfig) and s.name == name), None
        )
        if source is None:
            raise HTTPException(404, "No Proxmox source of that name")
        return Changed(
            p,
            f"token of source {name} {'stored' if secret else 'removed'}",
            also=lambda session: store.set_source_token(
                session, source, secret, context.clock.now(), context.vault
            ),
        )

    await apply_change(context, user, change)
    return _view(context, request)


class AssistantTest(BaseModel):
    ok: bool
    failure: str | None
    """A coarse code, as in investigations and the chat."""
    detail: str | None
    """The provider's own words (HTTP status and message, shortened, key-like strings
    masked): untrusted text, shown as text."""
    model: str | None
    endpoint: str | None
    seconds: float
    input_tokens: int
    output_tokens: int


_TESTS: collections.deque[float] = collections.deque()
TESTS_PER_MINUTE = 10
_TEST_SCHEMA = {
    "type": "object",
    "properties": {"ok": {"type": "boolean"}},
    "required": ["ok"],
    "additionalProperties": False,
}


@router.post("/assistant/test", operation_id="testAssistant")
async def test_assistant(context: ContextDep, user: AdminDep) -> AssistantTest:
    """One small request to the saved provider, as investigations and the chat make
    it, and what came back. Nothing about the infrastructure is sent."""
    provider = require_assistant(context)
    now = time.monotonic()
    while _TESTS and now - _TESTS[0] > 60:
        _TESTS.popleft()
    if len(_TESTS) >= TESTS_PER_MINUTE:
        raise HTTPException(429, f"At most {TESTS_PER_MINUTE} tests a minute")
    _TESTS.append(now)
    d = provider.disclosure
    usage, model, failure, detail = Usage(), d.model, None, None
    try:
        async with asyncio.timeout(60):
            conversation = provider.start(
                "You check that the connection to you works.", [], _TEST_SCHEMA
            )
            turn = await conversation.send(text='Answer with exactly {"ok": true}.')
        usage, model = turn.usage, turn.model or model
        if parse_json_object(turn.text).get("ok") is not True:
            failure = LLMFailure.INVALID_OUTPUT.value
    except LLMError as exc:
        usage, model = exc.usage, exc.model or model
        failure, detail = exc.failure.value, exc.detail or None
    except TimeoutError:
        failure = LLMFailure.TIMEOUT.value
    seconds = round(time.monotonic() - now, 2)
    with context.session_factory() as session:
        record(
            session,
            at=context.clock.now(),
            actor=user.username,
            action=AuditAction.SETTINGS_CHANGED,
            outcome=AuditOutcome.FAILED if failure else AuditOutcome.SUCCESS,
            detail=f"AI connection tested: {failure or 'ok'} ({d.endpoint}, {model})"[:1000],
        )
        session.commit()
    return AssistantTest(
        ok=failure is None,
        failure=failure,
        detail=detail,
        model=model,
        endpoint=d.endpoint,
        seconds=seconds,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
    )


@router.put("/assistant", operation_id="setAssistant")
async def set_assistant(
    body: AssistantUpdate, context: ContextDep, user: AdminDep, request: Request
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
            preset=body.preset or None,
            require_zdr=body.require_zdr,
        )
    except ValidationError as exc:
        raise HTTPException(422, first_error(exc)) from None

    def change(p: Preferences, stored: str | None) -> Changed:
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
        if preference.require_zdr:
            detail += ", zero data retention required"
        if key != stored:
            detail += ", new key" if key else ", key removed"
        return Changed(
            p.model_copy(update={"assistant": preference}),
            detail,
            api_key=False if key == stored else key,
        )

    await apply_change(context, user, change)
    return _view(context, request)


@router.put("/proxy", operation_id="setProxy")
async def set_proxy(
    body: ProxyUpdate, context: ContextDep, user: AdminDep, request: Request
) -> SettingsView:
    """Trust ``X-Forwarded-For``/``-Proto`` from proxies on private networks. Clients
    on a private network can then choose the address Nexus3d sees for them."""
    if context.pinned.proxy:
        raise HTTPException(409, "Proxy trust is set by the operator (NEXUS3D_FORWARDED_ALLOW_IPS)")
    await apply_change(
        context,
        user,
        lambda p, _: Changed(
            p.model_copy(update={"behind_proxy": body.behind_proxy}),
            f"reverse proxy {'trusted' if body.behind_proxy else 'not trusted'}",
        ),
    )
    return _view(context, request)


@router.put("/ai", operation_id="setAi")
async def set_ai(
    body: AiUpdate, context: ContextDep, user: AdminDep, request: Request
) -> SettingsView:
    """Use AI in this console or not (ADR 0026). Off: no chat, investigations without
    the AI stage, no proposals, nothing sent to a provider; its settings stay."""
    if context.pinned.ai:
        raise HTTPException(409, "AI is switched on or off by the operator (NEXUS3D_AI_ENABLED)")
    await apply_change(
        context,
        user,
        lambda p, _: Changed(
            p.model_copy(update={"ai_enabled": body.enabled}),
            f"AI in the console {'switched on' if body.enabled else 'switched off'}",
        ),
    )
    return _view(context, request)


class NotesUpdate(_Update):  # checked by check_notes
    notes: str | None = Field(default=None, max_length=MAX_NOTES)


@router.put("/ai/notes", operation_id="setAssistantNotes")
async def set_assistant_notes(
    body: NotesUpdate, context: ContextDep, user: AdminDep, request: Request
) -> SettingsView:
    """The administrators' own instructions for the assistant: conventions and context
    (names, what matters most). They come after the standing instructions and never
    lift its rules; changes are audited."""
    try:
        notes = check_notes(body.notes)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    await apply_change(
        context,
        user,
        lambda p, _: Changed(
            p.model_copy(update={"assistant_notes": notes}),
            f"assistant notes set ({len(notes)} characters)"
            if notes
            else "assistant notes removed",
        ),
    )
    return _view(context, request)


@router.put("/appearance", operation_id="setAppearance")
async def set_appearance(
    body: AppearanceUpdate, context: ContextDep, user: AdminDep, request: Request
) -> SettingsView:
    """The installation's theme, for accounts without their own and the sign-in page."""
    await apply_change(
        context,
        user,
        lambda p, _: Changed(
            p.model_copy(update={"theme_default": body.theme_default}),
            f"theme of the installation: {body.theme_default or 'automatic'}",
        ),
        reconfigure=False,
    )
    return _view(context, request)


@router.put("/onboarding", operation_id="setOnboarding")
async def set_onboarding(
    body: OnboardingUpdate, context: ContextDep, user: AdminDep, request: Request
) -> SettingsView:
    """Mark the setup assistant as finished (or show it again)."""
    await apply_change(
        context,
        user,
        lambda p, _: Changed(
            p.model_copy(update={"onboarding_done": body.done}),
            "setup assistant " + ("finished" if body.done else "reopened"),
        ),
        reconfigure=False,
    )
    return _view(context, request)


@router.put("/security", operation_id="setSecurity")
async def set_security(
    body: SecurityUpdate, context: ContextDep, user: AdminDep, request: Request
) -> SettingsView:
    """Require a second factor of administrators (ADR 0021). Fixed by
    ``NEXUS3D_REQUIRE_2FA_ADMINS`` when the operator set it."""
    if context.pinned.require_2fa:
        raise HTTPException(409, "Set by the operator (NEXUS3D_REQUIRE_2FA_ADMINS)")
    await apply_change(
        context,
        user,
        lambda p, _: Changed(
            p.model_copy(update={"require_2fa_admins": body.require_2fa_admins}),
            "second factor "
            + ("required" if body.require_2fa_admins else "optional")
            + " for administrators",
        ),
        reconfigure=False,
    )
    return _view(context, request)


@router.put("/egress", operation_id="setEgress")
async def set_egress(
    body: EgressUpdate, context: ContextDep, user: AdminDep, request: Request
) -> SettingsView:
    """Where checks, alert channels and the AI may connect (finding 1 of 2026-11-05):
    private networks (optionally only those listed) and this machine. Administrators
    only; a part fixed by the operator cannot be changed."""
    effective = context.egress.policy
    if context.pinned.egress_lan and body.lan != effective.lan:
        raise HTTPException(409, "Set by the operator (NEXUS3D_EGRESS_LAN)")
    if context.pinned.egress_loopback and body.loopback != effective.loopback:
        raise HTTPException(409, "Set by the operator (NEXUS3D_EGRESS_LOOPBACK)")
    try:
        chosen = EgressPreference(lan=body.lan, loopback=body.loopback, networks=body.networks)
    except ValidationError as exc:
        raise HTTPException(422, first_error(exc)) from None
    networks = ", ".join(chosen.networks) or "all"
    await apply_change(
        context,
        user,
        lambda p, _: Changed(
            p.model_copy(update={"egress": chosen}),
            f"checks may reach private networks: {'yes' if chosen.lan else 'no'} "
            f"({networks}), this machine: {'yes' if chosen.loopback else 'no'}",
        ),
    )
    return _view(context, request)


@router.get(
    "/export",
    operation_id="exportSettings",
    response_class=Response,
    responses={200: {"content": {"application/yaml": {}}, "description": "The configuration."}},
)
def export_settings(context: ContextDep, user: AdminDep) -> Response:
    """The console's configuration as YAML, without secrets (ADR 0016)."""
    with transaction(context.session_factory) as session:
        text = export_text(store.load(session), skip=taken_names(context))
        record(
            session,
            at=context.clock.now(),
            actor=user.username,
            action=AuditAction.SETTINGS_EXPORTED,
            outcome=AuditOutcome.SUCCESS,
            detail="configuration exported",
        )
    return Response(
        text,
        media_type="application/yaml",
        headers={"Content-Disposition": 'attachment; filename="nexus3d-config.yaml"'},
    )


def _plan(
    context: AppContext, current: Preferences, document: NexusConfig, mode: Mode
) -> ImportPlan:
    pinned = context.pinned
    return plan_import(
        current,
        document,
        mode,
        reserved=taken_names(context),
        pinned_demo=pinned.demo,
        pinned_assistant=pinned.assistant,
        pinned_proxy=pinned.proxy,
        pinned_backup=pinned.backup,
        pinned_ai=pinned.ai,
    )


@router.post("/import/preview", operation_id="previewImport")
def preview_import(body: ImportRequest, context: ContextDep, user: AdminDep) -> ImportPreview:
    """What an import would change. Changes nothing."""
    try:
        document = read_document(body.content)
        with context.session_factory() as session:
            current = store.load(session)
        plan = _plan(context, current, document, body.mode)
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
    body: ImportRequest, context: ContextDep, user: AdminDep, request: Request
) -> SettingsView:
    """Apply an exported configuration as a whole, or nothing (422 with the reasons)."""
    try:
        # Read before taking the settings lock: other changes need not wait for it.
        document = await asyncio.to_thread(read_document, body.content)
    except InvalidDocumentError as exc:
        raise HTTPException(422, "; ".join(exc.errors)[:2000]) from None

    def change(p: Preferences, stored: str | None) -> Changed:
        try:
            plan = _plan(context, p, document, body.mode)
        except InvalidDocumentError as exc:
            raise HTTPException(422, "; ".join(exc.errors)[:2000]) from None
        detail = f"configuration imported ({body.mode}): {plan.summary()}"
        if plan.drop_key and stored:
            detail += ", key removed"
        return Changed(
            plan.preferences, detail[:500], api_key=None if plan.drop_key and stored else False
        )

    await apply_change(context, user, change)
    return _view(context, request)
