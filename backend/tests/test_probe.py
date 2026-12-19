"""Probe connector and the source configuration file, against local servers only."""

import asyncio
import ssl
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar

import httpx2
import pytest
import trustme
from pydantic import ValidationError

from nexus3d.config import load_config
from nexus3d.connectors.probe import ProbeConnector, ProbeEndpoint, evaluate_certificate
from nexus3d.domain import RelationType, ResourceType, Status
from nexus3d.domain.clock import FixedClock, SystemClock
from nexus3d.settings import Settings
from nexus3d.sources import build_sources

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)

ONE_CHECK: dict[str, Any] = {"confirm_after": 1, "retry_seconds": -1}
"""What one check says, without confirmation or a second try (test_confirmation.py)."""


class _Handler(BaseHTTPRequestHandler):
    seen: ClassVar[list[str]] = []

    def do_GET(self) -> None:
        _Handler.seen.append(self.command)
        code = {"/ok": 200, "/redirect": 302, "/missing": 404, "/broken": 500}.get(self.path, 200)
        self.send_response(code)
        if code == 302:
            self.send_header("Location", "http://203.0.113.9/elsewhere")
        self.end_headers()
        self.wfile.write(b"body is never read")

    def log_message(self, *args: object) -> None:
        pass


def _serve(context: ssl.SSLContext | None = None) -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    if context is not None:
        server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    scheme = "https" if context else "http"
    yield f"{scheme}://localhost:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


@pytest.fixture
def http_url() -> Iterator[str]:
    yield from _serve()


@pytest.fixture
def ca() -> trustme.CA:
    return trustme.CA()


@pytest.fixture
def https_url(ca: trustme.CA) -> Iterator[str]:
    server_context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ca.issue_cert("localhost").configure_cert(server_context)
    yield from _serve(server_context)


def _status(connector: ProbeConnector) -> dict[tuple[str, str], tuple[Status, str]]:
    async def run() -> dict[tuple[str, str], tuple[Status, str]]:
        try:
            return {
                (o.external_id, o.signal): (o.status, o.detail or "")
                for o in await connector.get_status()
            }
        finally:
            await connector.close()

    return asyncio.run(run())


def test_http_status_codes_and_redirects(http_url: str) -> None:
    endpoints = [
        ProbeEndpoint("ok", f"{http_url}/ok"),
        ProbeEndpoint("redirect", f"{http_url}/redirect"),
        ProbeEndpoint("missing", f"{http_url}/missing"),
        ProbeEndpoint("broken", f"{http_url}/broken"),
        ProbeEndpoint("accepted-404", f"{http_url}/missing", expect_status=(404,)),
        # "Only 2xx" (live test 2026-12-19): a redirect is not healthy then.
        ProbeEndpoint("only-2xx-redirect", f"{http_url}/redirect", expect_status=("2xx",)),
        ProbeEndpoint("only-2xx-ok", f"{http_url}/ok", expect_status=("2xx",)),
        ProbeEndpoint("mixed", f"{http_url}/redirect", expect_status=("2xx", 302, 301)),
    ]
    _Handler.seen.clear()

    status = _status(ProbeConnector(endpoints, SystemClock(), **ONE_CHECK))

    assert status[("site:ok", "http")][0] is Status.HEALTHY
    assert status[("site:ok", "http")][1].startswith("HTTP 200 in")
    assert status[("site:redirect", "http")][0] is Status.HEALTHY  # not followed
    assert status[("site:missing", "http")][0] is Status.DEGRADED
    assert status[("site:broken", "http")][0] is Status.DOWN
    assert status[("site:accepted-404", "http")][0] is Status.HEALTHY
    assert status[("site:only-2xx-redirect", "http")][0] is Status.DEGRADED
    assert "(unexpected)" in status[("site:only-2xx-redirect", "http")][1]
    assert status[("site:only-2xx-ok", "http")][0] is Status.HEALTHY
    assert status[("site:mixed", "http")][0] is Status.HEALTHY
    assert set(_Handler.seen) == {"GET"}  # read-only: GET and nothing else
    assert status[("dns:localhost", "resolution")][0] is Status.HEALTHY


