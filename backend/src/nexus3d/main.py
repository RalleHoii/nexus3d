"""ASGI application entry point and composition root."""

import asyncio
import contextlib
import json
import logging
import os
from collections import Counter
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime
from os import PathLike
from pathlib import Path
from typing import Any, ClassVar, cast

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from nexus3d import __version__
from nexus3d.agents.hub import MAX_MESSAGE, AgentHub
from nexus3d.alerts.service import AlertService, reseal_channels
from nexus3d.api import v1
from nexus3d.api.apidocs import install_api_docs
from nexus3d.api.context import AppContext, LiveState
from nexus3d.api.problems import install_problem_handlers
from nexus3d.api.security import scope_of
from nexus3d.audit.log import record
from nexus3d.auth.mfa import reseal_totp
from nexus3d.auth.oidc import OIDC_FLOW, OidcClient
from nexus3d.auth.service import SETUP_WINDOW_SECONDS, LoginThrottle, SetupToken, has_users
from nexus3d.backup import BackupError, NewerDatabaseError, backup_service, before_upgrade
from nexus3d.chat.service import ChatService
from nexus3d.db import (
    SessionFactory,
    create_db_engine,
    create_session_factory,
    run_migrations,
    transaction,
)
from nexus3d.diagnosis.service import DiagnosisService
from nexus3d.domain import AuditAction, AuditOutcome
from nexus3d.domain.clock import Clock, SystemClock
from nexus3d.domain.egress import EgressGuard
from nexus3d.history.retention import Keep, prune
from nexus3d.incidents.broadcast import Broadcaster
from nexus3d.llm import LLMProvider
from nexus3d.preferences import store
from nexus3d.proposals.models import recover_proposals
from nexus3d.push.service import PushService
from nexus3d.rehearsal.player import Player, Running
from nexus3d.settings import Settings, get_settings
from nexus3d.sources import ConnectorGateway, Runtime
from nexus3d.tools.builtin import BUILTIN_TOOLS
from nexus3d.tools.registry import ToolEnv, ToolRegistry
from nexus3d.updates import UpdateChecker
from nexus3d.vault import Vault, load_vault
from nexus3d.wiring import Wiring

log = logging.getLogger("nexus3d")


PRUNE_EVERY = 24 * 3600.0
PRUNE_FIRST = 300.0
"""Seconds after the start before the first pruning: not in the way of starting."""


def prune_once(factory: SessionFactory, clock: Clock, keep: Keep) -> dict[str, int]:
    """Delete what is older than kept (ADR 0030), in batches of their own; audited
    when anything went."""
    now = clock.now()

    def run(batch: Callable[[Session], Counter[str]]) -> Counter[str]:
        with transaction(factory) as session:
            return batch(session)

    gone = prune(run, now, keep)
    if gone:
        with transaction(factory) as session:
            record(
                session,
                at=now,
                actor="system",
                action=AuditAction.RETENTION,
                outcome=AuditOutcome.SUCCESS,
                detail="removed by retention: "
                + ", ".join(f"{n} {what}" for what, n in gone.items()),
            )
    return gone


async def prune_daily(factory: SessionFactory, clock: Clock, keep: Keep) -> None:
    await asyncio.sleep(PRUNE_FIRST)
    while True:
        try:
            await asyncio.to_thread(prune_once, factory, clock, keep)
        except Exception:
            log.exception("pruning old data failed")
        await asyncio.sleep(PRUNE_EVERY)


def reseal_secrets(session: Session, vault: Vault, now: datetime) -> int:
    """Every secret at rest sealed with the current key (ADR 0022)."""
    return (
        store.reseal(session, vault, now)
        + reseal_totp(session, vault)
        + reseal_channels(session, vault)
    )


