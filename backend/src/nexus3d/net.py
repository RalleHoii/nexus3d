"""Connections under the egress rules (``nexus3d.domain.egress``): the name is resolved
once, the address checked, and the connection goes to exactly that address. HTTP keeps
the name in the ``Host`` header and for TLS (SNI and the certificate check), so a
rebinding DNS answer cannot move a check to another address between check and use."""

import asyncio
import smtplib
import socket
import ssl
from typing import Any

import httpx2

from nexus3d.domain.egress import EgressGuard, EgressRefused

_DEFAULT_PORT = {"http": 80, "https": 443}


class GuardedTransport(httpx2.AsyncBaseTransport):
    """An httpx transport that sends every request to the checked address of its host.
    Redirects are not followed by the clients that use it; if one were, its target
    would go through here as well."""

    def __init__(self, guard: EgressGuard, inner: httpx2.AsyncBaseTransport | None = None) -> None:
        self._guard = guard
        self._inner = inner or httpx2.AsyncHTTPTransport()

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        host = request.url.host
        port = request.url.port or _DEFAULT_PORT.get(request.url.scheme, 80)
        try:
            address = await self._guard.resolve(host, port)
        except EgressRefused as exc:
            raise httpx2.ConnectError(str(exc), request=request) from exc
        except OSError as exc:
            raise httpx2.ConnectError(str(exc), request=request) from exc
        if address != host:
            request.url = request.url.copy_with(host=address)
            request.extensions = {**request.extensions, "sni_hostname": host}
        # The Host header was set from the name when the request was built.
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self._inner.aclose()


def guarded_client(guard: EgressGuard | None, **kwargs: Any) -> httpx2.AsyncClient:
    """An ``httpx2.AsyncClient`` under ``guard`` (none: unguarded, for tests)."""
    if guard is None:
        return httpx2.AsyncClient(**kwargs)
    return httpx2.AsyncClient(transport=GuardedTransport(guard), **kwargs)


async def open_connection(
    guard: EgressGuard | None,
    host: str,
    port: int,
    *,
    ssl_context: ssl.SSLContext | None = None,
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """``asyncio.open_connection`` to the checked address of ``host``; TLS still checks
    the certificate against the name."""
    address = host if guard is None else await guard.resolve(host, port)
    if ssl_context is None:
        return await asyncio.open_connection(address, port)
    return await asyncio.open_connection(address, port, ssl=ssl_context, server_hostname=host)


def resolve_sync(guard: EgressGuard, host: str, port: int) -> str:
    """The checked address, from a worker thread (SMTP runs in one)."""
    return asyncio.run(guard.resolve(host, port))


class _Pinned:
    """Connect smtplib to the checked address while TLS uses the name."""

    _address: str

    def _get_socket(self, host: str, port: int, timeout: float) -> socket.socket:
        return socket.create_connection((self._address, port), timeout)


class GuardedSMTP(_Pinned, smtplib.SMTP):
    def __init__(self, address: str, host: str, port: int, timeout: float) -> None:
        self._address = address
        super().__init__(host, port, timeout=timeout)


class GuardedSMTPSSL(smtplib.SMTP_SSL):
    def __init__(
        self, address: str, host: str, port: int, timeout: float, context: ssl.SSLContext
    ) -> None:
        self._address = address
        super().__init__(host, port, timeout=timeout, context=context)

    def _get_socket(self, host: str, port: int, timeout: float) -> socket.socket:
        raw = socket.create_connection((self._address, port), timeout)
        return self.context.wrap_socket(raw, server_hostname=host)