def test_unreachable_and_unresolvable_endpoints_are_down() -> None:
    endpoints = [
        ProbeEndpoint("closed", "http://127.0.0.1:9/"),
        ProbeEndpoint("nowhere", "http://does-not-exist.invalid/"),
    ]

    status = _status(ProbeConnector(endpoints, SystemClock(), **ONE_CHECK))

    assert status[("site:closed", "http")] == (Status.DOWN, "connection failed")
    assert status[("dns:does-not-exist.invalid", "resolution")] == (
        Status.DOWN,
        "does not resolve",
    )


def test_tls_certificates_are_checked(https_url: str, ca: trustme.CA) -> None:
    client_context = ssl.create_default_context()
    ca.configure_trust(client_context)
    endpoint = ProbeEndpoint("secure", f"{https_url}/ok")
    trusted = ProbeConnector(
        [endpoint],
        SystemClock(),
        http_client=httpx2.AsyncClient(verify=client_context),
        ssl_context=client_context,
        **ONE_CHECK,
    )
    untrusted = ProbeConnector([endpoint], SystemClock(), **ONE_CHECK)
    cert = f"cert:localhost:{endpoint.port}"

    good = _status(trusted)
    bad = _status(untrusted)

    assert good[(cert, "validity")][0] is Status.HEALTHY
    assert good[("site:secure", "http")][0] is Status.HEALTHY
    assert bad[(cert, "validity")][0] is Status.DOWN
    assert bad[(cert, "validity")][1].startswith("certificate not trusted")
    assert bad[("site:secure", "http")][1].startswith("TLS error")


@pytest.mark.parametrize(
    ("not_after", "status"),
    [
        (NOW - timedelta(days=2), Status.DOWN),
        (NOW + timedelta(days=5), Status.DEGRADED),
        (NOW + timedelta(days=60), Status.HEALTHY),
    ],
)
def test_certificate_expiry(not_after: datetime, status: Status) -> None:
    cert = {
        "notAfter": not_after.strftime("%b %d %H:%M:%S %Y GMT"),
        "issuer": ((("organizationName", "Example CA"),),),
    }

    result, detail = evaluate_certificate(cert, NOW)

    assert result is status
    assert detail.endswith("issued by Example CA")


def test_inventory_links_sites_to_dns_and_certificates() -> None:
    connector = ProbeConnector(
        [
            ProbeEndpoint("shop", "https://shop.example/health", zone="edge"),
            ProbeEndpoint("shop-api", "https://shop.example/api"),
            ProbeEndpoint("router", "http://192.0.2.1/"),
        ],
        FixedClock(NOW),
    )

    snapshot = asyncio.run(connector.sync_resources())

    types = {r.external_id: r.type for r in snapshot.resources}
    assert types == {
        "site:shop": ResourceType.WEBSITE,
        "site:shop-api": ResourceType.WEBSITE,
        "site:router": ResourceType.WEBSITE,
        "dns:shop.example": ResourceType.DNS_RECORD,
        "cert:shop.example:443": ResourceType.CERTIFICATE,
    }
    assert {(r.from_external_id, r.to_external_id) for r in snapshot.relations} == {
        ("site:shop", "dns:shop.example"),
        ("site:shop", "cert:shop.example:443"),
        ("site:shop-api", "dns:shop.example"),
        ("site:shop-api", "cert:shop.example:443"),
    }
    assert {r.type for r in snapshot.relations} == {RelationType.DEPENDS_ON}


def test_a_single_resource_can_be_checked_alone(http_url: str) -> None:
    connector = ProbeConnector(
        [ProbeEndpoint("a", f"{http_url}/ok"), ProbeEndpoint("b", f"{http_url}/broken")],
        SystemClock(),
        **ONE_CHECK,
    )
    _Handler.seen.clear()

    async def run() -> list[str]:
        try:
            return [o.external_id for o in await connector.get_status_of("site:a")]
        finally:
            await connector.close()

    assert asyncio.run(run()) == ["site:a"]
    assert len(_Handler.seen) == 1