def create_app(
    settings: Settings | None = None,
    clock: Clock | None = None,
    assistant: LLMProvider | None = None,
) -> FastAPI:
    """``assistant`` replaces the provider built from the settings (tests, evaluation)."""
    settings = settings or get_settings()
    clock = clock or SystemClock()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        try:
            copy = await asyncio.to_thread(
                before_upgrade, settings.database_url, settings.backup_dir, clock.now()
            )
        except (BackupError, NewerDatabaseError) as exc:
            log.critical("not starting: %s", exc)  # the reason, not only a traceback
            raise
        if copy is not None:
            log.warning("copied the database to %s before changing its schema", copy)
        engine = create_db_engine(settings.database_url)
        await asyncio.to_thread(run_migrations, engine)
        factory = create_session_factory(engine)
        runtime = Runtime([], factory, clock, Broadcaster())
        runtime.self_test_target = settings.self_test_address
        updates = UpdateChecker(factory, clock, pinned=settings.update_check)
        registry = ToolRegistry(ToolEnv(factory, ConnectorGateway(lambda: runtime.sources), clock))
        for tool in BUILTIN_TOOLS:
            registry.register(tool)
        diagnosis = DiagnosisService(
            factory,
            clock,
            registry,
            max_tool_calls=settings.diagnosis_max_tool_calls,
            max_seconds=settings.diagnosis_max_seconds,
            assistant_turns=settings.llm_max_turns,
            assistant_seconds=settings.llm_max_seconds,
        )
        if interrupted := diagnosis.recover():
            log.warning("marked %d interrupted diagnosis run(s) as failed", interrupted)
        chats = ChatService(factory, clock, registry)
        with transaction(factory) as session:
            if stuck := recover_proposals(session):
                log.warning("%d proposals were interrupted by the restart", stuck)
        if interrupted := chats.recover():
            log.warning("marked %d interrupted chat answer(s) as failed", interrupted)
        vault = load_vault(
            settings.secret_key.get_secret_value() if settings.secret_key else None,
            settings.secret_key_file,
            settings.secret_key_old.get_secret_value() if settings.secret_key_old else None,
            settings.database_url,
        )
        push = PushService(
            factory,
            clock,
            vault,
            scope_of,
            subject=settings.public_url or "mailto:nexus3d@example.invalid",
        )
        runtime.listeners.append(push.kick)
        with transaction(factory) as session:
            if resealed := reseal_secrets(session, vault, clock.now()):
                log.info("sealed %d secret(s) with the current key", resealed)
        # The sync loop counts as stalled after four missed rounds, at least 5 minutes.
        stall = max(300.0, 4.0 * settings.sync_interval_seconds)

        def stalled() -> float | None:
            age = runtime.round_age()
            return age if age > stall else None

        # Where checks, alert channels and the AI may connect (finding 1 of 2026-11-05);
        # its policy follows Settings → Security.
        guard = EgressGuard()
        alerts = AlertService(
            factory,
            clock,
            vault,
            parents=lambda session: {z.name: z.parent for z in store.load(session).zones},
            webhook_hosts=settings.alert_webhook_hosts,
            stalled=stalled,
            public_url=settings.public_url,
            guard=guard,
            on_change=runtime.broadcaster.changed,
        )
        runtime.listeners.append(alerts.kick)
        agents = AgentHub(factory, clock, on_change=runtime.refresh)

        # Rehearsals of failures on the own inventory (ADR 0028), with the simulation.
        async def ended(running: Running) -> None:
            def write() -> None:
                with transaction(factory) as session:
                    record(
                        session,
                        at=clock.now(),
                        actor="system",
                        action=AuditAction.SIMULATION_CHANGED,
                        outcome=AuditOutcome.SUCCESS,
                        detail=f"rehearsal {running.title} ended"[:1000],
                    )

            await asyncio.to_thread(write)

        rehearsal = (
            Player(runtime.overlay, runtime.reevaluate, clock, ended=ended)
            if settings.simulation
            else None
        )
        backups = backup_service(settings, clock)
        live = LiveState()
        wiring = Wiring(
            settings,
            clock,
            factory,
            runtime,
            diagnosis,
            live,
            vault,
            assistant=assistant,
            agents=agents,
            backups=backups,
            guard=guard,
        )
        await wiring.apply(refresh=False)
        setup_token = SetupToken(settings.setup_token)
        with factory() as session:
            if not has_users(session) and settings.setup_token is None:
                log.warning(
                    "No account exists yet. Open the console within %d minutes to create "
                    "it; later, use the setup token: %s",
                    SETUP_WINDOW_SECONDS // 60,
                    setup_token.value,
                )
        app.state.context = AppContext(
            egress=guard,
            session_factory=factory,
            clock=clock,
            live=live,
            pinned=wiring.pinned,
            reconfigure=wiring.apply,
            broadcaster=runtime.broadcaster,
            setup_token=setup_token,
            throttle=LoginThrottle(),
            cookie_secure=settings.cookie_secure,
            allowed_origins=frozenset(o.rstrip("/") for o in settings.allowed_origins),
            diagnosis=diagnosis,
            chats=chats,
            vault=vault,
            webauthn_rp_id=settings.webauthn_rp_id,
            alerts=alerts,
            agents=agents,
            discovery=wiring.neighbourhood,
            backups=backups,
            stalled=stalled,
            metrics_token=settings.metrics_token,
            oidc=(
                OidcClient(
                    issuer=settings.oidc_issuer,
                    client_id=settings.oidc_client_id,
                    client_secret=settings.oidc_client_secret.get_secret_value(),
                    redirect_uri=f"{settings.public_url}/api/v1/auth/oidc/callback",
                    seal=lambda text: vault.seal(OIDC_FLOW, text),
                    unseal=lambda value: vault.open_sealed(OIDC_FLOW, value),
                )
                if settings.oidc_issuer
                and settings.oidc_client_id
                and settings.oidc_client_secret
                and settings.public_url
                else None
            ),
            oidc_name=settings.oidc_name,
            forward_auth=(
                (settings.forward_auth_header, settings.forward_auth_secret)
                if settings.forward_auth_header and settings.forward_auth_secret
                else None
            ),
            load=runtime.loads,
            checks=runtime.recent_checks,
            # A reading is kept for four sync rounds, at least 3 minutes.
            load_max_age=max(180.0, 4.0 * settings.sync_interval_seconds),
            rehearsal=rehearsal,
            updates=updates,
            push=push,
        )
        app.state.wiring = wiring
        await runtime.refresh()
        task = asyncio.create_task(runtime.run_forever(settings.sync_interval_seconds))
        alerting = asyncio.create_task(alerts.run_forever(settings.alert_interval_seconds))
        copying = asyncio.create_task(backups.run_forever()) if backups else None
        keep = Keep(settings.retention_investigations_days, settings.retention_audit_days)
        pruning = asyncio.create_task(prune_daily(factory, clock, keep))
        checking = asyncio.create_task(updates.run_forever())
        pushing = asyncio.create_task(push.run_forever(settings.alert_interval_seconds))
        try:
            yield
        finally:
            task.cancel()
            alerting.cancel()
            pruning.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await pruning
            checking.cancel()
            pushing.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await checking
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await pushing
            if copying is not None:
                copying.cancel()
                # Copies never stop the rest of the shutdown.
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await copying
            with contextlib.suppress(asyncio.CancelledError):
                await alerting
            if rehearsal is not None:
                await rehearsal.close()
            await diagnosis.shutdown()
            await chats.close()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            await wiring.close()
            engine.dispose()

    # No /docs, /redoc or /openapi.json for anyone (finding 4 of 2026-11-05); on
    # request, a plain reference for administrators.
    app = FastAPI(
        title="Nexus3d",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    install_problem_handlers(app)
    app.include_router(v1.router)
    if settings.api_docs:
        install_api_docs(app)
    app.add_middleware(BodyLimit)
    app.add_middleware(SecurityHeaders)
    app.add_middleware(TrustedProxies)
    if settings.web_dir is not None:

        @app.api_route("/api/{rest:path}", include_in_schema=False)
        def unknown_api_path(rest: str) -> None:
            raise HTTPException(404, "Not found")  # problem+json, not the console's 404

        # After the API routes: everything else is the single-page console.
        app.mount("/", Console(directory=settings.web_dir, html=True), name="web")
    return app


class Console(StaticFiles):
    """The built console. Its files under ``assets/`` carry a hash in their name and
    never change: cached for a year. Everything else (``index.html``, the service
    worker, the icons) is checked again every time, so an update is seen at once: a
    cached ``index.html`` asked for chunks the update had removed, and the 3D view
    stayed black (finding 3 of 2026-11-05)."""

    def file_response(
        self,
        full_path: PathLike[str] | str,
        stat_result: os.stat_result,
        scope: Scope,
        status_code: int = 200,
    ) -> Response:
        response = super().file_response(full_path, stat_result, scope, status_code)
        relative = Path(full_path).resolve().relative_to(Path(str(self.directory)).resolve())
        hashed = relative.parts[:1] == ("assets",)
        response.headers["cache-control"] = (
            "public, max-age=31536000, immutable" if hashed else "no-cache"
        )
        return response


# Scripts and styles only from this origin, nothing inline (finding 8 of 2026-11-05:
# React sets the labels' positions through the DOM, which the policy does not limit,
# not through style attributes); data URIs for fonts and images.
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self'; "
    "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'"
)
# Nothing the console uses; a page that got script into it still could not ask for them.
PERMISSIONS_POLICY = (
    "camera=(), microphone=(), geolocation=(), payment=(), usb=(), serial=(), "
    "bluetooth=(), hid=(), midi=(), display-capture=()"
)


