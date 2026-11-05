"""Docker connector against a real Docker daemon through the filtering socket proxy.

Needs Docker; runs when NEXUS3D_DOCKER_IT=1 (the CI job `docker` sets it). It proves
that the proxy setup of docker-compose.yml (ADR 0014) passes exactly the reads
Nexus3d makes and refuses everything else, and that the connector reads containers
without seeing their environment.
"""

import asyncio
import os
import shutil
import socket
import subprocess
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx2
import pytest

from nexus3d.connectors.docker import DockerConnector
from nexus3d.domain import Status
from nexus3d.domain.clock import SystemClock

PROXY_IMAGE = "tecnativa/docker-socket-proxy:v0.5.0"
ALLOWLIST = Path(__file__).resolve().parents[2] / "deploy/docker-proxy/haproxy.cfg.template"
DOCKER = shutil.which("docker") or "docker"
SECRET = "it-secret-value-do-not-store"

pytestmark = pytest.mark.skipif(
    os.environ.get("NEXUS3D_DOCKER_IT") != "1" or shutil.which("docker") is None,
    reason="Docker integration test: set NEXUS3D_DOCKER_IT=1 on a host with Docker",
)


def _docker(*args: str) -> str:
    return subprocess.run(  # noqa: S603 - fixed arguments, test only
        [DOCKER, *args], check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def proxy() -> Iterator[tuple[str, str]]:
    """(proxy URL, subject container name)."""
    suffix = uuid.uuid4().hex[:8]
    proxy_name, subject = f"nexus3d-it-proxy-{suffix}", f"nexus3d-it-subject-{suffix}"
    _docker(
        "run",
        "-d",
        "--name",
        proxy_name,
        "-e",
        "DISABLE_IPV6=1",
        # The hardening of docker-compose.yml: proves the proxy runs with it.
        "--read-only",
        "--tmpfs",
        "/tmp",  # noqa: S108 - a tmpfs inside the proxy container
        "--tmpfs",
        "/run",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges:true",
        "-v",
        f"{ALLOWLIST}:/usr/local/etc/haproxy/haproxy.cfg.template:ro",
        "-v",
        "/var/run/docker.sock:/var/run/docker.sock:ro",
        "-p",
        "127.0.0.1::2375",
        PROXY_IMAGE,
    )
    # The subject reuses the proxy image (no extra pull); it logs and keeps running.
    _docker(
        "run",
        "-d",
        "--name",
        subject,
        "-e",
        f"DB_PASSWORD={SECRET}",
        "--label",
        "com.docker.compose.service=subject",
        "--entrypoint",
        "sh",
        PROXY_IMAGE,
        "-c",
        "echo ready; echo 'ERROR cannot reach database' >&2; sleep 600",
    )
    try:
        port = _docker("port", proxy_name, "2375/tcp").rsplit(":", 1)[-1]
        url = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                if httpx2.get(f"{url}/v1.41/_ping", timeout=2).status_code == 200:
                    break
            except httpx2.HTTPError:
                pass
            time.sleep(0.5)
        yield url, subject
    finally:
        subprocess.run([DOCKER, "rm", "-f", proxy_name, subject], capture_output=True)  # noqa: S603


def test_only_the_allowlisted_reads_pass_the_proxy(proxy: tuple[str, str]) -> None:
    url, subject = proxy
    cid = _docker("inspect", "-f", "{{.Id}}", subject)

    def status(method: str, path: str, **headers: str) -> int:
        return httpx2.request(method, f"{url}{path}", headers=headers, timeout=5).status_code

    logs = f"/v1.41/containers/{cid}/logs?stdout=1&stderr=1&timestamps=1&since=0&tail=5"
    for path in [
        "/v1.41/_ping",
        "/v1.41/info",
        "/v1.41/networks",
        "/v1.41/containers/json?all=1",
        logs,  # exactly the connector's query
    ]:
        assert status("GET", path) == 200, path

    refused = [
        ("POST", f"/v1.41/containers/{cid}/stop"),
        ("POST", f"/v1.41/containers/{cid}/kill"),
        ("DELETE", f"/v1.41/containers/{cid}"),
        ("POST", "/v1.41/containers/create"),
        ("HEAD", "/v1.41/containers/json"),
        # Reads the previous proxy setup let through:
        ("GET", f"/v1.41/containers/{cid}/json"),  # inspect: environment variables
        ("GET", f"/v1.41/containers/{cid}/archive?path=/etc/hostname"),  # file contents
        ("GET", f"/v1.41/containers/{cid}/export"),
        ("GET", f"/v1.41/containers/{cid}/attach/ws?stdin=1&stream=1"),
        # Endless streams: Docker reads any value but 0/false/no/none as true.
        ("GET", f"/v1.41/containers/{cid}/logs?follow=1"),
        ("GET", f"{logs}&follow=yes"),
        ("GET", f"{logs}&follow=%31"),
        ("GET", f"{logs}&fol%6Cow=1"),
        ("GET", f"{logs}&follow=0&follow=1"),
        ("GET", f"/v1.41/containers/{cid}/logs?stdout=1&stderr=1&timestamps=1&since=0&tail=5000"),
        ("GET", "/v1.41/containers/json?all=1&size=1"),
        ("GET", "/v1.41/_ping?x=1"),
        ("GET", f"/v1.41/containers/{subject}/logs"),  # names instead of ids
        ("GET", f"/v1.41/containers/{cid}%2Fjson/logs"),  # encoded separators
        ("GET", "/v1.44/containers/json"),  # other API versions
        ("GET", "/containers/json"),
        ("GET", "/v1.41/secrets"),
        ("GET", "/v1.41/version"),
    ]
    for method, path in refused:
        assert status(method, path) == 403, (method, path)
    upgrade = {"Connection": "Upgrade", "Upgrade": "websocket"}
    assert status("GET", "/v1.41/containers/json", **upgrade) in (400, 403)  # never passed on
    assert _docker("inspect", "-f", "{{.State.Running}}", subject) == "true"


def _raw(url: str, request: str) -> int:
    """Send ``request`` as written (no client normalises it) and return the status."""
    host, port = url.removeprefix("http://").rsplit(":", 1)
    with socket.create_connection((host, int(port)), timeout=5) as conn:
        conn.sendall(request.replace("\n", "\r\n").encode())
        answer = conn.recv(256).decode(errors="replace")
    return int(answer.split(" ", 2)[1])


@pytest.mark.parametrize(
    "request_text",
    [
        # Content-Length and Transfer-Encoding together: request smuggling (was 200).
        "GET /v1.41/_ping HTTP/1.1\nHost: x\nContent-Length: 4\n"
        "Transfer-Encoding: chunked\n\n0\n\n",
        "GET /v1.41/_ping HTTP/1.1\nHost: x\nTransfer-Encoding: chunked\n\n0\n\n",
        "GET /v1.41/_ping HTTP/1.1\nHost: x\nContent-Length: 2\n\n{}",
        # Two lengths that differ (two equal ones are one, RFC 9110 section 8.6).
        "GET /v1.41/_ping HTTP/1.1\nHost: x\nContent-Length: 0\nContent-Length: 3\n\nabc",
        "GET /v1.41/_ping HTTP/1.1\nHost: x\nX-HTTP-Method-Override: POST\n\n",
        "GET /v1.41/_ping HTTP/1.1\nHost: x\nX-Method-Override: DELETE\n\n",
        "GET /v1.41/_ping HTTP/1.1\nHost: x\nX-HTTP-Method: PUT\n\n",
        "GET /v1.41/_ping HTTP/1.1\nHost: x\nHost: y\n\n",
    ],
)
def test_requests_that_are_not_plain_reads_are_refused(
    proxy: tuple[str, str], request_text: str
) -> None:
    """Finding 7 of 2026-11-05: what a read never carries is refused outright."""
    url, _ = proxy
    assert _raw(url, request_text) == 400
    assert _raw(url, "GET /v1.41/_ping HTTP/1.1\nHost: x\nConnection: close\n\n") == 200


def test_the_connector_reads_containers_and_logs_without_secrets(proxy: tuple[str, str]) -> None:
    url, subject = proxy
    connector = DockerConnector(url, SystemClock(), zone="it")

    async def run() -> tuple[object, object, object]:
        try:
            snapshot = await connector.sync_resources()
            status = await connector.get_status_of(f"container:{subject}")
            logs = await connector.query_logs(
                f"container:{subject}", datetime.now(UTC) - timedelta(minutes=5), 20
            )
            return snapshot, status, logs
        finally:
            await connector.close()

    time.sleep(1)  # let the subject write its log lines
    snapshot, status, logs = asyncio.run(run())

    resources = {r.external_id: r for r in snapshot.resources}  # type: ignore[attr-defined]
    found = resources[f"container:{subject}"]
    assert found.attributes["service"] == "subject"
    assert SECRET not in repr(snapshot)
    assert [o.status for o in status] == [Status.HEALTHY]  # type: ignore[attr-defined]
    messages = [(e.level, e.message) for e in logs]  # type: ignore[attr-defined]
    assert ("error", "ERROR cannot reach database") in messages