# --- Configuration file ---


def _config(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "nexus.yaml"
    path.write_text(text)
    return path


def test_config_builds_probe_sources(tmp_path: Path) -> None:
    path = _config(
        tmp_path,
        """
sources:
  - name: websites
    kind: probe
    zone: edge
    endpoints:
      - { name: shop.example, url: "https://shop.example/health" }
      - { name: status, url: "http://192.0.2.7/", zone: home, expect_status: [200, 401] }
""",
    )
    settings = Settings(database_url="sqlite://", demo=False, config=path)

    [source] = build_sources(settings, SystemClock())

    assert source.name == "websites"
    assert isinstance(source.connector, ProbeConnector)


@pytest.mark.parametrize(
    ("text", "error"),
    [
        (
            "sources: [{name: x, kind: probe, endpoints: [{name: a, url: 'ftp://x.example'}]}]",
            "http",
        ),
        (
            "sources: [{name: x, kind: probe, endpoints: "
            "[{name: a, url: 'https://user:pw@x.example'}]}]",
            "credentials",
        ),
        (
            "sources: [{name: demo, kind: probe, endpoints: [{name: a, url: 'http://x.example'}]}]",
            "reserved",
        ),
        ("sources: [{name: d, kind: docker, url: 'unix:///var/run/docker.sock'}]", "proxy"),
        ("sources: [{name: d, kind: docker, url: 'http://x.example', token: abc}]", "extra"),
        (
            "sources: [{name: x, kind: probe, endpoints: "
            "[{name: a, url: 'https://x.example/h?api_key=abc'}]}]",
            "credentials",
        ),
        ("sources: [{name: d, kind: docker, url: 'http://proxy.example:2375/x?y=1'}]", "base URL"),
        (
            "sources: [{name: Bad Name, kind: probe, endpoints: [{name: a, url: 'http://x.example'}]}]",
            "pattern",
        ),
    ],
)
def test_invalid_configuration_is_refused(tmp_path: Path, text: str, error: str) -> None:
    with pytest.raises(ValidationError, match=error):
        load_config(_config(tmp_path, text))


def test_a_trickling_server_cannot_hold_a_check(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("nexus3d.connectors.probe.TIMEOUT_SECONDS", 0.5)

    async def scenario() -> tuple[Status, str, float]:
        async def trickle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            for byte in b"HTTP/1.1 200 OK\r\nX-Slow: " + b"a" * 100:
                writer.write(bytes([byte]))
                await writer.drain()
                await asyncio.sleep(0.1)

        server = await asyncio.start_server(trickle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        connector = ProbeConnector(
            [ProbeEndpoint("slow", f"http://127.0.0.1:{port}/")], SystemClock(), **ONE_CHECK
        )
        started = asyncio.get_running_loop().time()
        [result] = await connector.get_status()
        elapsed = asyncio.get_running_loop().time() - started
        await connector.close()
        server.close()
        return result.status, result.detail or "", elapsed

    status, detail, elapsed = asyncio.run(scenario())

    assert status is Status.DOWN
    assert "within" in detail
    assert elapsed < 2


def test_connector_errors_are_classified() -> None:
    import httpx2

    from nexus3d.domain import SyncErrorCode
    from nexus3d.sources import classify_error

    request = httpx2.Request("GET", "http://proxy.example/v1.41/info")

    def status(code: int) -> httpx2.HTTPStatusError:
        return httpx2.HTTPStatusError("x", request=request, response=httpx2.Response(code))

    assert classify_error(httpx2.ConnectError("refused")) is SyncErrorCode.UNREACHABLE
    assert classify_error(httpx2.ReadTimeout("slow")) is SyncErrorCode.TIMEOUT
    assert classify_error(status(403)) is SyncErrorCode.AUTH
    assert classify_error(status(502)) is SyncErrorCode.UNREACHABLE