MAX_BODY_BYTES = 4 * 1024 * 1024
"""A request's body; the largest one needed is an imported configuration (1 MiB of text,
more once escaped as JSON)."""


class BodyLimit:
    """Pure ASGI middleware: a body above the limit is refused with 413 before it is
    read into memory, by its declared length or, without one, while it streams in.
    Without it, anyone (also before signing in) could make the server buffer any size."""

    def __init__(self, app: ASGIApp, limit: int = MAX_BODY_BYTES) -> None:
        self.app = app
        self.limit = limit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        for name, value in scope["headers"]:
            if name == b"content-length" and (not value.isdigit() or int(value) > self.limit):
                await _too_large(send)
                return
        seen = 0

        async def counted() -> Message:
            nonlocal seen
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body", b""))
                if seen > self.limit:
                    raise HTTPException(413, "The request is too large")
            return message

        await self.app(scope, counted, send)


_TOO_LARGE = json.dumps({
    "type": "about:blank", "title": "Content Too Large", "status": 413,
    "detail": "The request is too large",
}).encode()  # fmt: skip


async def _too_large(send: Send) -> None:
    headers = [
        (b"content-type", b"application/problem+json"),
        (b"content-length", str(len(_TOO_LARGE)).encode()),
    ]
    await send({"type": "http.response.start", "status": 413, "headers": headers})
    await send({"type": "http.response.body", "body": _TOO_LARGE})


