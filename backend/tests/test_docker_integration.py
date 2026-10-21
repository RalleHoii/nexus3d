"""Docker connector against a real Docker daemon through the filtering socket proxy.

Needs Docker; runs when NEXUS3D_DOCKER_IT=1 (the CI job `docker` sets it). It proves
the acceptance criterion of M6: a write attempt through the proxy fails, and the
connector reads containers without seeing their environment.
"""

import asyncio
import os
import shutil
import subprocess
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import httpx2
import pytest

from nexus3d.connectors.docker import DockerConnector
from nexus3d.domain import Status
from nexus3d.domain.clock import SystemClock

PROXY_IMAGE = "tecnativa/docker-socket-proxy:v0.5.0"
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
        "CONTAINERS=1",
        "-e",
        "NETWORKS=1",
        "-e",
        "INFO=1",
        "-e",
        "POST=0",
        "-e",
        "DISABLE_IPV6=1",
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
                if httpx2.get(f"{url}/_ping", timeout=2).status_code == 200:
                    break
            except httpx2.HTTPError:
                pass
            time.sleep(0.5)
        yield url, subject
    finally:
        subprocess.run([DOCKER, "rm", "-f", proxy_name, subject], capture_output=True)  # noqa: S603


def test_writes_through_the_proxy_are_refused(proxy: tuple[str, str]) -> None:
    url, subject = proxy

    for method, path in [
        ("POST", f"/v1.41/containers/{subject}/stop"),
        ("POST", f"/v1.41/containers/{subject}/kill"),
        ("DELETE", f"/v1.41/containers/{subject}"),
        ("POST", "/v1.41/containers/create"),
    ]:
        response = httpx2.request(method, f"{url}{path}", timeout=5)
        assert response.status_code == 403, (method, path, response.status_code)
    # Sections the proxy does not enable are refused too, even for reads.
    assert httpx2.get(f"{url}/v1.41/secrets", timeout=5).status_code == 403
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
