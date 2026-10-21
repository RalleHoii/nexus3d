"""Docker connector against a real Docker daemon through the filtering socket proxy.

Needs Docker; runs when NEXUS3D_DOCKER_IT=1 (the CI job `docker` sets it). It proves
that the proxy setup of docker-compose.yml (ADR 0014) passes exactly the reads
Nexus3d makes and refuses everything else, and that the connector reads containers
without seeing their environment.
"""

import asyncio
import os
import shutil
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

    for path in [
        "/_ping",
        "/info",
        "/networks",
        "/containers/json?all=1",
        f"/containers/{cid}/logs?stdout=1&tail=1",
    ]:
        assert status("GET", f"/v1.41{path}") == 200, path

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
        ("GET", f"/v1.41/containers/{cid}/logs?follow=1"),  # endless stream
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