class SecurityHeaders:
    """Pure ASGI middleware (streams such as SSE pass through untouched)."""

    HEADERS: ClassVar[list[tuple[bytes, bytes]]] = [
        (b"x-content-type-options", b"nosniff"),
        (b"referrer-policy", b"no-referrer"),
        (b"x-frame-options", b"DENY"),
        (b"content-security-policy", CONTENT_SECURITY_POLICY.encode()),
        # A window this console opens (a release page) cannot reach back into it.
        (b"cross-origin-opener-policy", b"same-origin"),
        (b"permissions-policy", PERMISSIONS_POLICY.encode()),
    ]

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                present = {k.lower() for k, _ in message.get("headers", [])}
                message["headers"] = [
                    *message.get("headers", []),
                    *((k, v) for k, v in self.HEADERS if k not in present),
                ]
            await send(message)

        await self.app(scope, receive, with_headers)


# Where reverse proxies of container platforms run (Coolify, Traefik, Caddy, ...).
PRIVATE_NETWORKS = [
    "127.0.0.0/8",
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "::1",
    "fc00::/7",
]


class TrustedProxies:
    """Honours ``X-Forwarded-For``/``-Proto`` from proxies on private networks once the
    console says Nexus3d runs behind one (ADR 0015). ``NEXUS3D_FORWARDED_ALLOW_IPS``
    configures uvicorn instead and pins the setting."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        # uvicorn types ASGI more narrowly than Starlette; the protocol is the same.
        self.proxied: Any = ProxyHeadersMiddleware(cast(Any, app), trusted_hosts=PRIVATE_NETWORKS)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        context: AppContext | None = (
            getattr(scope["app"].state, "context", None) if "app" in scope else None
        )
        if (
            scope["type"] in ("http", "websocket")
            and context is not None
            and context.live.behind_proxy
            and not context.pinned.proxy
        ):
            await self.proxied(scope, receive, send)
            return
        await self.app(scope, receive, send)


def run() -> None:
    from nexus3d.cli import main  # export/import need no server

    # Files Nexus3d creates (database, its journal, copies, the key) are its own only.
    os.umask(0o077)
    raise SystemExit(main(serve=serve))


def serve() -> None:
    settings = get_settings()
    proxied = settings.forwarded_allow_ips is not None
    uvicorn.run(
        "nexus3d.main:app",
        host=settings.host,
        port=settings.port,
        proxy_headers=proxied,
        forwarded_allow_ips=settings.forwarded_allow_ips if proxied else None,
        # WebSocket frames (only agents use them) are refused above the protocol's
        # limit before they are buffered (ADR 0025).
        ws_max_size=MAX_MESSAGE,
        server_header=False,  # no "server: uvicorn" (finding 5 of 2026-11-05)
    )


app = create_app()
